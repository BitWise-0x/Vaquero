"""The two decoders: the same frames at the same times, upright, from any start."""

from pathlib import Path

import cv2
import numpy as np
import objc
import pytest

from tests.test_trim import ffmpeg, make_video, needs_ffmpeg
from vaquero import engine, trim, video
from vaquero.video import HardwareFrames, Landing, SoftwareFrames


def read(decoder: type, path: Path, start: float = 0.0, count: int = 10_000) -> list[tuple[float, np.ndarray]]:
    """(time, pixels) of up to count frames from start on, as Trim's search takes them."""
    source = decoder(path)
    try:
        out = []
        more = source.seek(start) is not Landing.END
        while more and len(out) < count:
            if source.time + 1e-3 >= start:
                out.append((source.time, source.frame()))
            more = source.grab()
        return out
    finally:
        source.close()


def pattern(path: Path, *args: str, seconds: float = 4, size: str = "320x240") -> Path:
    ffmpeg("-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={seconds}", "-pix_fmt", "yuv420p", *args, str(path))
    return path


@needs_ffmpeg
@pytest.mark.parametrize("codec", [("libx264",), ("libx265", "-tag:v", "hvc1", "-x265-params", "log-level=none")])
@pytest.mark.parametrize("start", [0.0, 0.03, 1.0, 2.517])
def test_both_decoders_give_the_same_frames(tmp_path: Path, codec: tuple[str, ...], start: float) -> None:
    path = pattern(tmp_path / "a.mp4", "-c:v", *codec)

    fast, slow = read(HardwareFrames, path, start), read(SoftwareFrames, path, start)

    assert [t for t, _ in fast] == pytest.approx([t for t, _ in slow], abs=1e-3)
    assert max(np.abs(a.astype(int) - b).mean() for (_, a), (_, b) in zip(fast, slow, strict=True)) < 3


@needs_ffmpeg
@pytest.mark.parametrize("angle", [90, 180, 270])
def test_a_rotated_video_is_read_upright(tmp_path: Path, angle: int) -> None:
    flat = pattern(tmp_path / "flat.mp4", "-c:v", "libx264", seconds=0.5)
    turned = tmp_path / "turned.mp4"
    ffmpeg("-display_rotation", str(angle), "-i", str(flat), "-c", "copy", str(turned))

    (_, fast), (_, slow) = read(HardwareFrames, turned, count=1)[0], read(SoftwareFrames, turned, count=1)[0]

    assert fast.shape == slow.shape == ((240, 320, 3) if angle == 180 else (320, 240, 3))
    assert np.abs(fast.astype(int) - slow).mean() < 3


@needs_ffmpeg
def test_an_odd_size_and_a_tiny_one_are_read(tmp_path: Path) -> None:
    odd = pattern(tmp_path / "odd.mp4", "-vf", "format=yuv444p,crop=161:121:0:0", "-c:v", "mpeg4", seconds=0.5)
    source = HardwareFrames(odd)
    assert source.seek(0.0) is Landing.GOOD
    assert source.frame().shape == source.small().shape == (120, 160, 3)
    source.close()


@needs_ffmpeg
def test_a_clip_cut_between_keyframes_is_timed_as_it_plays(tmp_path: Path) -> None:
    """A copied clip hides the frames before its start behind an edit list; the export cuts on the edited times."""
    whole = pattern(tmp_path / "whole.mp4", "-c:v", "libx264", "-g", "60", seconds=6)
    clip = tmp_path / "clip.mp4"
    ffmpeg("-ss", "3.01", "-i", str(whole), "-c", "copy", str(clip))
    shown = read(HardwareFrames, clip)

    assert shown[0][0] == 0.0
    time, frame = next((t, f) for t, f in shown if t >= 1.0)
    out = trim.export(clip, [(time + 1e-3, time + 0.5)], tmp_path / "out.mp4", lambda _: None, lambda: False)
    first = read(HardwareFrames, out, count=1)[0][1]

    differ = {t: np.abs(f.astype(int) - first).mean() for t, f in shown}
    assert min(differ, key=differ.get) == time
    assert np.abs(frame.astype(int) - first).mean() < 5


@needs_ffmpeg
def test_a_video_starting_a_little_late_gives_its_first_frame_once(tmp_path: Path) -> None:
    # it starts at 1001/24000 s, between two of the 1/6000 s ticks times are rounded to
    late = ("-output_ts_offset", "0.0417083", "-movie_timescale", "24000")
    path = pattern(tmp_path / "late.mp4", "-c:v", "libx264", "-bf", "0", *late, seconds=1)
    start = video.media_start(video.open_asset(path).tracksWithMediaType_("vide")[0])
    assert start == pytest.approx(1001 / 24000, abs=1e-6)

    times = [t for t, _ in read(HardwareFrames, path)]

    assert times == pytest.approx([k / 30 for k in range(30)], abs=2e-3)


def test_a_start_past_the_end_finds_no_frame(tmp_path: Path) -> None:
    path = make_video(tmp_path / "short.mp4", 2, 12, (0.0, 2.0))
    source = HardwareFrames(path)
    assert source.seek(10.0) is Landing.END
    assert source.seek(1.0) is Landing.GOOD and source.time == pytest.approx(1.0 - video.LEAD)
    source.close()


@pytest.mark.parametrize("content", [b"", b"not a video" * 100])
def test_a_file_the_media_engine_cannot_open_says_so(tmp_path: Path, content: bytes) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(content)
    with pytest.raises(video.Undecodable):
        HardwareFrames(bad)


@needs_ffmpeg
@pytest.mark.parametrize("damage", ["truncated", "zeroed"])
def test_a_damaged_video_is_an_error_not_an_early_end(tmp_path: Path, damage: str) -> None:
    path = pattern(tmp_path / "a.mp4", "-c:v", "libx264", "-g", "30", "-movflags", "+faststart", seconds=10)
    data = bytearray(path.read_bytes())
    half = len(data) // 2
    if damage == "truncated":
        del data[half:]
    else:
        data[half : half + len(data) // 8] = bytes(len(data) // 8)
    path.write_bytes(data)

    with pytest.raises(video.Undecodable):
        read(HardwareFrames, path)


@pytest.mark.parametrize("error", [objc.error("raised"), cv2.error("raised"), ValueError("raised")])
def test_any_failure_of_the_media_engine_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    source = HardwareFrames(make_video(tmp_path / "a.mp4", 1, 12, (0.0, 1.0)))

    def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr(video, "CMSampleBufferGetImageBuffer", fail)
    with pytest.raises(video.Undecodable):
        source.seek(0.0)
    source.close()


def test_a_video_the_media_engine_gives_up_on_is_searched_in_software(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_video(tmp_path / "a.mp4", 100, 6, (60.0, 65.0))
    face = trim.Look(1.0, np.zeros(4), np.zeros(4))
    monkeypatch.setattr(trim, "_looks", lambda _m, frame: [face] if frame.mean() > 100 else [])

    class Failing(HardwareFrames):
        def grab(self) -> bool:
            if self.time > 40.0:
                raise video.Undecodable("damaged")
            return super().grab()

    monkeypatch.setattr(trim, "HardwareFrames", Failing)
    shown: list[float] = []

    found = trim.find_person(None, path, 0.35, shown.append, lambda: False, margin=0.5)  # type: ignore[arg-type]

    assert found.stretches == [(pytest.approx(60.0, abs=0.01), pytest.approx(65.0, abs=0.01))]
    assert shown == sorted(shown)


@needs_ffmpeg
def test_a_scan_takes_the_same_frames_from_both_decoders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = pattern(tmp_path / "a.mp4", "-c:v", "libx264", seconds=5)
    fast = list(engine.video_frames(path))

    def refuse(_: Path) -> None:
        raise video.Undecodable("no decoder for it")

    monkeypatch.setattr(video, "HardwareFrames", refuse)
    slow = list(engine.video_frames(path))

    assert len(fast) == len(slow) == engine.MIN_VIDEO_FRAMES
    assert max(np.abs(a.astype(int) - b).mean() for a, b in zip(fast, slow, strict=True)) < 3


def test_a_scan_goes_on_in_software_where_the_media_engine_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_video(tmp_path / "a.mp4", 20, 12, (0.0, 20.0))
    used: list[float] = []

    class Failing(HardwareFrames):
        def seek(self, start: float) -> Landing:
            used.append(start)
            if start > 10.0:
                raise video.Undecodable("damaged")
            return super().seek(start)

    monkeypatch.setattr(video, "HardwareFrames", Failing)

    assert len(list(engine.video_frames(path))) == engine.MIN_VIDEO_FRAMES
    assert used == [1.0, 3.0, 5.0, 7.0, 9.0, 11.0]
