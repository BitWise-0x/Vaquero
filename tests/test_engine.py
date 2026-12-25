import csv
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

from vaquero import engine
from vaquero.engine import (
    Conflict,
    FaceMatcher,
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
    def load(path: Path, frame_every: float) -> Iterator[np.ndarray]:
        if path.name in failing:
            raise OSError("unreadable")
        if path.name in slow:
            release.wait(5)
        yield np.zeros((2, 2, 3), np.uint8)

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
            n = 0
            for _ in frames:
                n += 1
                with lock:
                    busy[0] += 1
                    peak[0] = max(peak[0], busy[0])
                time.sleep(0.02)
                with lock:
                    busy[0] -= 1
            return (1.0, n, 0)

    monkeypatch.setattr(engine, "_load_frames", slow_loader(set(), threading.Event()))
    paths = [Path(f"{i}.jpg") for i in range(12)] + [Path(f"{i}.mp4") for i in range(4)]
    assert len(list(engine.scan(Counting(), paths))) == 16
    assert peak[0] <= engine.MODEL_WORKERS


def test_scan_scores_a_video_frame_by_frame_and_stops_at_the_next_one_when_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decoded, scored, stop = [0], [0], threading.Event()
    done = threading.Event()

    def endless(path: Path, frame_every: float) -> Iterator[int]:
        try:
            while True:
                decoded[0] += 1
                yield decoded[0]
        finally:
            done.set()

    class Matcher:
        def best_score(self, frames) -> tuple[float, int, int]:
            for n in frames:
                assert n == decoded[0]  # nothing decoded ahead of the frame being scored
                scored[0] = n
                if n == 5:
                    stop.set()
                time.sleep(0.001)
            return (0.0, scored[0], 0)

    monkeypatch.setattr(engine, "_load_frames", endless)
    assert list(engine.scan(Matcher(), [Path("a.mov")], stop.is_set)) == []
    assert scored[0] >= 5
    assert done.wait(5)


def test_a_frame_that_fails_in_the_model_gives_its_turn_back(monkeypatch: pytest.MonkeyPatch) -> None:
    class Failing(FakeMatcher):
        def best_score(self, frames):
            next(iter(frames))
            raise RuntimeError("model failed")

    monkeypatch.setattr(engine, "_load_frames", slow_loader(set(), threading.Event()))
    paths = [Path(f"{i}.jpg") for i in range(12)]
    results: list[object] = []
    t = threading.Thread(target=lambda: results.append(list(engine.scan(Failing(), paths))), daemon=True)
    t.start()
    t.join(5)
    assert results == [[]]


@pytest.mark.parametrize(
    ("frames", "fps", "every", "count"),
    [(24 * 7200, 24.0, 30, 240), (30 * 12, 30.0, 30, 10), (30 * 301, 30.0, 30, 11), (30, 1 / 60, 30, 30), (900, 0.0, 30, 10), (900, float("nan"), 30, 10)],
)
def test_a_video_is_sampled_by_time_with_a_minimum(frames: int, fps: float, every: float, count: int) -> None:
    assert engine._sample_count(frames, fps, every) == count


def fake_video(monkeypatch: pytest.MonkeyPatch, samples: int, readable: Callable[[int], bool]) -> list[int]:
    """Every video is samples * 30 s long at 30 fps, readable at the 30 s samples picked; returns the samples read."""
    reads: list[int] = []

    class Capture:
        def __init__(self, path: str, *_: object) -> None:
            self.at = 0

        def isOpened(self) -> bool:
            return True

        def get(self, prop: int) -> float:
            return 30.0 if prop == engine.cv2.CAP_PROP_FPS else 900.0 * samples

        def set(self, prop: int, value: float) -> None:
            self.at = int(value) // 900

        def read(self) -> tuple[bool, int]:
            reads.append(self.at)
            return readable(self.at), self.at

        def release(self) -> None:
            pass

    monkeypatch.setattr(engine.cv2, "VideoCapture", Capture)
    return reads


def test_video_frames_soon_gives_up_on_a_header_claiming_hours_the_file_lacks(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = fake_video(monkeypatch, 36_000, lambda n: n < 3)
    assert list(engine.video_frames(Path("a.mov"), 30)) == [0, 1, 2]
    assert len(reads) <= 3 + 2 * engine.MIN_VIDEO_FRAMES


def test_video_frames_reads_on_past_a_damaged_part(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_video(monkeypatch, 60, lambda n: not 18 <= n < 36)
    got = list(engine.video_frames(Path("a.mov"), 30))
    assert got == [*range(18), *range(36, 60)]


def test_video_frames_keeps_a_short_readable_part_it_found_amid_damage(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_video(monkeypatch, 240, lambda n: 57 <= n < 63)
    assert list(engine.video_frames(Path("a.mov"), 30)) == list(range(57, 63))


def test_video_frames_skips_scattered_unreadable_frames_only(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_video(monkeypatch, 60, lambda n: n % 2 == 0)
    assert list(engine.video_frames(Path("a.mov"), 30)) == list(range(0, 60, 2))


def test_video_frames_says_when_nothing_could_be_read(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    fake_video(monkeypatch, 10, lambda n: False)
    assert list(engine.video_frames(Path("a.mov"), 30)) == []
    assert "no frame of a.mov could be read" in caplog.text


def test_a_video_decodes_one_frame_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = fake_video(monkeypatch, 60, lambda n: True)
    frames = engine._load_frames(Path("a.mov"), 30)
    assert [next(frames), next(frames)] == [0, 1]
    assert reads == [0, 1]


def test_a_video_decodes_while_the_model_is_busy(monkeypatch: pytest.MonkeyPatch) -> None:
    full, decoded = threading.Barrier(engine.MODEL_WORKERS + 1), threading.Event()

    def load(path: Path, frame_every: float) -> Iterator[str]:
        if path.suffix == ".mov":
            full.wait(5)  # the photos hold every turn in the model
            decoded.set()
        yield path.suffix

    class Busy:
        def best_score(self, frames) -> tuple[float, int, int]:
            for kind in frames:
                if kind == ".jpg":
                    full.wait(5)
                    assert decoded.wait(5)
            return (1.0, 1, 0)

    monkeypatch.setattr(engine, "_load_frames", load)
    paths = [Path(f"{i}.jpg") for i in range(engine.MODEL_WORKERS)] + [Path("a.mov")]
    assert len(list(engine.scan(Busy(), paths))) == len(paths)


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
        return (1.0, len(list(frames)), 0)

started = threading.Event()

def stuck(path, frame_every):
    started.set()
    time.sleep(30)
    yield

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


class FakeCoreML:
    """onnxruntime with Core ML: a session given a cache folder compiles its model there unless it finds it."""

    COMPILED = Path("123/0_dynamic_nn/model")

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.builds = 0
        self.opened: list[dict[str, str]] = []  # each session's Core ML options
        self.fail = False  # a session given a cache folder fails to load
        self.keep = True  # Core ML writes the compiled model into the cache folder
        self.block_manifest = False  # a build leaves a folder where the manifest goes
        fake = self

        class Session:
            def __init__(self, path: str, options: object = None, providers: list[object] | None = None) -> None:
                coreml = next((p[1] for p in providers or [] if isinstance(p, tuple)), {})
                fake.opened.append(dict(coreml))
                folder = coreml.get("ModelCacheDirectory")
                if folder is None:
                    return
                if fake.fail:
                    raise engine.Fail("Failed to create MLModel")
                if not (Path(folder) / fake.COMPILED).exists():
                    fake.builds += 1
                    if fake.keep:
                        touch(Path(folder) / fake.COMPILED, b"compiled")
                    if fake.block_manifest:
                        (Path(folder) / engine.COREML_MANIFEST).mkdir()

            def get_inputs(self) -> list[object]:
                return [type("Input", (), {"name": "input.1", "shape": [1, 3, 112, 112]})()]

        monkeypatch.setattr(engine.ort, "InferenceSession", Session)
        monkeypatch.setattr(engine.ort, "get_available_providers", lambda: ["CoreMLExecutionProvider", "CPUExecutionProvider"])


@pytest.fixture
def coreml(monkeypatch: pytest.MonkeyPatch) -> FakeCoreML:
    return FakeCoreML(monkeypatch)


def test_a_cached_model_is_compiled_once_then_loaded(tmp_path: Path, coreml: FakeCoreML) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "coreml"

    engine._session(model, cache=cache)
    engine._session(model, cache=cache)

    (entry,) = cache.iterdir()
    assert coreml.builds == 1
    assert [o.get("ModelCacheDirectory") for o in coreml.opened] == [str(entry), str(entry)]
    compiled = (entry / FakeCoreML.COMPILED).stat()
    assert json.loads((entry / engine.COREML_MANIFEST).read_text()) == {
        str(FakeCoreML.COMPILED): [compiled.st_size, compiled.st_mtime_ns]
    }


@pytest.mark.parametrize(
    "change",
    ["new model", "same size, newer", "resized, same time", "copied over", "moved", "input pinned", "onnxruntime", "macos"],
)
def test_a_changed_model_onnx_runtime_or_macos_compiles_an_entry_in_place_of_the_old(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, coreml: FakeCoreML, change: str
) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "coreml"
    engine._session(model, cache=cache)
    (old,) = cache.iterdir()

    side, mtime = 0, model.stat().st_mtime_ns
    if change == "new model":
        model.unlink()
        touch(model, b"another model")
    elif change == "same size, newer":
        touch(model, b"y")
        os.utime(model, ns=(mtime + 1_000_000_000, mtime + 1_000_000_000))
    elif change == "resized, same time":
        touch(model, b"xy")
        os.utime(model, ns=(mtime, mtime))
    elif change == "copied over":
        shutil.copy2(model, tmp_path / "copy")
        os.replace(tmp_path / "copy", model)
    elif change == "moved":
        (tmp_path / "pack").mkdir()
        model = model.rename(tmp_path / "pack" / model.name)
    elif change == "input pinned":
        side = 640
    elif change == "onnxruntime":
        monkeypatch.setattr(engine.ort, "__version__", "99.0.0")
    else:
        monkeypatch.setattr(engine.platform, "mac_ver", lambda: ("99.0", ("", "", ""), "arm64"))
    engine._session(model, side=side, cache=cache)

    (new,) = cache.iterdir()
    assert new != old
    assert coreml.builds == 2


@pytest.mark.parametrize(
    "damage", ["file cut short", "file rewritten, same size", "file gone", "file added", "manifest cut short", "no manifest"]
)
def test_an_entry_not_as_it_was_built_is_compiled_again(tmp_path: Path, coreml: FakeCoreML, damage: str) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "coreml"
    engine._session(model, cache=cache)
    (entry,) = cache.iterdir()
    manifest = entry / engine.COREML_MANIFEST
    built = manifest.read_text()

    if damage == "file cut short":
        (entry / FakeCoreML.COMPILED).write_bytes(b"com")
    elif damage == "file rewritten, same size":
        compiled = entry / FakeCoreML.COMPILED
        mtime = compiled.stat().st_mtime_ns
        compiled.write_bytes(b"COMPILED")
        os.utime(compiled, ns=(mtime + 1_000_000_000, mtime + 1_000_000_000))
    elif damage == "file gone":
        (entry / FakeCoreML.COMPILED).unlink()
    elif damage == "file added":
        touch(entry / "123" / engine.COREML_MANIFEST)
    elif damage == "manifest cut short":
        manifest.write_text(built[:5])
    else:
        manifest.unlink()
    engine._session(model, cache=cache)

    assert coreml.builds == 2
    assert [p.name for p in cache.iterdir()] == [entry.name]
    assert json.loads(manifest.read_text()).keys() == json.loads(built).keys()


@pytest.mark.parametrize(("failure", "says"), [("load", "Failed to create MLModel"), ("manifest", "Is a directory")])
def test_a_cache_that_fails_gives_a_session_without_it_and_is_removed(
    tmp_path: Path, coreml: FakeCoreML, caplog: pytest.LogCaptureFixture, failure: str, says: str
) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "coreml"
    if failure == "load":
        engine._session(model, cache=cache)
        coreml.fail = True
    else:
        coreml.block_manifest = True

    with caplog.at_level("WARNING", logger="vaquero"):
        engine._session(model, cache=cache)

    assert "ModelCacheDirectory" not in coreml.opened[-1]
    assert list(cache.iterdir()) == []
    assert f"Core ML cache for w600k_r50.onnx not used: {says}" in caplog.text.replace("[Errno 21] ", "")


def test_only_the_models_own_entries_are_ever_removed(tmp_path: Path, coreml: FakeCoreML) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "home"
    kept = [touch(cache / "Documents" / "notes.txt"), touch(cache / "w600k_r50-notes")]
    kept.append(touch(cache / "glintr100-0123456789abcdef"))  # another model's entry
    engine._session(model, cache=cache)
    model.write_bytes(b"another model")
    engine._session(model, cache=cache)
    coreml.fail = True
    engine._session(model, cache=cache)

    assert sorted(cache.rglob("*")) == sorted({*kept, cache / "Documents"})


def test_an_entry_that_cannot_be_cleared_is_never_compiled_over(tmp_path: Path, coreml: FakeCoreML) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "coreml"
    engine._session(model, cache=cache)
    (entry,) = cache.iterdir()
    (entry / FakeCoreML.COMPILED).write_bytes(b"com")
    locked = entry / FakeCoreML.COMPILED.parent
    locked.chmod(0o500)
    try:
        engine._session(model, cache=cache)
    finally:
        locked.chmod(0o700)

    assert "ModelCacheDirectory" not in coreml.opened[-1]
    assert coreml.builds == 1


def test_an_entry_core_ml_left_empty_is_never_marked_complete(
    tmp_path: Path, coreml: FakeCoreML, caplog: pytest.LogCaptureFixture
) -> None:
    model, cache = touch(tmp_path / "w600k_r50.onnx"), tmp_path / "coreml"
    coreml.keep = False

    with caplog.at_level("WARNING", logger="vaquero"):
        engine._session(model, cache=cache)
        engine._session(model, cache=cache)

    assert coreml.builds == 2  # tried again, not trusted
    assert [o.get("ModelCacheDirectory") is not None for o in coreml.opened] == [True, True]
    assert not list(cache.rglob(engine.COREML_MANIFEST))
    assert "not used" not in caplog.text


@pytest.mark.parametrize("cached", [True, False])
def test_only_the_recognizer_is_given_the_cache(tmp_path: Path, coreml: FakeCoreML, cached: bool) -> None:
    pack = tmp_path / "buffalo_l"
    touch(pack / "det_10g.onnx")
    touch(pack / "w600k_r50.onnx")
    cache = tmp_path / "coreml"

    FaceMatcher(pack, cache if cached else None)

    given = [o for o in coreml.opened if "ModelCacheDirectory" in o]
    assert given == ([{"ModelCacheDirectory": str(next(cache.iterdir()))}] if cached else [])
    assert {"ModelFormat": "MLProgram"} in coreml.opened  # the detector, as before
