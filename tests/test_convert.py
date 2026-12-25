import shutil
import subprocess
import sys
from pathlib import Path

import AVFoundation as AVF
import cv2
import numpy as np
import pytest

from vaquero import convert, trim
from vaquero.convert import ConvertCancelled, ConvertError, How, NoRoom
from vaquero.video import HardwareFrames, media_start, open_asset, unplayable

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")

X264 = ("-c:v", "libx264", "-pix_fmt", "yuv420p")
X265 = ("-c:v", "libx265", "-x265-params", "log-level=none", "-pix_fmt", "yuv420p")
AAC = ("-c:a", "aac")
VIDEOS = {
    "hev1.mp4": (*X265, "-tag:v", "hev1", *AAC),
    "hev1_10bit.mp4": (*X265[:-1], "yuv420p10le", "-tag:v", "hev1", *AAC),
    "h264_ac3.mkv": (*X264, "-c:a", "ac3"),
    "h264_dts.mkv": (*X264, "-c:a", "dca", "-strict", "-2"),
    "h264_surround.mkv": (*X264, "-c:a", "flac", "-ac", "6"),
    "hevc_opus.mkv": (*X265, "-c:a", "libopus"),
    "mpeg2.mkv": ("-c:v", "mpeg2video", "-c:a", "mp2"),
    "vp9.mp4": ("-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", *AAC),
    "h264.avi": (*X264, "-c:a", "libmp3lame"),
    "xvid.avi": ("-c:v", "mpeg4", "-bf", "2", "-vtag", "XVID", "-c:a", "libmp3lame"),
}
# dark, then bright from 2 to 4 s, with a tone in the bright part only
PICTURE = "color=black:s=320x240:r=24:d=6,drawbox=c=white:t=fill:enable='between(t,2,3.99)'"
SOUND = "sine=440:d=6:r=48000,volume=0:enable='not(between(t,2,4))'"


def make(path: Path, *codecs: str, sound: bool = True) -> Path:
    inputs = ["-f", "lavfi", "-i", PICTURE, *(["-f", "lavfi", "-i", SOUND] if sound else [])]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, *codecs, str(path)], check=True, capture_output=True)
    return path


def bright(path: Path) -> list[float]:
    """When the bright frames of the video show, on the clock its sound is on."""
    frames, times = HardwareFrames(path), []
    late = media_start(frames.track)
    more = frames.seek(0) is not None
    while more:
        if frames.small().mean() > 128:
            times.append(late + frames.time)
        more = frames.grab()
    frames.close()
    return times


def loud(path: Path) -> tuple[float, float]:
    """Where the sound of the video starts and stops."""
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-copyts", "-i", str(path), "-af", "aresample=async=1:first_pts=0", "-ac", "1",
         "-ar", "8000", "-f", "s16le", "-"]
    )
    heard = np.flatnonzero(np.abs(np.frombuffer(raw, np.int16).astype(int)) > 300) / 8000
    return float(heard[0]), float(heard[-1])


@pytest.fixture
def bright_is_the_person(monkeypatch: pytest.MonkeyPatch) -> None:
    look = trim.Look(1.0, np.array([0.0, 0.0, 100.0, 100.0]), np.eye(4)[0])
    monkeypatch.setattr(trim, "_looks", lambda _m, frame: [look] if frame.mean() > 100 else [])


def trim_it(src: Path, cancelled=lambda: False, progress=lambda _: None, **options):
    options = trim.TrimOptions(whole_shot=0, margin=0, **options)
    return trim.trim_video(None, src, "Anna", 0.35, progress, cancelled, options)  # type: ignore[arg-type]


@pytest.mark.parametrize("name", VIDEOS)
def test_a_video_macos_cannot_read_is_trimmed_with_its_sound(
    tmp_path: Path, bright_is_the_person: None, name: str
) -> None:
    src = make(tmp_path / name, *VIDEOS[name])
    assert unplayable(src)
    shown: list[float] = []

    dst, _ = trim_it(src, progress=shown.append)

    assert unplayable(dst) == ""
    times = bright(dst)
    assert 46 <= len(times) <= 50  # two seconds at 24 a second
    start, stop = loud(dst)
    assert start == pytest.approx(times[0], abs=0.1) and stop == pytest.approx(times[-1], abs=0.15)
    assert shown == sorted(shown) and shown[-1] == 1.0
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([name, dst.name])


@pytest.mark.parametrize("name", ["h264_ac3.mkv", "h264.avi", "xvid.avi", "vp9.mp4"])
def test_the_copy_shows_the_same_frames_at_the_same_times(tmp_path: Path, name: str) -> None:
    src = make(tmp_path / name, *VIDEOS[name])
    (tmp_path / "work").mkdir()

    copy, _ = trim._playable(src, "", tmp_path / "work", lambda _: None, lambda: False)

    times = bright(copy)
    assert len(times) == 48
    assert times[0] == pytest.approx(2.0, abs=0.05) and times[-1] == pytest.approx(3.96, abs=0.05)


def test_a_picture_that_can_be_copied_is_not_encoded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = make(tmp_path / "v.mp4", *VIDEOS["hev1.mp4"])
    (tmp_path / "work").mkdir()
    used: list[How] = []
    real = convert.convert
    monkeypatch.setattr(trim, "convert", lambda s, d, how, *a: (used.append(how), real(s, d, how, *a))[1])

    trim._playable(src, "", tmp_path / "work", lambda _: None, lambda: False)

    assert used == [How.COPY]


def test_a_video_macos_reads_is_not_copied(
    tmp_path: Path, bright_is_the_person: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = make(tmp_path / "v.mp4", *X264, *AAC)
    monkeypatch.setattr(trim, "convert", lambda *_: pytest.fail("a copy was made"))

    assert trim_it(src) is not None


def test_a_rotated_video_stays_upright_when_copied_or_encoded(tmp_path: Path) -> None:
    flat = make(tmp_path / "flat.mp4", *X264, *AAC)
    turned = tmp_path / "turned.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", flat, "-c", "copy", turned], check=True)
    want = HardwareFrames(turned).rotation
    assert want is not None

    for how in How:
        copy = tmp_path / f"{how}.mp4"
        convert.convert(turned, copy, how, lambda _: None, lambda: False)
        assert HardwareFrames(copy).rotation == want


@pytest.mark.parametrize("name", ["mpeg2.mkv", "h264_ac3.mkv", "hevc_opus.mkv"])
def test_a_wide_pixel_video_keeps_its_shape(tmp_path: Path, bright_is_the_person: None, name: str) -> None:
    src = make(tmp_path / "dvd.mkv", "-vf", "setsar=4/3", *VIDEOS[name])

    dst, _ = trim_it(src)

    cap = cv2.VideoCapture(str(dst))
    sar = cap.get(cv2.CAP_PROP_SAR_NUM) / (cap.get(cv2.CAP_PROP_SAR_DEN) or 1)
    width, height = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    assert width * (sar or 1) / height == pytest.approx(16 / 9, abs=0.02)


def test_the_title_and_date_of_an_mkv_are_kept(tmp_path: Path, bright_is_the_person: None) -> None:
    src = make(
        tmp_path / "v.mkv", *VIDEOS["h264_ac3.mkv"], "-metadata", "title=Beach",
        "-metadata", "creation_time=2019-03-04T10:00:00Z",
    )

    dst, _ = trim_it(src)

    values = {str(i.commonKey()): str(i.value()) for i in open_asset(dst).metadata() if i.commonKey()}
    assert values.get("title") == "Beach"
    assert values.get("creationDate", "").startswith("2019-03-04")


def test_a_video_without_sound_is_copied(tmp_path: Path) -> None:
    src = make(tmp_path / "v.mkv", *X264, sound=False)

    convert.convert(src, tmp_path / "copy.mp4", How.COPY, lambda _: None, lambda: False)

    assert unplayable(tmp_path / "copy.mp4") == ""
    assert not open_asset(tmp_path / "copy.mp4").tracksWithMediaType_(AVF.AVMediaTypeAudio)


@pytest.mark.parametrize("content", [b"", b"not a video" * 100, b"ffconcat version 1.0\nfile other.mp4\n"])
def test_a_file_that_is_no_video_fails_with_its_name_and_leaves_nothing(tmp_path: Path, content: bytes) -> None:
    src = tmp_path / "v.mkv"
    src.write_bytes(content)
    make(tmp_path / "other.mp4", *X264)  # what the playlist points at

    with pytest.raises(OSError, match=r"v\.mkv cannot be read"):
        trim_it(src)

    assert sorted(p.name for p in tmp_path.iterdir()) == ["other.mp4", "v.mkv"]


def test_cancelling_the_copy_stops_it_and_leaves_nothing(
    tmp_path: Path, bright_is_the_person: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = make(tmp_path / "v.mkv", *X264)
    monkeypatch.setattr(convert, "_command", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])

    with pytest.raises(trim.TrimCancelled):
        trim_it(src, cancelled=lambda: True)

    assert [p.name for p in tmp_path.iterdir()] == ["v.mkv"]


def test_a_full_disk_is_reported_before_the_copy_starts(tmp_path: Path) -> None:
    src = make(tmp_path / "v.mkv", *X264)

    with pytest.raises(NoRoom, match="not enough room"):
        convert.convert(src, tmp_path / "copy.mp4", How.COPY, lambda _: None, lambda: False, spare=1 << 60)


def test_a_converter_that_dies_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = make(tmp_path / "v.mkv", *X264)
    monkeypatch.setattr(convert, "_command", lambda: [sys.executable, "-c", "import os; os.abort()"])

    with pytest.raises(ConvertError, match="converter stopped"):
        convert.convert(src, tmp_path / "copy.mp4", How.COPY, lambda _: None, lambda: False)


def test_a_cancel_while_it_runs_ends_the_process(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = make(tmp_path / "v.mkv", *X264)
    started: list[subprocess.Popen] = []
    real = subprocess.Popen
    monkeypatch.setattr(convert, "_command", lambda: [sys.executable, "-c", "import time; time.sleep(60)"])
    monkeypatch.setattr(convert.subprocess, "Popen", lambda *a, **k: started.append(real(*a, **k)) or started[-1])

    with pytest.raises(ConvertCancelled):
        convert.convert(src, tmp_path / "copy.mp4", How.COPY, lambda _: None, lambda: True)

    assert started[0].poll() is not None


def test_a_clock_that_starts_late_does_not_lower_the_bitrate(tmp_path: Path) -> None:
    plain = make(tmp_path / "plain.mkv", *X264)
    late = tmp_path / "late.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-i", plain, "-c", "copy", "-output_ts_offset", "3600", late], check=True)

    rates = [convert.convert(p, tmp_path / "c.mp4", How.COPY, lambda _: None, lambda: False).bitrate for p in (plain, late)]

    assert rates[0] > 0 and rates[1] == pytest.approx(rates[0], rel=0.02)


# units that hold no picture, and zeros, which the decoder refuses
@pytest.mark.parametrize(("lost", "start"), [(range(7), b"\0\0\0\1\x0c\xff"), (range(20, 30), b"")])
def test_frames_lost_in_an_avi_do_not_shift_the_rest(tmp_path: Path, lost: range, start: bytes) -> None:
    src = make(tmp_path / "v.avi", *X264, "-g", "24", "-c:a", "libmp3lame")
    data, n = bytearray(src.read_bytes()), 0
    at, index = data.find(b"movi"), data.find(b"idx1")
    while 0 <= (at := data.find(b"00dc", at)) < index:
        size = int.from_bytes(data[at + 4 : at + 8], "little")
        if n in lost:
            data[at + 8 : at + 8 + size] = start.ljust(size, b"\0")
        at, n = at + 8 + size, n + 1
    assert n == 144
    src.write_bytes(data)

    convert.convert(src, tmp_path / "copy.mp4", How.ENCODE, lambda _: None, lambda: False)

    times, heard = bright(tmp_path / "copy.mp4"), loud(tmp_path / "copy.mp4")
    assert times[0] == pytest.approx(2.0, abs=0.09) and times[-1] == pytest.approx(3.96, abs=0.09)
    assert heard[0] == pytest.approx(times[0], abs=0.1) and heard[1] == pytest.approx(times[-1], abs=0.15)


def test_sound_that_switches_from_mono_to_stereo_is_kept(tmp_path: Path) -> None:
    parts = [make(tmp_path / f"{n}.ts", *X264, "-c:a", "mp2", "-ac", n) for n in ("1", "2")]
    joined = tmp_path / "joined.ts"
    joined.write_bytes(b"".join(p.read_bytes() for p in parts))
    src = tmp_path / "v.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-fflags", "+genpts", "-i", f"concat:{parts[0]}|{parts[1]}", "-c", "copy", src],
                   check=True, capture_output=True)

    convert.convert(src, tmp_path / "copy.mp4", How.COPY, lambda _: None, lambda: False)

    assert unplayable(tmp_path / "copy.mp4") == ""
    start, stop = loud(tmp_path / "copy.mp4")
    times = bright(tmp_path / "copy.mp4")
    assert start == pytest.approx(times[0], abs=0.1) and stop == pytest.approx(times[-1], abs=0.15)


def test_sound_that_switches_and_steps_back_is_kept(tmp_path: Path) -> None:
    first = make(tmp_path / "1.ts", *X264, "-c:a", "mp2", "-ac", "1")
    second = make(tmp_path / "2.ts", *X264, "-c:a", "mp2", "-ac", "2", "-output_ts_offset", "5.94")
    src = tmp_path / "v.mkv"  # a capture under the wrong name
    src.write_bytes(first.read_bytes() + second.read_bytes())

    convert.convert(src, tmp_path / "copy.mp4", How.ENCODE, lambda _: None, lambda: False)

    times, heard = bright(tmp_path / "copy.mp4"), loud(tmp_path / "copy.mp4")
    assert len(times) == 96 and heard[0] == pytest.approx(times[0], abs=0.1) and heard[1] == pytest.approx(times[-1], abs=0.15)


@pytest.mark.parametrize("extra", [("-output_ts_offset", "3600"), ("-af", "apad=whole_dur=12")])
def test_a_whole_mkv_is_not_reported_as_cut_short(
    tmp_path: Path, bright_is_the_person: None, caplog: pytest.LogCaptureFixture, extra: tuple[str, ...]
) -> None:
    assert trim_it(make(tmp_path / "v.mkv", *VIDEOS["h264_ac3.mkv"], *extra)) is not None

    assert "could be read only to" not in caplog.text


@pytest.mark.parametrize("ext", ["mp4", "mkv"])
def test_a_video_cut_short_is_still_reported(
    tmp_path: Path, bright_is_the_person: None, caplog: pytest.LogCaptureFixture, ext: str
) -> None:
    whole = make(tmp_path / f"whole.{ext}", *X264, "-g", "24", *AAC, *(["-movflags", "+faststart"] if ext == "mp4" else []))
    src = tmp_path / f"v.{ext}"
    src.write_bytes(whole.read_bytes()[: int(whole.stat().st_size * 0.65)])

    assert trim_it(src) is not None

    assert "could be read only to" in caplog.text
