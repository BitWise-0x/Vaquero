"""Trim: the stretch and window arithmetic, the two-pass frame sampling, and the export."""

import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import AVFoundation as AVF  # noqa: N814 (framework module)
import cv2
import numpy as np
import pytest
from Foundation import NSURL

from vaquero import trim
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


@pytest.fixture
def bright_is_the_person(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trim, "_matches", lambda _m, frame, _t: frame.mean() > 100)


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


def test_only_formats_apple_reads_can_be_trimmed() -> None:
    assert can_trim(Path("a.MOV")) and can_trim(Path("a.mp4")) and can_trim(Path("a.m4v"))
    assert not can_trim(Path("a.mkv")) and not can_trim(Path("a.avi"))


# searching


def test_a_short_video_is_searched_frame_by_frame(tmp_path: Path, bright_is_the_person: None) -> None:
    found = search(make_video(tmp_path / "short.mp4", 4, 12, (1.0, 2.5)))

    assert found.length == pytest.approx(4, abs=0.1)
    assert len(found.stretches) == 1
    start, end = found.stretches[0]
    assert 0.8 <= start <= 1.0 and 2.5 <= end <= 2.8


@pytest.mark.parametrize("coarse_fps", [0.5, 1.0, 2.0])
def test_a_long_video_is_searched_coarse_then_fine(tmp_path: Path, bright_is_the_person: None, coarse_fps: float) -> None:
    video = make_video(tmp_path / "long.mp4", 70, 6, (40.3, 43.0))
    seen: list[float] = []

    found = find_person(None, video, 0.35, seen.append, lambda: False, coarse_fps)  # type: ignore[arg-type]

    assert len(found.stretches) == 1
    start, end = found.stretches[0]
    assert 40.1 <= start <= 40.3 and 43.0 <= end <= 43.3
    assert seen == sorted(seen) and seen[-1] <= trim.SCORE_SHARE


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
    assert len(found.stretches) == 1 and 99.8 <= found.stretches[0][0] <= 100.0 and 103.0 <= found.stretches[0][1] <= 103.3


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
    assert 50.2 <= start <= 50.5 and 53.5 <= end <= 53.8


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

    assert len(found.stretches) == 1 and found.stretches[0][0] == 0.0 and 3.0 <= found.stretches[0][1] <= 3.3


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

    assert len(calls) == trim.EXPORT_TRIES and duration(dst) == pytest.approx(1.0, abs=0.05)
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
