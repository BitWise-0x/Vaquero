import csv
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from vaquero import engine
from vaquero.engine import (
    Conflict,
    Transfer,
    TransferCounts,
    list_media,
    pack_models,
    transfer_matches,
)


def touch(p: Path, data: bytes = b"x") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def test_list_media_is_top_level_only(tmp_path: Path) -> None:
    touch(tmp_path / "a.JPG")
    touch(tmp_path / "b.mp4")
    touch(tmp_path / "notes.txt")
    touch(tmp_path / ".hidden.jpg")
    touch(tmp_path / "sub" / "c.jpg")
    assert [p.name for p in list_media(tmp_path, include_videos=True)] == ["a.JPG", "b.mp4"]
    assert [p.name for p in list_media(tmp_path, include_videos=False)] == ["a.JPG"]


def test_list_media_recursive_skips_hidden_and_destination(tmp_path: Path) -> None:
    touch(tmp_path / "a.jpg")
    touch(tmp_path / "sub" / "b.jpg")
    touch(tmp_path / ".cache" / "c.jpg")
    touch(tmp_path / "dest" / "d.jpg")
    found = list_media(tmp_path, include_videos=False, recursive=True, exclude=tmp_path / "dest")
    assert [p.relative_to(tmp_path).as_posix() for p in found] == ["a.jpg", "sub/b.jpg"]


def test_pack_models_needs_detector_and_recognizer(tmp_path: Path) -> None:
    touch(tmp_path / "l" / "det_10g.onnx")
    touch(tmp_path / "l" / "w600k_r50.onnx")
    touch(tmp_path / "l" / "genderage.onnx")
    touch(tmp_path / "a" / "scrfd_10g_bnkps.onnx")
    touch(tmp_path / "a" / "glintr100.onnx")
    touch(tmp_path / "half" / "det_10g.onnx")
    assert pack_models(tmp_path / "l") == (tmp_path / "l" / "det_10g.onnx", tmp_path / "l" / "w600k_r50.onnx")
    assert pack_models(tmp_path / "a") == (tmp_path / "a" / "scrfd_10g_bnkps.onnx", tmp_path / "a" / "glintr100.onnx")
    assert pack_models(tmp_path / "half") is None


def test_move_keep_both_renames_and_journals(tmp_path: Path) -> None:
    src, dest = tmp_path / "src", tmp_path / "dest"
    a = touch(src / "a.jpg", b"newer")
    b = touch(src / "b.jpg")
    touch(dest / "a.jpg", b"old")
    touch(dest / "a 2.jpg", b"older")
    journal = tmp_path / "moves.csv"

    ticks: list[tuple[int, int]] = []
    moved, failed, *_ = transfer_matches([a, b], dest, journal, lambda d, t: ticks.append((d, t)))

    assert (moved, failed) == (2, 0)
    assert ticks[-1] == (2, 2)
    assert (dest / "a.jpg").read_bytes() == b"old"
    assert (dest / "a 2.jpg").read_bytes() == b"older"
    assert (dest / "a 3.jpg").read_bytes() == b"newer"
    assert not a.exists() and not b.exists()
    assert [r[:3] for r in csv.reader(journal.open())] == [
        [str(a), str(dest / "a 3.jpg"), "moved, renamed"],
        [str(b), str(dest / "b.jpg"), "moved"],
    ]


def test_move_overwrite_replaces(tmp_path: Path) -> None:
    src, dest = tmp_path / "src", tmp_path / "dest"
    a = touch(src / "a.jpg", b"newer")
    touch(dest / "a.jpg", b"old")
    journal = tmp_path / "moves.csv"

    assert transfer_matches([a], dest, journal, conflict=Conflict.OVERWRITE) == TransferCounts(1, 0, 0, replaced=1)
    assert (dest / "a.jpg").read_bytes() == b"newer"
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg"]
    assert [r[:3] for r in csv.reader(journal.open())] == [[str(a), str(dest / "a.jpg"), "moved, overwrote"]]



def test_copy_keeps_the_source(tmp_path: Path) -> None:
    src, dest = tmp_path / "src", tmp_path / "dest"
    a = touch(src / "a.jpg", b"newer")
    touch(dest / "a.jpg", b"old")
    journal = tmp_path / "moves.csv"

    assert transfer_matches([a], dest, journal, mode=Transfer.COPY) == TransferCounts(1, 0, 0)
    assert a.read_bytes() == b"newer"
    assert (dest / "a.jpg").read_bytes() == b"old"
    assert (dest / "a 2.jpg").read_bytes() == b"newer"
    assert [r[:3] for r in csv.reader(journal.open())] == [[str(a), str(dest / "a 2.jpg"), "copied, renamed"]]


MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "buffalo_l"
TIGHT_CROP = os.environ.get("VAQUERO_TIGHT_CROP_SAMPLE")


@pytest.mark.skipif(not (MODEL_DIR.is_dir() and TIGHT_CROP), reason="needs models/buffalo_l and VAQUERO_TIGHT_CROP_SAMPLE")
def test_face_filling_the_frame_is_found() -> None:
    from vaquero.engine import FaceMatcher, read_image

    img = read_image(Path(TIGHT_CROP))
    assert img is not None
    assert FaceMatcher(MODEL_DIR).embeddings(img)


def test_parse_version() -> None:
    from vaquero.remote import parse_version

    assert parse_version("v0.10.2") > parse_version("0.9.9")
    assert parse_version("v1.2.3-beta.1") == (1, 2, 3)


def test_list_media_skips_an_unreadable_subfolder_but_not_an_unreadable_root(tmp_path: Path) -> None:
    touch(tmp_path / "a.jpg")
    locked = tmp_path / "locked"
    touch(locked / "b.jpg")
    locked.chmod(0)
    try:
        assert [p.name for p in list_media(tmp_path, include_videos=False, recursive=True)] == ["a.jpg"]
        with pytest.raises(PermissionError):
            list_media(locked, include_videos=False)
    finally:
        locked.chmod(0o755)


def test_list_media_includes_heic(tmp_path: Path) -> None:
    touch(tmp_path / "IMG_0001.HEIC")
    touch(tmp_path / "IMG_0002.heif")
    assert [p.name for p in list_media(tmp_path, include_videos=False)] == ["IMG_0001.HEIC", "IMG_0002.heif"]


@pytest.mark.skipif(shutil.which("sips") is None, reason="needs macOS sips to write a HEIC file")
def test_heic_decodes_to_bgr(tmp_path: Path) -> None:
    import cv2

    from vaquero.engine import read_image

    png, heic = tmp_path / "red.png", tmp_path / "red.heic"
    img = np.zeros((64, 96, 3), np.uint8)
    img[:, :] = (0, 0, 255)  # BGR red
    cv2.imwrite(str(png), img)
    subprocess.run(["sips", "-s", "format", "heic", str(png), "--out", str(heic)], check=True, capture_output=True)

    out = read_image(heic)
    assert out is not None
    assert out.shape == (64, 96, 3)
    b, g, r = out[32, 48]
    assert r > 200 and g < 60 and b < 60


@pytest.mark.skipif(shutil.which("sips") is None, reason="needs macOS sips to write a HEIC file")
def test_truncated_heic_does_not_raise(tmp_path: Path) -> None:
    import cv2

    from vaquero.engine import read_image

    png, heic = tmp_path / "noise.png", tmp_path / "noise.heic"
    cv2.imwrite(str(png), np.random.default_rng(0).integers(0, 255, (600, 800, 3), dtype=np.uint8))
    subprocess.run(["sips", "-s", "format", "heic", str(png), "--out", str(heic)], check=True, capture_output=True)
    data = heic.read_bytes()
    heic.write_bytes(data[: len(data) // 2])
    out = read_image(heic)
    assert out is None or out.shape[2] == 3


def test_corrupt_heic_reads_as_none(tmp_path: Path) -> None:
    from vaquero.engine import read_image

    assert read_image(touch(tmp_path / "broken.heic", b"not a heif file")) is None


def test_similarity_transform_recovers_rotation_scale_and_shift() -> None:
    from vaquero.engine import ARCFACE_DST, similarity_transform

    a, s, t = np.deg2rad(23.0), 1.7, np.array([12.5, -4.0])
    rot = s * np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    src = ARCFACE_DST.astype(np.float64)
    dst = src @ rot.T + t
    m = similarity_transform(src, dst)
    assert np.allclose(m[:, :2], rot, atol=1e-4)
    assert np.allclose(m[:, 2], t, atol=1e-3)


class FakeMatcher:
    def best_score(self, frames) -> tuple[float, int, int]:
        return (1.0, len(list(frames)), 0)


def slow_loader(slow: set[str], release: threading.Event, failing: set[str] = frozenset()):
    def load(path: Path, video_samples: int) -> list[np.ndarray]:
        if path.name in failing:
            raise OSError("unreadable")
        if path.name in slow:
            release.wait(5)
        return [np.zeros((2, 2, 3), np.uint8)]

    return load


def test_scan_reports_files_past_a_slow_video(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    monkeypatch.setattr(engine, "_load_frames", slow_loader({"a.mov"}, release))
    paths = [Path("a.mov"), *(Path(f"{i}.jpg") for i in range(20))]
    seen = []
    for r in engine.scan(FakeMatcher(), paths):
        seen.append(r.path.name)
        if len(seen) == 20:
            release.set()
    assert seen[-1] == "a.mov"
    assert sorted(seen) == sorted(p.name for p in paths)


def test_scan_cancel_does_not_wait_for_a_slow_video(monkeypatch: pytest.MonkeyPatch) -> None:
    release = threading.Event()
    monkeypatch.setattr(engine, "_load_frames", slow_loader({"a.mov", "b.mov"}, release))
    stop = threading.Event()
    start = time.monotonic()
    results = []
    for r in engine.scan(FakeMatcher(), [Path("a.mov"), Path("b.mov"), Path("c.jpg")], stop.is_set):
        results.append(r.path.name)
        stop.set()
    release.set()
    assert results == ["c.jpg"]
    assert time.monotonic() - start < 2


def test_scan_skips_a_failed_file_and_raises_when_the_folder_is_gone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "_load_frames", slow_loader(set(), threading.Event(), {"bad.jpg"}))
    paths = [Path("bad.jpg"), Path("good.jpg")]
    assert [r.path.name for r in engine.scan(FakeMatcher(), paths)] == ["good.jpg"]
    with pytest.raises(engine.SourceGone):
        list(engine.scan(FakeMatcher(), paths, gone=lambda: True))


def test_scan_keeps_at_most_model_workers_in_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    lock, busy, peak = threading.Lock(), [0], [0]

    class Counting(FakeMatcher):
        def best_score(self, frames):
            with lock:
                busy[0] += 1
                peak[0] = max(peak[0], busy[0])
            time.sleep(0.02)
            with lock:
                busy[0] -= 1
            return super().best_score(frames)

    monkeypatch.setattr(engine, "_load_frames", slow_loader(set(), threading.Event()))
    paths = [Path(f"{i}.jpg") for i in range(12)] + [Path(f"{i}.mp4") for i in range(4)]
    assert len(list(engine.scan(Counting(), paths))) == 16
    assert peak[0] <= engine.MODEL_WORKERS


def test_scan_closed_early_releases_its_workers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "_load_frames", slow_loader(set(), threading.Event()))
    before = set(threading.enumerate())
    results = engine.scan(FakeMatcher(), [Path(f"{i}.jpg") for i in range(30)])
    next(results)
    results.close()
    deadline = time.monotonic() + 5
    while any(t.is_alive() for t in set(threading.enumerate()) - before) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not [t for t in set(threading.enumerate()) - before if t.is_alive()]


def test_a_stuck_decode_does_not_hold_up_quitting() -> None:
    code = """
import threading, time
from pathlib import Path
from vaquero import engine

class M:
    def best_score(self, frames):
        return (1.0, 0, 0)

started = threading.Event()

def stuck(path, video_samples):
    started.set()
    time.sleep(30)
    return []

engine._load_frames = stuck
list(engine.scan(M(), [Path("a.mov")], cancelled=started.is_set))
print("returned", flush=True)
"""
    start = time.monotonic()
    done = subprocess.run([sys.executable, "-c", code], check=True, timeout=20, capture_output=True, text=True)
    assert done.stdout.strip() == "returned"  # the decode was in flight when the scan was cancelled
    assert time.monotonic() - start < 10


@pytest.mark.parametrize(
    ("shape", "pinned"), [([1, 3, "?", "?"], {"?": 640}), (["n", 3, "h", "w"], {"h": 640, "w": 640}), (["?", 3, "?", "?"], {})]
)
def test_a_detector_pins_its_open_height_and_width_but_never_its_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: list[object], pinned: dict[str, int]
) -> None:
    model = touch(tmp_path / "det_10g.onnx")
    overrides: dict[str, int] = {}

    class Options:
        def add_free_dimension_override_by_name(self, name: str, size: int) -> None:
            overrides[name] = size

    class Session:
        def __init__(self, path: str, options: object = None, providers: object = None) -> None:
            pass

        def get_inputs(self) -> list[object]:
            return [type("Input", (), {"shape": shape})()]

    monkeypatch.setattr(engine.ort, "SessionOptions", Options)
    monkeypatch.setattr(engine.ort, "InferenceSession", Session)

    engine._session(model, side=640)

    assert overrides == pinned
