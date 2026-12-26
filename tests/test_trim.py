"""Trim: the stretch and window arithmetic, the two-pass frame sampling, and the export."""

import logging
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import AVFoundation as AVF  # noqa: N814 (framework module)
import cv2
import numpy as np
import pytest
from Foundation import NSURL

from vaquero import trim, video
from vaquero.engine import VIDEO_EXTS
from vaquero.trim import (
    ExportStalled,
    Format,
    TrimCancelled,
    TrimOptions,
    can_trim,
    export,
    find_person,
    stretches,
    trim_video,
    trimmed_name,
    windows,
)

REAL_CAPTURE = cv2.VideoCapture
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs the ffmpeg command to build the video")


def make_video(path: Path, seconds: float, fps: int, lit: tuple[float, float], size: int = 64) -> Path:
    """A small MP4 whose frames are bright inside lit (start, end) seconds and dark elsewhere."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (size, size))
    for i in range(int(seconds * fps)):
        t = i / fps
        out.write(np.full((size, size, 3), 220 if lit[0] <= t < lit[1] else 20, np.uint8))
    out.release()
    return path


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def probe(path: Path, entry: str) -> list[float]:
    """One number for each packet of the video track."""
    cmd = ["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", entry, "-of", "csv=p=0", str(path)]
    return [float(line.strip(",")) for line in subprocess.check_output(cmd, text=True).split()]


def frames(path: Path) -> list[np.ndarray]:
    cap = REAL_CAPTURE(str(path))
    out = []
    while (got := cap.read())[0]:
        out.append(got[1])
    cap.release()
    return out


def duration(path: Path) -> float:
    cap = REAL_CAPTURE(str(path))
    try:
        return cap.get(cv2.CAP_PROP_FRAME_COUNT) / cap.get(cv2.CAP_PROP_FPS)
    finally:
        cap.release()


def fourcc(path: Path) -> str:
    cap = REAL_CAPTURE(str(path))
    try:
        code = int(cap.get(cv2.CAP_PROP_FOURCC))
    finally:
        cap.release()
    return "".join(chr(code >> 8 * i & 0xFF) for i in range(4))


class Recounted:
    """A container that misreports its frame count by factor, as variable frame rate phone videos often do."""

    factor = 0.5

    def __init__(self, path: str) -> None:
        self.cap = REAL_CAPTURE(path)

    def get(self, prop: int) -> float:
        value = self.cap.get(prop)
        return value * self.factor if prop == cv2.CAP_PROP_FRAME_COUNT else value

    def __getattr__(self, name: str):
        return getattr(self.cap, name)


def face(score: float, x: float = 0.0, who: int = 0) -> trim.Look:
    """A face 100 px wide at x; faces of the same who look alike whatever they score."""
    return trim.Look(score, np.array([x, 0.0, x + 100, 100]), np.eye(4)[who])


@pytest.fixture
def no_hardware(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(_: Path) -> None:
        raise video.Undecodable("no decoder for it")

    monkeypatch.setattr(trim, "HardwareFrames", refuse)


@pytest.fixture(params=[video.HardwareFrames, video.SoftwareFrames])
def decoder(request: pytest.FixtureRequest) -> type:
    return request.param


@pytest.fixture
def bright_is_the_person(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trim, "_looks", lambda _m, frame: [face(1.0)] if frame.mean() > 100 else [])


def search(video: Path, **kw) -> trim.Found:
    return find_person(None, video, 0.35, lambda _: None, lambda: False, **kw)  # type: ignore[arg-type]


# stretches and windows


def test_stretches_join_close_hits_pad_and_clamp() -> None:
    step = 1 / 6
    hits = [0.0, step, 2 * step, 4 * step, 3.0, 3.0 + step]

    got = stretches(hits, step, 3.2)

    assert len(got) == 2  # a one-sample gap joins; 3.0 starts a new stretch
    assert got[0][0] == 0.0  # padding never goes below the start
    assert got[0][1] == pytest.approx(5 * step + trim.PAD)
    assert got[1] == (pytest.approx(3.0 - trim.PAD), 3.2)  # nor past the end


def test_a_margin_widens_stretches_and_joins_those_it_makes_touch() -> None:
    step = 1 / 6
    hits = [10.0, 11.0, 20.0]

    assert len(stretches(hits, step, 30.0)) == 3
    got = stretches(hits, step, 30.0, margin=0.5)

    assert got == [(pytest.approx(10.0 - trim.PAD - 0.5), pytest.approx(11.0 + step + trim.PAD + 0.5)),
                   (pytest.approx(20.0 - trim.PAD - 0.5), pytest.approx(20.0 + step + trim.PAD + 0.5))]


def test_a_margin_joins_stretches_left_within_a_second_and_no_margin_never_does() -> None:
    step = 1 / 6
    hits = [10.0, 12.2, 15.0]  # 0.9 s apart, then 1.5 s, once widened by half a second

    assert len(stretches(hits, step, 30.0)) == 3
    assert [round(a, 2) for a, _ in stretches(hits, step, 30.0, margin=0.5)] == [9.42, 14.42]


def test_a_stretch_never_crosses_a_cut_and_fills_its_shot_up_to_one() -> None:
    step = 1 / 6
    hits = [9.6, 9.8, 10.9, 11.0]  # someone else's shot runs from 10.0 to 10.8

    got = stretches(hits, step, 30.0, margin=0.5, cuts=[9.5, 10.0, 10.8, 11.1])

    assert got == [pytest.approx((9.5, 10.0), abs=0.01), pytest.approx((10.8, 11.1), abs=0.01)]
    assert got[0][1] < 10.0 and got[1][0] > 10.8  # no frame from across the cut


def test_shots_that_both_show_the_person_are_one_stretch() -> None:
    hits = [k / 6 for k in range(60, 72)]

    assert len(stretches(hits, 1 / 6, 30.0, margin=0.5, cuts=[11.0])) == 1
    assert len(stretches(hits, 1 / 6, 30.0, cuts=[11.0])) == 1


def test_a_margin_applies_where_the_shot_goes_on() -> None:
    assert stretches([10.0], 1 / 6, 30.0, margin=0.5, cuts=[5.0, 20.0]) == [
        (pytest.approx(10.0 - trim.PAD - 0.5), pytest.approx(10.0 + 1 / 6 + trim.PAD + 0.5))
    ]


def test_a_cut_is_a_lone_jump_and_movement_is_not() -> None:
    still, jump, moving = 1.0, 40.0, 30.0
    changes = [still] * 5 + [jump] + [still] * 5 + [moving] * 6 + [still] * 3

    assert trim.find_cuts([(k / 24, c) for k, c in enumerate(changes)]) == [5 / 24]
    assert trim.find_cuts([]) == []


@pytest.mark.parametrize(("change", "around", "is_cut"), [(7.0, 0.3, True), (7.0, 2.0, False), (4.0, 0.0, False)])
def test_a_small_change_is_a_cut_only_in_a_still_picture(change: float, around: float, is_cut: bool) -> None:
    changes = [around] * 5 + [change] + [around] * 5

    assert trim.find_cuts([(k / 24, c) for k, c in enumerate(changes)]) == ([5 / 24] if is_cut else [])


def test_a_cut_on_the_first_frame_of_a_part_is_found(tmp_path: Path, decoder: type) -> None:
    path = tmp_path / "parts.mp4"
    starts = [a for a, _ in trim._parts(60.0, 1.0)]
    assert len(starts) > 2
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (64, 64))
    for k in range(60 * 12):  # dark and bright take turns, part by part
        out.write(np.full((64, 64, 3), 220 if sum(k / 12 >= a for a in starts) % 2 else 20, np.uint8))
    out.release()

    cuts = trim._sweep(path, 60.0, 1.0, lambda *_: False, lambda: False, lambda _: None, decoder)[3]

    assert cuts == pytest.approx(starts[1:], abs=1e-3)


@pytest.mark.parametrize("first", [959, 960, 961])
def test_a_cut_beside_a_boundary_between_parts_is_found(tmp_path: Path, decoder: type, first: int) -> None:
    fps = 30000 / 1001  # frame 959 is 1.4 ms before the part that starts at 32 s
    path = tmp_path / "ntsc.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 64))
    for k in range(2900):
        out.write(np.full((64, 64, 3), 220 if k >= first else 20, np.uint8))
    out.release()
    assert 32.0 in [a for a, _ in trim._parts(2900 / fps, 1.0)]

    cuts = trim._sweep(path, 2900 / fps, 1.0, lambda *_: False, lambda: False, lambda _: None, decoder)[3]

    assert cuts == [pytest.approx(first / fps, abs=1e-3)]


@pytest.mark.parametrize("margin", [0.0, 0.5])
def test_short_shots_of_someone_else_between_shots_of_the_person_are_dropped(
    tmp_path: Path, bright_is_the_person: None, margin: float
) -> None:
    path = tmp_path / "talk.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 24, (64, 64))
    for k in range(100 * 24):  # from 40 s, two seconds of the person, then 0.75 s of someone else, five times
        t = k / 24 - 40
        out.write(np.full((64, 64, 3), 220 if 0 <= t < 13.75 and t % 2.75 < 2 else 20, np.uint8))
    out.release()

    got = search(path, margin=margin).stretches

    assert got == [pytest.approx((40 + 2.75 * k, 42 + 2.75 * k), abs=0.01) for k in range(5)]


GONE, STRANGER, THEM = 20, 120, 220  # what a frame's brightness stands for in shots()


def shots(path: Path, *plan: tuple[float, int, bool | None], fps: int = 12) -> Path:
    """A video of shots, each (seconds, who, face): grey levels a cut apart, with a mark where a face shows."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (128, 128))
    for seconds, who, faced in plan:
        for k in range(round(seconds * fps)):
            frame = np.full((128, 128, 3), who, np.uint8)
            if faced is True or (faced is None and k < 2 * fps):  # None: a face for the first two seconds only
                frame[:16, :16] = 255 if who < 200 else 0
            out.write(frame)
    out.release()
    return path


@pytest.fixture
def marked_faces(monkeypatch: pytest.MonkeyPatch) -> None:
    def looks(_m, frame) -> list[trim.Look]:
        corner, who = float(frame[2:12, 2:12].mean()), float(frame[64:, 64:].mean())
        if abs(corner - who) < 40:
            return []
        return [face(1.0) if who > 170 else face(0.0, who=1)]

    monkeypatch.setattr(trim, "_looks", looks)


@pytest.mark.parametrize("lead", [5.0, 70.0])  # a short video is checked closely throughout, a long one is not
def test_a_whole_shot_is_kept_from_cut_to_cut(tmp_path: Path, marked_faces: None, lead: float) -> None:
    video = shots(tmp_path / "v.mp4", (lead, GONE, False), (8, THEM, None), (4, STRANGER, True), (20, GONE, False))

    face_only = search(video, margin=0.5).stretches
    whole = search(video, margin=0.5, whole_shot=10.0).stretches

    assert face_only == [pytest.approx((lead, lead + 2.6), abs=0.2)]
    assert whole == [pytest.approx((lead, lead + 8), abs=0.01)]


@pytest.mark.parametrize("lead", [5.0, 70.0])
def test_shots_without_a_face_are_kept_between_theirs_only_when_asked(
    tmp_path: Path, marked_faces: None, lead: float
) -> None:
    video = shots(
        tmp_path / "v.mp4", (lead, GONE, False), (4, THEM, True), (3, GONE, False), (3, THEM, True),
        (2, STRANGER, True), (2, GONE, False), (3, THEM, True), (14, GONE, False), (3, THEM, True), (6, GONE, False),
    )
    at = [lead + n for n in (4, 7, 10, 12, 14, 17, 31, 34)]

    whole = search(video, whole_shot=10.0).stretches
    between = search(video, whole_shot=10.0, between=True).stretches

    shown = [(lead, at[0]), (at[1], at[2]), (at[4], at[5]), (at[6], at[7])]
    assert whole == [pytest.approx(s, abs=0.01) for s in shown]
    # the first gap is filled; of the second the stranger's shot is left out; the third is too long
    assert between == [pytest.approx(s, abs=0.01) for s in [(lead, at[2]), (at[3], at[5]), (at[6], at[7])]]


def test_a_shot_seen_only_by_the_coarse_pass_is_not_taken_as_faceless() -> None:
    kept, cuts = [(0.0, 9.998), (15.002, 20.0)], [10.0, 15.0]
    coarse = {float(t): [] for t in range(20)}
    fine = {t / 6: [] for t in range(120)}
    stranger = {**fine, 12.5: [face(0.0, who=1)]}
    hole = {t: looks for t, looks in fine.items() if not 12.0 < t < 12.7}

    assert trim.bridge(kept, coarse, cuts, True) == kept
    assert trim.bridge(kept, hole, cuts, True) == kept
    assert trim.bridge(kept, stranger, cuts, True) == kept
    assert trim.bridge(kept, fine, cuts, True) == [(0.0, 20.0)]


@pytest.mark.parametrize(("reach", "kept"), [(10.0, (30.0, 52.0)), (30.0, (10.0, 72.0))])
def test_a_video_filmed_in_one_take_is_kept_up_to_the_limit(
    tmp_path: Path, marked_faces: None, reach: float, kept: tuple[float, float]
) -> None:
    video = tmp_path / "take.mp4"
    out = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 12, (128, 128))
    for k in range(100 * 12):
        frame = np.full((128, 128, 3), THEM, np.uint8)
        if 40 * 12 <= k < 42 * 12:
            frame[:16, :16] = 0
        out.write(frame)
    out.release()

    got = search(video, whole_shot=reach, between=True).stretches

    assert got == [pytest.approx(kept, abs=1.1)]  # to one coarse step


def test_the_log_names_only_the_settings_in_effect() -> None:
    assert TrimOptions().kept() == "whole shots up to 10 s, faceless shots in between"
    assert TrimOptions(whole_shot=20.0, between=False).kept() == "whole shots up to 20 s"
    assert TrimOptions(whole_shot=0.0).kept() == "margin 0.5 s"
    assert TrimOptions(whole_shot=0.0, margin=0.0).kept() == "no margin"


def test_windows_reach_one_coarse_step_and_merge() -> None:
    assert windows([10.0, 11.0, 30.0], 100.0, 1.0) == [(9.0, 12.0), (29.0, 31.0)]
    assert windows([10.0], 100.0, 2.0) == [(8.0, 12.0)]
    assert windows([0.5], 1.0, 1.0) == [(0.0, 1.0)]


def test_trimmed_name_sits_beside_the_source_or_in_the_folder_and_never_overwrites(tmp_path: Path) -> None:
    src = tmp_path / "clip.mov"
    assert trimmed_name(src, "Anna") == tmp_path / "clip.Anna.mp4"
    (tmp_path / "clip.Anna.mp4").touch()
    assert trimmed_name(src, "Anna") == tmp_path / "clip.Anna 2.mp4"
    assert trimmed_name(src, "Anna", tmp_path / "out") == tmp_path / "out" / "clip.Anna.mp4"


def test_every_video_a_scan_reads_can_be_trimmed() -> None:
    assert all(can_trim(Path(f"a{ext}")) for ext in VIDEO_EXTS) and can_trim(Path("a.MOV"))
    assert not can_trim(Path("a.jpg"))


# searching


def test_a_short_video_is_searched_frame_by_frame(tmp_path: Path, bright_is_the_person: None) -> None:
    found = search(make_video(tmp_path / "short.mp4", 4, 12, (1.0, 2.5)))

    assert found.length == pytest.approx(4, abs=0.1)
    assert len(found.stretches) == 1
    start, end = found.stretches[0]
    assert (start, end) == (pytest.approx(1.0, abs=0.01), pytest.approx(2.5, abs=0.01))  # the light changes are cuts


@pytest.mark.parametrize("coarse_fps", [0.5, 1.0, 2.0])
def test_a_long_video_is_searched_coarse_then_fine(tmp_path: Path, bright_is_the_person: None, coarse_fps: float) -> None:
    video = make_video(tmp_path / "long.mp4", 70, 6, (40.3, 43.0))
    seen: list[float] = []

    found = find_person(None, video, 0.35, seen.append, lambda: False, coarse_fps)  # type: ignore[arg-type]

    assert len(found.stretches) == 1
    start, end = found.stretches[0]
    assert (start, end) == (pytest.approx(40.33, abs=0.01), pytest.approx(43.0, abs=0.01))
    assert seen == sorted(seen) and seen[-1] <= trim.SCORE_SHARE


def test_with_a_margin_only_the_edges_are_searched_closely_and_the_stretches_stay_the_same(
    tmp_path: Path, bright_is_the_person: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = make_video(tmp_path / "long.mp4", 100, 12, (20.4, 71.7))
    looked: list[int] = []
    real = trim._looks
    monkeypatch.setattr(trim, "_looks", lambda *args: (looked.append(1), real(*args))[1])

    got = search(video, margin=0.5).stretches
    few = len(looked)
    looked.clear()
    monkeypatch.setattr(trim, "edges", lambda hits, end, reach, joined, cuts: (trim.windows(hits, end, reach), []))
    full = search(video, margin=0.5).stretches

    assert got == [pytest.approx(x, abs=1 / trim.FINE_FPS) for x in full]
    assert few < 150 < 300 < len(looked)


def test_edges_are_the_step_before_and_after_each_run() -> None:
    ranges, filled = trim.edges([10.0, 11.0, 12.0, 13.6, 30.0], 30.5, 1.0, 1.5)

    assert [(round(a, 1), round(b, 1)) for a, b in ranges] == [(9.0, 10.0), (12.0, 13.0), (13.0, 13.6), (13.6, 14.6), (29.0, 30.0), (30.0, 30.5)]
    assert max(b - a for a, b in zip(filled, filled[1:]) if a < 12.0) <= 1 / trim.FINE_FPS + 1e-6
    assert not [t for t in filled if 12.0 < t < 13.6]


def test_a_cut_between_two_hits_is_searched_and_a_range_ends_soon_after_one() -> None:
    ranges, _ = trim.edges([10.0, 11.0], 60.0, 3.0, 1.5, [10.4, 10.7])
    assert (pytest.approx(10.002), pytest.approx(10.998)) in ranges

    ranges, _ = trim.edges([10.0], 60.0, 3.0, 1.5, [9.8, 10.2])
    assert ranges == [pytest.approx((8.5, 9.998)), pytest.approx((10.002, 11.5))]


def test_parts_cover_the_video_on_the_sampling_grid() -> None:
    assert trim._parts(15.0, 1.0) == [(0.0, float("inf"))]
    parts = trim._parts(600.5, 0.5)
    assert len(parts) == 2 * trim.LANES and parts[0][0] == 0.0 and parts[-1][1] == float("inf")
    assert all(a % 2 == 0 for a, _ in parts)
    assert all(b == pytest.approx(c, abs=0.01) for (_, b), (c, _) in zip(parts, parts[1:]))


@pytest.mark.parametrize("factor", [3.0, 40.0])
def test_a_container_claiming_far_too_much_is_searched_from_the_start(
    tmp_path: Path, bright_is_the_person: None, monkeypatch: pytest.MonkeyPatch, factor: float
) -> None:
    video = make_video(tmp_path / "short.mp4", 40, 6, (30.0, 33.0))
    monkeypatch.setattr(Recounted, "factor", factor)
    monkeypatch.setattr(trim.cv2, "VideoCapture", Recounted)

    found = search(video)

    assert found.length == pytest.approx(40, abs=0.3)
    assert len(found.stretches) == 1 and found.stretches[0][0] == pytest.approx(30.0, abs=0.01)


def test_a_matcher_failure_in_one_part_ends_the_search_with_that_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []

    def fail(*_: object) -> bool:
        calls.append(1)
        if len(calls) == 5:
            raise RuntimeError("model failed")
        return []

    monkeypatch.setattr(trim, "_looks", fail)
    with pytest.raises(RuntimeError, match="model failed"):
        search(make_video(tmp_path / "long.mp4", 100, 6, (0.0, 1.0)))
    assert not [t for t in threading.enumerate() if t.name.startswith("trim")]


def test_cancelling_the_search_stops_it(tmp_path: Path, bright_is_the_person: None) -> None:
    video = make_video(tmp_path / "short.mp4", 2, 12, (0.0, 2.0))
    with pytest.raises(TrimCancelled):
        find_person(None, video, 0.35, lambda _: None, lambda: True)  # type: ignore[arg-type]


def test_a_video_longer_than_its_container_says_is_searched_to_the_end(
    tmp_path: Path, bright_is_the_person: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = make_video(tmp_path / "vfr.mp4", 130, 6, (100.0, 103.0))
    monkeypatch.setattr(trim.cv2, "VideoCapture", Recounted)

    found = search(video)

    assert found.length == pytest.approx(130, abs=0.5)
    assert len(found.stretches) == 1 and found.stretches[0] == pytest.approx((100.0, 103.0), abs=0.01)


def test_a_video_that_ends_before_its_container_says_is_reported(
    tmp_path: Path, bright_is_the_person: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    video = make_video(tmp_path / "short.mp4", 10, 12, (0.0, 10.0))
    monkeypatch.setattr(Recounted, "factor", 2.0)
    monkeypatch.setattr(trim.cv2, "VideoCapture", Recounted)

    with caplog.at_level(logging.WARNING, logger="vaquero"):
        trim_video(None, video, "Anna", 0.35, lambda _: None, lambda: False)  # type: ignore[arg-type]

    assert any("could be read only to 10 s of its 20 s" in m for m in caplog.messages)


def test_a_file_that_is_not_a_video_is_an_error(tmp_path: Path) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video" * 100)
    with pytest.raises(OSError):
        search(bad)


def test_a_part_whose_seek_lands_late_is_not_missed(
    tmp_path: Path, bright_is_the_person: None, no_hardware: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_video(tmp_path / "vfr.mp4", 120, 6, (61.0, 75.0))

    class Late(Recounted):
        """Every seek but one to the start lands at 85 s, as in some variable frame rate videos."""

        factor = 1.0

        def set(self, prop: int, value: float) -> bool:
            return self.cap.set(prop, 85_000 if value > 0 else 0)

    monkeypatch.setattr(trim.cv2, "VideoCapture", Late)
    shown: list[float] = []

    found = find_person(None, path, 0.35, shown.append, lambda: False, margin=0.5)  # type: ignore[arg-type]

    assert video.SoftwareFrames(path).seek(60.0) is video.Landing.LATE
    assert len(found.stretches) == 1
    start, end = found.stretches[0]
    assert 60.2 <= start <= 61.01 and 74.99 <= end <= 75.9
    assert shown == sorted(shown)


def test_a_video_damaged_in_the_middle_keeps_only_what_comes_before(
    tmp_path: Path, bright_is_the_person: None, no_hardware: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = make_video(tmp_path / "hole.mp4", 120, 6, (10.0, 100.0))

    class Holed(Recounted):
        """Decoding stops at 50 s; a seek past the damage reads on."""

        factor = 1.0

        def grab(self) -> bool:
            ok = self.cap.grab()
            return ok and not 50.0 <= self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 < 55.0

    monkeypatch.setattr(trim.cv2, "VideoCapture", Holed)

    found = search(video, margin=0.5)

    assert 49.5 <= found.length <= 50.2
    assert len(found.stretches) == 1 and all(a < b <= found.length for a, b in found.stretches)


@needs_ffmpeg
def test_a_late_seek_in_variable_frame_rate_video_is_retried(tmp_path: Path, bright_is_the_person: None) -> None:
    # 30 fps for 10 s, then 10 fps, bright from 50.5 to 53.5 s: a seek to 50 s lands past 53 s
    parts = [("141414", 30, 10), ("141414", 10, 40.5), ("dcdcdc", 10, 3), ("141414", 10, 66.5)]
    inputs = [a for c, r, d in parts for a in ("-f", "lavfi", "-i", f"color=c=0x{c}:s=64x64:r={r}:d={d}")]
    vfr = tmp_path / "vfr.mp4"
    ffmpeg(*inputs, "-filter_complex", "[0][1][2][3]concat=n=4:v=1[v]", "-map", "[v]", "-c:v", "libx264",
           "-pix_fmt", "yuv420p", "-fps_mode", "vfr", str(vfr))

    found = search(vfr)

    assert len(found.stretches) == 1
    start, end = found.stretches[0]
    assert (start, end) == (pytest.approx(50.5, abs=0.01), pytest.approx(53.5, abs=0.01))


# sideways faces


def times(looks: list[list[trim.Look]]) -> dict[float, list[trim.Look]]:
    return {k / 6: faces for k, faces in enumerate(looks)}


def test_a_face_is_followed_as_it_turns_away_and_before_it_turns_to_the_camera() -> None:
    seen = times([[face(0.1, 20)], [face(0.0, 10)], [face(0.6)], [face(0.0, 10)], [face(-0.1, 20)]])

    assert trim.turned(seen, 0.35, []) == pytest.approx([0, 1 / 6, 3 / 6, 4 / 6])


def test_following_stops_at_a_cut_to_someone_else_in_the_same_place() -> None:
    seen = times([[face(0.6)], [face(0.0)], [face(0.0, who=1)], [face(0.0)]])

    assert trim.turned(seen, 0.35, []) == pytest.approx([1 / 6])


def test_following_picks_the_face_in_the_same_place_and_stops_when_it_is_gone() -> None:
    seen = times([[face(0.6)], [face(0.2, 300, who=1), face(0.0, 10)], [], [face(0.0, 10)]])
    assert trim.turned(seen, 0.35, []) == pytest.approx([1 / 6])

    assert trim.turned(times([[face(0.6)], [face(0.0, 300)]]), 0.35, []) == []  # alike, but elsewhere


def test_following_does_not_jump_a_part_that_was_not_sampled() -> None:
    assert trim.turned({0.0: [face(0.6)], 1.0: [face(0.0)]}, 0.35, []) == []


def test_a_weak_score_counts_only_near_a_match() -> None:
    weak = [face(0.3, 300, who=1)]

    assert trim.turned({0.0: [face(0.6)], 2.0: weak, 9.0: weak}, 0.35, []) == [2.0]
    assert trim.turned({2.0: weak}, 0.35, []) == []
    assert trim.turned({0.0: [face(0.6)], 2.0: weak}, 0.35, [1.0]) == []  # nor in the shot after


@pytest.mark.parametrize("threshold, score, kept", [(0.35, 0.24, False), (0.3, 0.24, False), (0.5, 0.41, True), (0.2, 0.19, False)])
def test_a_weak_score_never_reaches_down_to_strangers(threshold: float, score: float, kept: bool) -> None:
    got = trim.turned({0.0: [face(0.9)], 2.0: [face(score, 300, who=1)]}, threshold, [])

    assert got == ([2.0] if kept else [])


@pytest.mark.parametrize("margin", [0.0, 0.5])
def test_a_scene_keeps_the_person_turned_sideways_but_a_weak_face_elsewhere_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, margin: float
) -> None:
    path = tmp_path / "long.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (64, 64))
    for k in range(100 * 12):  # matches from 20 to 30 s, turns sideways to 32 s, and a weak face at 60 s
        t = k / 12
        light = 220 if 20 <= t < 29.5 else 220 - 100 * (t - 29.5) if 29.5 <= t < 30.5 else 120
        out.write(np.full((64, 64, 3), light if 20 <= t < 32 or 60 <= t < 62 else 20, np.uint8))
    out.release()

    def looks(_matcher, frame) -> list[trim.Look]:
        light = frame.mean()
        return [face(1.0)] if light > 170 else [face(0.1)] if light > 70 else []

    monkeypatch.setattr(trim, "_looks", looks)

    (only,) = search(path, margin=margin).stretches

    assert only == pytest.approx((20.0, 32.0), abs=0.01)


# fades


def scene(seed: int, wide: int = 32) -> np.ndarray:
    """A still picture of soft shapes, 18 high."""
    rough = np.random.default_rng(seed).uniform(0, 255, (5, wide // 4 + 1)).astype(np.float32)
    return cv2.resize(rough, (wide, 18), interpolation=cv2.INTER_CUBIC).clip(0, 255)


def shown(pictures: list[np.ndarray]) -> list[tuple[float, np.ndarray]]:
    return [(k / 12, p.clip(0, 255).astype(np.uint8)) for k, p in enumerate(pictures)]


def faded(a: np.ndarray, b: np.ndarray, n: int) -> list[np.ndarray]:
    """Two seconds of a, n pictures of it turning into b, and two seconds of b."""
    return [a] * 24 + [a + (b - a) * (k + 1) / (n + 1) for k in range(n)] + [b] * 24


BLACK = np.zeros((18, 32), np.float32)


@pytest.mark.parametrize("a, b", [(scene(1), scene(2)), (scene(3), BLACK), (BLACK, scene(4))])
@pytest.mark.parametrize("n", [6, 12, 24, 34])
def test_a_fade_is_found_where_it_is(a: np.ndarray, b: np.ndarray, n: int) -> None:
    ((start, stop),) = trim.find_fades(shown(faded(a, b, n)), [])

    # within half a second at either end, where the other picture hardly shows
    assert start == pytest.approx(2.0, abs=0.5) and stop == pytest.approx(2.0 + n / 12, abs=0.5)


def test_a_fade_is_found_across_the_batches_the_pictures_are_read_in(monkeypatch: pytest.MonkeyPatch) -> None:
    pictures = shown(faded(scene(1), scene(2), 34))
    whole = trim.find_fades(pictures, [])
    monkeypatch.setattr(trim, "FADE_BATCH", 40)

    assert trim.find_fades(pictures, []) == whole


def test_a_fade_is_found_while_someone_walks_through_it() -> None:
    pictures = faded(scene(1), scene(2), 14)
    for k, p in enumerate(pictures):
        pictures[k] = p = p.copy()
        p[4:, k // 2 % 28 : k // 2 % 28 + 5] = 20

    assert len(trim.find_fades(shown(pictures), [])) == 1


def test_what_is_not_a_fade() -> None:
    room, wide = scene(1), scene(5, 160)
    title = room.copy()
    title[8:11, 6:26] = 255

    assert trim.find_fades(shown([room] * 24 + [scene(2)] * 24), [2.0]) == []  # a cut
    assert trim.find_fades(shown([wide[:, k : k + 32] for k in range(120)]), []) == []  # the camera moves along
    street, swing = scene(10, 160), [0] * 24 + [*range(1, 11)] + [10] * 24
    assert trim.find_fades(shown([street[:, k : k + 32] for k in swing]), []) == []  # it swings to one side and stops
    assert trim.find_fades(shown([room] * 24 + [scene(2)] * 24), []) == []  # a cut that was missed
    assert trim.find_fades(shown(faded(room, room * 0.3, 12)), []) == []  # the light goes down
    assert trim.find_fades(shown(faded(room, title, 12)), []) == []  # a title comes up
    assert trim.find_fades(shown(faded(BLACK + 220, BLACK + 120, 12)), []) == []  # a bare wall darkens
    assert trim.find_fades([], []) == trim.find_fades(shown([room]), []) == []


def test_a_fade_is_not_made_up_across_a_part_that_was_not_decoded() -> None:
    pictures = shown(faded(scene(1), scene(2), 12))

    assert trim.find_fades([(t + 5 * (t > 2.4), p) for t, p in pictures], []) == []


def test_a_fade_between_two_kept_shots_is_kept() -> None:
    kept = [(1.0, 9.998), (11.002, 15.0), (20.0, 25.0)]

    assert trim.over_fades(kept, [(10.0, 11.0)]) == [(1.0, 15.0), (20.0, 25.0)]
    assert trim.over_fades(kept, [(15.5, 17.0)]) == kept  # one side is not kept up to it


@pytest.mark.parametrize("hardware", [True, False])
@pytest.mark.parametrize("before, opens", [(False, 40.0), (True, 28.0)])
def test_a_whole_shot_does_not_reach_back_through_a_fade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: bool, opens: float, hardware: bool
) -> None:
    """The person is in the shot from 40 s on and, with before, in the last of the one that fades into it."""
    path = tmp_path / "long.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (320, 180))
    old, new = (cv2.resize(scene(k), (320, 180)) for k in (1, 2))
    for k in range(80 * 12):
        there = min(max(k / 12 - 40, 0), 1)
        gray = old + (new - old) * there
        frame = np.repeat(gray[..., None], 3, axis=2)
        if 43 <= k / 12 < 60 or (before and 38 <= k / 12 < 40):
            frame[:40, :40] = (0, 0, 255)
        out.write(frame.clip(0, 255).astype(np.uint8))
    out.release()

    def looks(_matcher, frame) -> list[trim.Look]:
        blue, _, red = frame[5:35, 5:35].reshape(-1, 3).mean(axis=0)
        return [face(1.0)] if red - blue > 120 else []

    monkeypatch.setattr(trim, "_looks", looks)
    if not hardware:
        monkeypatch.setattr(trim, "HardwareFrames", trim.SoftwareFrames)

    (only,) = search(path, whole_shot=10.0).stretches

    assert only == pytest.approx((opens, 70.0), abs=1.1)


@pytest.mark.parametrize("hardware", [True, False])
@pytest.mark.parametrize("showing, opens", [((40.95, 41.05), 42.3), ((41.0, 42.5), 41.0)])
def test_a_fade_is_kept_only_while_a_face_holds_in_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, showing: tuple[float, float], opens: float, hardware: bool
) -> None:
    """The shot fades in from 40 to 42.5 s, the face matches from 45 s on, and in the fade while showing."""
    path = tmp_path / "long.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (320, 180))
    old, new = (cv2.resize(scene(k), (320, 180)) for k in (1, 2))
    for k in range(80 * 12):
        t = k / 12
        gray = old + (new - old) * min(max((t - 40) / 2.5, 0), 1)
        frame = np.repeat(gray[..., None], 3, axis=2)
        if 45 <= t < 60 or showing[0] <= t < showing[1]:
            frame[:40, :40] = (0, 0, 255)
        out.write(frame.clip(0, 255).astype(np.uint8))
    out.release()

    def looks(_matcher, frame) -> list[trim.Look]:
        blue, _, red = frame[5:35, 5:35].reshape(-1, 3).mean(axis=0)
        return [face(1.0)] if red - blue > 120 else []

    monkeypatch.setattr(trim, "_looks", looks)
    if not hardware:
        monkeypatch.setattr(trim, "HardwareFrames", trim.SoftwareFrames)

    (only,) = search(path, whole_shot=10.0).stretches

    assert only == (pytest.approx(opens, abs=0.35), pytest.approx(70.0, abs=1.1))


def test_only_time_without_a_match_is_looked_at_for_a_change_of_scene() -> None:
    hits = [10.0, 11.0, 12.0, 15.0, 30.0]

    assert trim.unseen([(4.0, 20.0), (29.5, 30.5)], hits, 1.0) == [(4.0, 10.0), (12.0, 15.0), (15.0, 20.0)]
    assert trim.unseen([(9.5, 15.5)], hits, 2.0) == []  # samples that far apart leave such gaps anyway


@pytest.fixture
def one_change(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model finds a change in the pictures 12 and 13 of 24, and a longer one in 18 to 21."""
    monkeypatch.setattr(trim.scenes, "find_changes", lambda *_: [(12, 13), (18, 21)])


def test_a_change_of_scene_is_a_cut_on_the_frame_that_jumps_or_a_fade(one_change: None) -> None:
    pictures = [(k / 12, BLACK) for k in range(24)]
    changes = [(k / 24, 30.0 if k == 26 else 1.0) for k in range(48)]

    assert trim.find_scenes(pictures, changes, [(0.0, 2.0)], []) == ([26 / 24], [(1.5, pytest.approx(22 / 12))])
    assert trim.find_scenes(pictures, [(t, 1.0) for t, _ in changes], [(0.0, 1.2)], []) == ([], [(1.0, 14 / 12)])


def test_a_change_of_scene_that_is_known_or_outside_the_time_asked_for_is_left_out(one_change: None) -> None:
    pictures = [(k / 12, BLACK) for k in range(24)]

    assert trim.find_scenes(pictures, [], [(0.0, 2.0)], [1.05, 1.6]) == ([], [])
    assert trim.find_scenes(pictures, [], [(0.0, 0.8)], []) == ([], [])


@pytest.mark.parametrize("hardware", [True, False])
@pytest.mark.parametrize("lead", [6.0, 70.0])  # a short video is checked closely throughout, a long one is not
@pytest.mark.parametrize("cut", [True, False])
def test_a_whole_shot_does_not_reach_back_through_a_dark_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut: bool, lead: float, hardware: bool
) -> None:
    """The shot starts at lead, too like the dark one before it for find_cuts; the face matches from 3 s into it."""
    path = tmp_path / "dark.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (320, 180))
    old, new = (np.repeat(cv2.resize(scene(k), (320, 180))[..., None], 3, axis=2) * 0.07 + 10 for k in (3, 4))
    for k in range(round((lead + 12) * 12)):
        frame = (new if k / 12 >= lead or not cut else old).copy()
        if k / 12 >= lead + 3:
            frame[:40, :40] = (0, 0, 255)
        out.write(frame.astype(np.uint8))
    out.release()
    monkeypatch.setattr(trim, "_looks", lambda _m, f: [face(1.0)] if f[5:35, 5:35, 2].mean() > 150 else [])
    if not hardware:
        monkeypatch.setattr(trim, "HardwareFrames", trim.SoftwareFrames)

    ((opens, _),) = search(path, whole_shot=10.0).stretches

    assert opens == pytest.approx(lead if cut else max(lead - 7, 0.0), abs=0.2)


def test_a_turned_face_is_not_followed_across_a_cut_the_model_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A face that nearly matches ends the old shot, a dark cut before the one with the person."""
    path = tmp_path / "dark.mp4"
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (320, 180))
    old, new = (np.repeat(cv2.resize(scene(k), (320, 180))[..., None], 3, axis=2) * 0.07 + 10 for k in (3, 4))
    for k in range(18 * 12):
        frame = (new if k >= 8 * 12 else old).copy()
        if k >= 9 * 12:
            frame[:40, :40] = (0, 0, 255)
        elif 7 * 12 <= k < 8 * 12:
            frame[:40, :40, 2] = 60
        out.write(frame.astype(np.uint8))
    out.release()

    def looks(_matcher, frame) -> list[trim.Look]:
        red = frame[5:35, 5:35, 2].mean()
        return [face(1.0)] if red > 150 else [face(0.3)] if red > 45 else []

    monkeypatch.setattr(trim, "_looks", looks)

    assert search(path, whole_shot=10.0).stretches == [pytest.approx((8.0, 18.0), abs=0.2)]


def test_looking_for_changes_of_scene_moves_the_bar_and_stops_when_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = tmp_path / "v.mp4"
    out = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 12, (320, 180))
    for k in range(20 * 12):
        frame = np.full((180, 320, 3), 60, np.uint8)
        if 9 * 12 <= k < 10 * 12:
            frame[:40, :40] = (0, 0, 255)
        out.write(frame)
    out.release()
    monkeypatch.setattr(trim, "_looks", lambda _m, f: [face(1.0)] if f[5:35, 5:35, 2].mean() > 150 else [])
    monkeypatch.setattr(trim, "SCENE_BATCH", 5.0)
    looking, seen = [], []

    def found(_pictures, _start, _stop, tick) -> list[tuple[int, int]]:
        looking.append(True)
        tick()
        return []

    monkeypatch.setattr(trim.scenes, "find_changes", found)
    find_person(None, video, 0.35, seen.append, lambda: False, whole_shot=10.0)  # type: ignore[arg-type]

    assert looking and seen == sorted(seen) and seen[-1] <= trim.SCORE_SHARE + 1e-9
    looking.clear()
    with pytest.raises(TrimCancelled):
        find_person(None, video, 0.35, lambda _: None, lambda: bool(looking), whole_shot=10.0)  # type: ignore[arg-type]
    assert len(looking) == 1


# exporting


def test_export_joins_the_stretches_on_exact_times(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 3, 30, (0.0, 3.0))
    dst = tmp_path / "out.mp4"
    seen: list[float] = []

    export(video, [(0.5, 1.0), (2.0, 2.5)], dst, seen.append, lambda: False)

    assert duration(dst) == pytest.approx(1.0, abs=0.05)
    assert seen[-1] == 1.0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.mp4", "src.mp4"]  # no partial file left


def test_stretches_off_the_tick_grid_join_without_a_black_frame(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 40, 30, (0.0, 40.0))
    dst = tmp_path / "out.mp4"

    export(video, [(1.012, 2.187), (10.233, 10.9), (20.0, 20.5), (30.06, 31.0)], dst, lambda _: None, lambda: False)

    got = frames(dst)
    assert len(got) >= 90
    assert min(f.mean() for f in got) > 100  # a gap between stretches encodes as a black frame


@needs_ffmpeg
def test_a_video_starting_after_zero_is_cut_where_opencv_saw_the_person(tmp_path: Path, bright_is_the_person: None) -> None:
    src = make_video(tmp_path / "src.mp4", 10, 30, (5.0, 6.0))
    late = tmp_path / "late.mp4"
    ffmpeg("-itsoffset", "1.5", "-i", str(src), "-c", "copy", str(late))
    found = search(late)
    dst = tmp_path / "out.mp4"

    export(late, found.stretches, dst, lambda _: None, lambda: False)

    got = frames(dst)
    assert sum(f.mean() > 100 for f in got) >= 0.8 * len(got)


def test_the_trimmed_video_keeps_the_source_date(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 3, 30, (0.0, 3.0))
    old = time.time() - 86400 * 400
    os.utime(video, (old, old))

    dst = export(video, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert dst.stat().st_mtime == pytest.approx(old, abs=1)


@needs_ffmpeg
def test_the_trimmed_video_keeps_the_source_metadata(tmp_path: Path) -> None:
    src = make_video(tmp_path / "src.mp4", 3, 30, (0.0, 3.0))
    tagged = tmp_path / "tagged.mov"
    ffmpeg("-i", str(src), "-c", "copy", "-metadata", "creation_time=2019-03-04T10:00:00Z", "-metadata", "title=Beach", str(tagged))

    dst = export(tagged, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    asset = AVF.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(dst)), None)
    values = {str(item.commonKey()): str(item.value()) for item in asset.metadata() if item.commonKey()}
    assert values.get("title") == "Beach"
    assert values.get("creationDate", "").startswith("2019-03-04")


@needs_ffmpeg
def test_the_audio_carries_nothing_hidden_from_before_each_cut(tmp_path: Path) -> None:
    silent = make_video(tmp_path / "silent.mp4", 20, 30, (0.0, 20.0))
    src = tmp_path / "src.mp4"
    ffmpeg("-i", str(silent), "-f", "lavfi", "-i", "sine=440:r=48000:d=20", "-ac", "2", "-c:v", "copy", "-c:a", "aac", str(src))

    dst = export(src, [(3.1, 5.3), (8.02, 9.5), (12.4, 14.9)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    asset = AVF.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(dst)), None)
    (audio,) = asset.tracksWithMediaType_(AVF.AVMediaTypeAudio)
    assert len([s for s in audio.segments() if not s.isEmpty()]) == 1  # one edit, not one per cut
    assert trim.has_audio(dst) and not trim.has_audio(silent)


@needs_ffmpeg
@pytest.mark.parametrize("fmt", trim.Format)
def test_picture_and_sound_stay_together_over_many_cuts(tmp_path: Path, fmt: trim.Format) -> None:
    silent = make_video(tmp_path / "silent.mp4", 40, 30, (0.0, 40.0))
    src = tmp_path / "src.mp4"
    ffmpeg("-i", str(silent), "-f", "lavfi", "-i", "sine=440:r=48000:d=40", "-c:v", "copy", "-c:a", "aac", str(src))
    keep = [(k + 0.013, k + 0.527) for k in range(0, 40, 2)]  # each encodes to most of a frame more than its length

    dst = export(src, keep, tmp_path / "out.mp4", lambda _: None, lambda: False, fmt)

    asset = AVF.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(dst)), None)
    (video,), (audio,) = (asset.tracksWithMediaType_(m) for m in (AVF.AVMediaTypeVideo, AVF.AVMediaTypeAudio))
    seen, heard = (trim.CMTimeGetSeconds(t.timeRange().duration) for t in (video, audio))
    assert seen == pytest.approx(heard, abs=0.03)
    # a stretch's length is rounded, by less than a millisecond
    assert -len(keep) / 1000 <= seen - sum(b - a for a, b in keep) <= len(keep) / 30
    assert len(video.formatDescriptions()) == 1


@needs_ffmpeg
def test_a_stretch_past_the_end_of_the_sound_is_written_without_it(tmp_path: Path) -> None:
    silent = make_video(tmp_path / "silent.mp4", 6, 30, (0.0, 6.0))
    src = tmp_path / "src.mp4"
    ffmpeg("-i", str(silent), "-f", "lavfi", "-i", "sine=440:r=48000:d=2", "-c:v", "copy", "-c:a", "aac", str(src))

    dst = export(src, [(4.0, 5.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert duration(dst) == pytest.approx(1.0, abs=0.05)


@needs_ffmpeg
def test_a_portrait_video_stays_upright(tmp_path: Path) -> None:
    flat = make_video(tmp_path / "flat.mp4", 4, 30, (0.0, 4.0))
    src = tmp_path / "src.mp4"
    ffmpeg("-display_rotation", "90", "-i", str(flat), "-c", "copy", str(src))

    dst = export(src, [(0.0, 1.0), (2.0, 3.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    def turned(path: Path) -> tuple[float, ...]:
        asset = AVF.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(path)), None)
        return tuple(asset.tracksWithMediaType_(AVF.AVMediaTypeVideo)[0].preferredTransform())[:4]

    height, width = frames(flat)[0].shape[:2]
    assert turned(src) != turned(flat) and turned(dst) == turned(flat)  # turned in the picture itself
    assert frames(dst)[0].shape[:2] == (width, height)


def test_a_failed_stretch_ends_the_export_with_its_error_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = make_video(tmp_path / "src.mp4", 20, 30, (0.0, 20.0))
    real, started, finished = trim._encode, [], []

    def encode(name, comp, preset, out, *args, **kw) -> None:
        started.append(out.name)
        if out.name == "1.mp4":
            raise OSError("disk full")
        real(name, comp, preset, out, *args, **kw)
        finished.append(out.name)

    monkeypatch.setattr(trim, "_encode", encode)

    with pytest.raises(OSError, match="disk full"):
        export(video, [(k, k + 0.8) for k in range(20)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert "joined.mp4" not in started and len(finished) < 10  # the queued ones end at once
    assert [p.name for p in tmp_path.iterdir()] == ["src.mp4"]


def test_a_leftover_folder_that_reports_errors_as_it_goes_is_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))
    (tmp_path / trim.PARTIAL).mkdir()
    real = shutil.rmtree

    def rmtree(path, ignore_errors: bool = False) -> None:  # as on exFAT, where ._ files go with their file
        real(path, ignore_errors=True)
        if not ignore_errors:
            raise FileNotFoundError("._0.mp4")

    monkeypatch.setattr(trim.shutil, "rmtree", rmtree)

    assert export(video, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: False).is_file()


def test_a_stretch_past_the_last_frame_is_left_out(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 5, 30, (0.0, 5.0))

    dst = export(video, [(1.0, 2.0), (5.02, 5.3)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert duration(dst) == pytest.approx(1.0, abs=0.05)


@needs_ffmpeg
def test_the_sound_of_a_video_starting_after_zero_is_cut_with_its_picture(tmp_path: Path) -> None:
    silent = make_video(tmp_path / "silent.mp4", 10, 30, (0.0, 10.0))
    src = tmp_path / "src.mp4"  # the picture starts at 2 s, the tone at 5 s: 3 s into the picture
    ffmpeg(
        "-itsoffset", "2", "-i", str(silent), "-f", "lavfi", "-i", "sine=440:r=48000:d=12",
        "-af", "volume=0:enable='lt(t,5)'", "-c:v", "copy", "-c:a", "aac", str(src),
    )

    dst = export(src, [(2.0, 4.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(dst), "-f", "s16le", "-ac", "1", "-ar", "8000", "-"], capture_output=True, check=True
    ).stdout
    loud = np.flatnonzero(np.abs(np.frombuffer(raw, np.int16)) > 500)
    assert loud[0] / 8000 == pytest.approx(1.0, abs=0.05)


def test_what_a_force_quit_left_is_cleared(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))
    (tmp_path / trim.PARTIAL).mkdir()
    (tmp_path / trim.PARTIAL / "0.mp4").write_bytes(b"old")
    (tmp_path / f"{trim.PARTIAL}.mp4.sb-1a2b-otherTracks.mp4").write_bytes(b"old")

    export(video, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.mp4", "src.mp4"]


def test_h264_is_offered_for_older_players(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))

    hevc = export(video, [(0.0, 1.0)], tmp_path / "hevc.mp4", lambda _: None, lambda: False, Format.HEVC)
    h264 = export(video, [(0.0, 1.0)], tmp_path / "h264.mp4", lambda _: None, lambda: False, Format.H264)

    assert fourcc(hevc).lower() in ("hevc", "hvc1", "hev1") and fourcc(h264).lower() in ("avc1", "h264")


def test_trim_writes_into_the_chosen_folder(tmp_path: Path, bright_is_the_person: None) -> None:
    video = make_video(tmp_path / "src.mp4", 3, 12, (1.0, 2.0))
    folder = tmp_path / "out" / "trims"

    dst, _ = trim_video(None, video, "Anna", 0.35, lambda _: None, lambda: False, TrimOptions(folder=folder))  # type: ignore[arg-type,misc]

    assert dst == folder / "src.Anna.mp4" and dst.is_file()


def test_a_cancelled_export_writes_nothing(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 3, 30, (0.0, 3.0))
    dst = tmp_path / "out.mp4"

    with pytest.raises(TrimCancelled):
        export(video, [(0.0, 3.0)], dst, lambda _: None, lambda: True)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.mp4"]


def test_export_never_replaces_a_file_at_its_name(tmp_path: Path) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))
    taken = tmp_path / "out.mp4"
    taken.write_bytes(b"keep me")

    got = export(video, [(0.0, 1.0)], taken, lambda _: None, lambda: False)

    assert got == tmp_path / "out 2.mp4" and got.stat().st_size > 0
    assert taken.read_bytes() == b"keep me"


class StuckSession:
    """An export session whose progress never moves and that never finishes, until cancelled."""

    def __init__(self) -> None:
        self.cancelled = False
        self.done = None

    def exportAsynchronouslyWithCompletionHandler_(self, done) -> None:  # noqa: N802 (Objective-C name)
        self.done = done

    def progress(self) -> float:
        return 0.3

    def cancelExport(self) -> None:  # noqa: N802
        self.cancelled = True
        self.done()

    def status(self) -> int:
        return AVF.AVAssetExportSessionStatusCancelled if self.cancelled else AVF.AVAssetExportSessionStatusExporting


def test_a_stalled_export_is_cancelled_and_reported() -> None:
    session = StuckSession()

    with pytest.raises(ExportStalled):
        trim._await(session, lambda _: None, lambda: False, stall=0.5)

    assert session.cancelled


def test_a_person_in_the_first_coarse_step_of_a_long_video_is_found(tmp_path: Path, bright_is_the_person: None) -> None:
    # the fine window then starts at 0, after the coarse pass left the decoder at the end
    found = search(make_video(tmp_path / "long.mp4", 120, 6, (0.0, 3.0)))

    assert len(found.stretches) == 1 and found.stretches[0] == pytest.approx((0.0, 3.0), abs=0.01)


class GrowingSession:
    """An export whose progress holds at 90 % while its file keeps growing, then finishes."""

    def __init__(self, out: Path, polls: int) -> None:
        self.out, self.polls, self.cancelled, self.done = out, polls, False, None

    def exportAsynchronouslyWithCompletionHandler_(self, done) -> None:  # noqa: N802 (Objective-C name)
        self.done = done

    def progress(self) -> float:
        with self.out.open("ab") as fh:
            fh.write(b"x" * 1024)
        self.polls -= 1
        if self.polls == 0:
            self.done()
        return 0.9

    def cancelExport(self) -> None:  # noqa: N802
        self.cancelled = True

    def status(self) -> int:
        return AVF.AVAssetExportSessionStatusCompleted


def test_an_export_whose_file_still_grows_is_not_a_stall(tmp_path: Path) -> None:
    session = GrowingSession(tmp_path / "out.mp4", polls=8)  # about 2 s of polls, past the 0.5 s stall

    trim._await(session, lambda _: None, lambda: False, tmp_path / "out.mp4", stall=0.5)

    assert not session.cancelled


def test_a_stalled_export_is_started_again_until_its_last_try(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))
    real, calls = trim._await, []

    def stall_until_the_last(session, *args) -> None:
        calls.append(session)
        if len(calls) < trim.EXPORT_TRIES:
            session.cancelExport()
            raise ExportStalled("stuck")
        real(session, *args)

    monkeypatch.setattr(trim, "_await", stall_until_the_last)

    dst = export(video, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert len(calls) == trim.EXPORT_TRIES + 1  # the last is the join
    assert duration(dst) == pytest.approx(1.0, abs=0.05)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.mp4", "src.mp4"]


def test_an_export_that_stalls_every_time_is_an_error_and_leaves_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))
    calls = []

    def stall(session, *args) -> None:
        calls.append(session)
        raise ExportStalled("stuck")

    monkeypatch.setattr(trim, "_await", stall)

    with pytest.raises(ExportStalled):
        export(video, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert len(calls) == trim.EXPORT_TRIES
    assert [p.name for p in tmp_path.iterdir()] == ["src.mp4"]


def test_a_stall_after_cancel_is_not_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = make_video(tmp_path / "src.mp4", 2, 30, (0.0, 2.0))
    calls = []
    cancel = []

    def stall(session, *args) -> None:
        calls.append(session)
        cancel.append(True)
        raise ExportStalled("stuck")

    monkeypatch.setattr(trim, "_await", stall)

    with pytest.raises(ExportStalled):
        export(video, [(0.0, 1.0)], tmp_path / "out.mp4", lambda _: None, lambda: bool(cancel))

    assert len(calls) == 1


def test_an_unwritable_folder_fails_before_the_search(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    monkeypatch.setattr(trim, "find_person", lambda *_: pytest.fail("searched before checking the folder"))
    try:
        with pytest.raises(PermissionError):
            trim_video(None, tmp_path / "v.mp4", "Anna", 0.35, lambda _: None, lambda: False,  # type: ignore[arg-type]
                       TrimOptions(folder=locked / "trims"))
    finally:
        locked.chmod(0o700)



def test_a_read_only_folder_beside_the_video_fails_before_the_search(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    locked = tmp_path / "card"
    locked.mkdir()
    locked.chmod(0o500)
    monkeypatch.setattr(trim, "find_person", lambda *_: pytest.fail("searched before checking the folder"))
    try:
        with pytest.raises(PermissionError, match="card"):
            trim_video(None, locked / "v.mp4", "Anna", 0.35, lambda _: None, lambda: False)  # type: ignore[arg-type]
    finally:
        locked.chmod(0o700)

class SlowCancelSession(StuckSession):
    """A session that takes a second to stop once cancelled, as an export onto a slow share does."""

    def cancelExport(self) -> None:  # noqa: N802
        import threading

        if not self.cancelled:
            self.cancelled = True
            threading.Timer(1.0, self.done).start()


def test_a_user_cancel_that_outlasts_the_stall_reads_as_a_cancel() -> None:
    with pytest.raises(TrimCancelled):
        trim._await(SlowCancelSession(), lambda _: None, lambda: True, stall=0.5)


@needs_ffmpeg
@pytest.mark.parametrize("fmt", trim.Format)
@pytest.mark.parametrize(("codec", "rate"), [("libx264", "24000/1001"), ("hevc_videotoolbox", "30")])
def test_the_trimmed_video_is_one_edit_of_whole_frames(tmp_path: Path, codec: str, rate: str, fmt: trim.Format) -> None:
    """VLC shows no picture from a second edit on. Each cut once left one when the video was already in the chosen
    format, and some did when a part ended in a sliver of a frame."""
    src = tmp_path / "src.mp4"
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=s=320x240:r={rate}:d=40", "-pix_fmt", "yuv420p", "-c:v", codec, "-tag:v",
           "hvc1" if "hevc" in codec else "avc1", str(src))
    keep = [(k * 2 + 0.013 * k, k * 2 + 0.9 + 0.017 * k) for k in range(18)]

    dst = export(src, keep, tmp_path / "out.mp4", lambda _: None, lambda: False, fmt)

    asset = AVF.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(dst)), None)
    (track,) = asset.tracksWithMediaType_(AVF.AVMediaTypeVideo)
    assert len(track.segments()) == 1
    shown = np.sort(probe(dst, "packet=pts_time"))
    fps = 30 if rate == "30" else 24000 / 1001
    assert np.diff(shown) == pytest.approx(1 / fps, abs=2e-4)
    assert trim.CMTimeGetSeconds(track.timeRange().duration) == pytest.approx(len(shown) / fps, abs=0.01)


@needs_ffmpeg
def test_a_portrait_video_already_in_the_chosen_format_stays_upright_and_whole(tmp_path: Path) -> None:
    flat, src = tmp_path / "flat.mp4", tmp_path / "src.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=4", "-c:v", "hevc_videotoolbox", "-tag:v", "hvc1", str(flat))
    ffmpeg("-display_rotation", "90", "-i", str(flat), "-c", "copy", str(src))

    dst = export(src, [(0.0, 1.0), (2.0, 3.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    before, after = frames(src)[0].astype(int), frames(dst)[0].astype(int)
    assert before.shape == after.shape == (320, 240, 3)
    assert np.abs(before - after).mean() < 12


@needs_ffmpeg
@pytest.mark.parametrize("fmt", trim.Format)
def test_the_trimmed_video_keeps_to_the_source_bitrate(tmp_path: Path, fmt: trim.Format) -> None:
    src = tmp_path / "src.mp4"
    ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=30:d=20,noise=alls=12:allf=t", "-pix_fmt", "yuv420p", "-b:v", "1500k",
        "-maxrate", "1500k", "-bufsize", "3000k", str(src),
    )

    dst = export(src, [(2.0, 9.0), (11.0, 18.0)], tmp_path / "out.mp4", lambda _: None, lambda: False, fmt)

    assert len(probe(dst, "packet=duration_time")) == 14 * 30
    assert dst.stat().st_size / 14 <= 1.3 * src.stat().st_size / 20


def test_a_join_waits_while_its_file_grows_and_gives_up_when_it_stops(tmp_path: Path) -> None:
    out = tmp_path / "out.mp4"
    grows = iter(range(1, 60))

    def ready() -> bool:
        size = next(grows, None)
        if size is not None:
            out.write_bytes(b"x" * size)
        return size is None

    trim._until(ready, lambda: False, out, stall=0.05)
    with pytest.raises(OSError, match="stopped moving"):
        trim._until(lambda: False, lambda: False, out, stall=0.05)
    with pytest.raises(TrimCancelled):
        trim._until(lambda: False, lambda: True, out)


def test_a_join_can_be_cancelled(tmp_path: Path) -> None:
    piece = make_video(tmp_path / "piece.mp4", 2, 30, (0.0, 2.0))

    trim._chain([piece, piece], tmp_path / "whole.mp4", lambda _: None, lambda: False)
    assert len(frames(tmp_path / "whole.mp4")) == 120

    checks: list[int] = []
    real = trim._until

    def busy(_ready, cancelled, out: Path) -> None:  # a writer that is never ready
        checks.append(1)
        real(lambda: False, cancelled, out)

    with pytest.MonkeyPatch.context() as patch, pytest.raises(TrimCancelled):
        patch.setattr(trim, "_until", busy)
        trim._chain([piece], tmp_path / "stopped.mp4", lambda _: None, lambda: True)
    assert checks and not (tmp_path / "stopped.mp4").exists()


@needs_ffmpeg
@pytest.mark.parametrize("keep", [[(0.0, 0.02), (1.0, 5.0)], [(1.0, 5.0), (6.0, 6.02), (7.0, 9.0)]])
def test_stretches_whose_frames_are_reordered_differently_join(tmp_path: Path, keep: list[tuple[float, float]]) -> None:
    """A stretch of a frame or two is encoded without frames out of order, a longer one with them."""
    src = tmp_path / "src.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=10", "-pix_fmt", "yuv420p", str(src))

    dst = export(src, keep, tmp_path / "out.mp4", lambda _: None, lambda: False, Format.H264)

    decoded = probe(dst, "packet=dts_time")
    assert decoded == sorted(set(decoded))
    assert np.diff(np.sort(probe(dst, "packet=pts_time"))) == pytest.approx(1 / 30, abs=2e-4)
    assert len(decoded) == sum(max(1, round((b - a) * 30)) for a, b in keep)


@needs_ffmpeg
def test_a_video_whose_edit_opens_inside_a_frame_is_cut_from_its_start(tmp_path: Path) -> None:
    whole, src = tmp_path / "whole.mp4", tmp_path / "src.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=6", "-pix_fmt", "yuv420p", str(whole))
    ffmpeg("-ss", "1.01", "-i", str(whole), "-c", "copy", str(src))

    dst = export(src, [(0.0, 1.0), (2.0, 3.0)], tmp_path / "out.mp4", lambda _: None, lambda: False)

    assert duration(dst) == pytest.approx(2.0, abs=0.1)


@needs_ffmpeg
@pytest.mark.parametrize(
    ("keep", "seconds"),
    [([(0.0, 1.0), (2.9, 3.5)], 1.12), ([(4.9, 6.0)], 1.1), ([(3.5, 4.5), (6.0, 7.0)], 2.0)],
)
def test_a_stretch_may_end_or_start_in_a_gap_of_the_video(
    tmp_path: Path, keep: list[tuple[float, float]], seconds: float
) -> None:
    """Encoded from another format, a stretch that runs into a gap ends with the last frame before it."""
    whole, src = tmp_path / "whole.mp4", tmp_path / "src.mov"
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240:r=30:d=8", "-pix_fmt", "yuv420p", str(whole))
    movie, _ = AVF.AVMutableMovie.alloc().initWithURL_options_error_(NSURL.fileURLWithPath_(str(whole)), None, None)
    gap = trim.CMTimeRangeMake(*(trim.CMTimeMakeWithSeconds(t, 600) for t in (3.015, 2.0)))
    movie.tracksWithMediaType_(AVF.AVMediaTypeVideo)[0].insertEmptyTimeRange_(gap)
    ok, err = movie.writeMovieHeaderToURL_fileType_options_error_(
        NSURL.fileURLWithPath_(str(src)), AVF.AVFileTypeQuickTimeMovie, AVF.AVMovieWritingAddMovieHeaderToDestination, None
    )
    assert ok, err

    dst = export(src, keep, tmp_path / "out.mp4", lambda _: None, lambda: False)

    (track,) = trim.open_asset(dst).tracksWithMediaType_(AVF.AVMediaTypeVideo)
    assert trim.CMTimeGetSeconds(track.timeRange().duration) == pytest.approx(seconds, abs=0.05)
