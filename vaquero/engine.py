"""Face detection (SCRFD) and recognition (ArcFace) on insightface model packs (buffalo_l, antelopev2, ...)."""

from __future__ import annotations

import csv
import errno
import fcntl
import filecmp
import hashlib
import json
import logging
import math
import os
import platform
import queue
import re
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, Future, wait
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np
import onnxruntime as ort
import pi_heif
from onnxruntime.capi.onnxruntime_pybind11_state import Fail

from vaquero import macos
from vaquero.logs import duration, missing_volume, rate
from vaquero.video import Stills

log = logging.getLogger("vaquero")
# CoreML partition warnings on every session are noise for users
ort.set_default_logger_severity(3)

HEIF_EXTS = {".heic", ".heif"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"} | HEIF_EXTS
VIDEO_EXTS = {".mov", ".mp4", ".m4v", ".avi", ".mkv"}
DET_PREFIXES = ("det_", "scrfd")
REC_PREFIXES = ("w600k", "glintr")
DEFAULT_FRAME_EVERY = 30  # seconds between the frames checked in a video
MIN_VIDEO_FRAMES = 10  # checked in a video too short for that many at the interval
COREML_MANIFEST = "manifest.json"
DECODE_WORKERS = 4
# large videos on a network share: more parallel streams than this thrash the disks behind it
VIDEO_WORKERS = 2
VIDEO_THREADS = 4  # FFmpeg keeps buffers for each: one per core takes twice the memory for a 4K video, no faster
# two model runs in flight keep Core ML busy while the other thread aligns and scores
MODEL_WORKERS = 2
POLL_SECONDS = 0.25  # how often a scan waiting on slow files checks for cancel
# a reference photo whose chosen face sits this far from the average of the other references is someone else
REF_OUTLIER_SIM = 0.25
# kept below this, but reported: a poor likeness pulls the reference face away from the person
REF_WEAK_SIM = 0.35
# two people this close in how often they appear across the references leave the choice in doubt
REF_AMBIGUOUS = 0.9
# a face "agrees" with a single reference photo at this similarity; lookalikes match the centroid but few photos
AGREE_SIM = 0.35
# border added on each side, as a fraction of the longer edge, when the first detection pass finds nothing
PAD_RETRY = 0.25

# ArcFace canonical 5-point landmark positions in a 112x112 crop
ARCFACE_DST = np.array(
    [[38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366], [41.5493, 92.3655], [70.7299, 92.2041]],
    dtype=np.float32,
)


@dataclass(frozen=True)
class Face:
    bbox: np.ndarray  # x1, y1, x2, y2
    kps: np.ndarray  # 5x2 landmarks
    score: float

    @property
    def area(self) -> float:
        return float((self.bbox[2] - self.bbox[0]) * (self.bbox[3] - self.bbox[1]))


@dataclass(frozen=True)
class ScanResult:
    path: Path
    kind: str  # "image" | "video"
    score: float  # best face similarity to the reference centroid, 0 when no face
    faces: int
    agree: int = 0  # reference photos the best face agrees with (similarity >= AGREE_SIM)


def _session(path: Path, side: int = 0, cache: Path | None = None, program: bool = False) -> ort.InferenceSession:
    """side pins the input's open height and width and builds a Core ML program: a detector left with open
    dimensions runs its upsampling on the CPU, between Core ML partitions, at about a quarter of the speed.
    cache, a folder of its own, keeps the model compiled for Core ML for the next session. program builds a Core ML
    program without side."""
    if not path.is_file():
        raise FileNotFoundError(f"model not found: {path}")
    options = ort.SessionOptions()
    coreml: dict[str, str] = {}
    if side:
        shape = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"]).get_inputs()[0].shape
        for dim in shape[2:]:
            # an override applies to every dimension of that name: one the batch shares stays open
            if isinstance(dim, str) and dim not in shape[:2]:
                options.add_free_dimension_override_by_name(dim, side)
    if side or program:
        coreml["ModelFormat"] = "MLProgram"
    available = ort.get_available_providers()

    def open_session(compiled: Path | None = None) -> ort.InferenceSession:
        providers: list[str | tuple[str, dict[str, str]]] = []
        if "CoreMLExecutionProvider" in available:
            cached = {"ModelCacheDirectory": str(compiled)} if compiled else {}
            providers.append(("CoreMLExecutionProvider", coreml | cached))
        if "CPUExecutionProvider" in available:
            providers.append("CPUExecutionProvider")
        return ort.InferenceSession(str(path), options, providers=providers)

    if cache is None or "CoreMLExecutionProvider" not in available:
        return open_session()
    st = path.stat()
    # ORT keys its cache by the model's path alone and never drops an entry
    key = (ort.__version__, platform.mac_ver()[0], str(path), st.st_ino, st.st_size, st.st_mtime_ns, side, coreml)
    entry = cache / f"{path.stem}-{hashlib.sha256(repr(key).encode()).hexdigest()[:16]}"
    try:
        return _cached_session(entry, open_session)
    except (OSError, Fail) as e:
        # the cache only saves time: this session goes without it, the next builds it again
        log.warning("Core ML cache for %s not used: %s", path.name, e)
        _discard_entries(entry)
        return open_session()


def _cached_session(entry: Path, open_session: Callable[[Path], ort.InferenceSession]) -> ort.InferenceSession:
    """A session on the model compiled in entry, compiled there first unless every file is as it was built. ORT
    trusts any entry it finds, and a damaged one fails or crashes the process: the manifest, written once a session
    has loaded the entry, marks it complete."""
    manifest = entry / COREML_MANIFEST
    try:
        intact = json.loads(manifest.read_text()) == _cache_files(entry)
    except (OSError, ValueError):
        intact = False  # not built yet, or the manifest is cut short
    if intact:
        return open_session(entry)
    _discard_entries(entry)  # an older model's entry, or one left half built
    if entry.exists():
        raise OSError(errno.EEXIST, "could not clear the Core ML cache entry", str(entry))
    start = time.monotonic()
    session = open_session(entry)
    files = _cache_files(entry)
    if not files:
        log.warning("Core ML kept no compiled model in %s", entry)
        return session
    manifest.write_text(json.dumps(files))
    log.info("compiled %s for Core ML in %s", entry.name, duration(time.monotonic() - start))
    return session


def _cache_files(entry: Path) -> dict[str, list[int]]:
    manifest = entry / COREML_MANIFEST
    stats = {f: f.stat() for f in entry.rglob("*") if f.is_file() and f != manifest}
    return {str(f.relative_to(entry)): [st.st_size, st.st_mtime_ns] for f, st in stats.items()}


def _discard_entries(entry: Path) -> None:
    """Remove entry and its model's other entries beside it, and nothing else in that folder."""
    stem = entry.name.rpartition("-")[0]
    try:
        beside = list(entry.parent.iterdir())
    except OSError as e:
        if not isinstance(e, FileNotFoundError):
            log.warning("could not list %s: %s", entry.parent, e)
        return
    for old in beside:
        if re.fullmatch(rf"{re.escape(stem)}-[0-9a-f]{{16}}", old.name):
            _discard(old)


def _discard(folder: Path) -> None:
    def failed(_fn: object, path: str, e: BaseException) -> None:
        if not isinstance(e, FileNotFoundError):
            log.warning("could not remove %s: %s", path, e)

    shutil.rmtree(folder, onexc=failed)


def _nms(dets: np.ndarray, thresh: float) -> list[int]:
    x1, y1, x2, y2, scores = dets.T
    areas = (x2 - x1 + 1) * (y2 - y1 + 1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size:
        i = int(order[0])
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0.0, xx2 - xx1 + 1) * np.maximum(0.0, yy2 - yy1 + 1)
        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        order = order[np.where(ovr <= thresh)[0] + 1]
    return keep


class Detector:
    """SCRFD 10G: 3 strides, 2 anchors per cell, outputs ordered scores/bbox/kps."""

    STRIDES = (8, 16, 32)
    INPUT = 640

    def __init__(self, model: Path, score_thresh: float = 0.5, nms_thresh: float = 0.4) -> None:
        self.session = _session(model, side=self.INPUT)
        self.input_name = self.session.get_inputs()[0].name
        self.score_thresh = score_thresh
        self.nms_thresh = nms_thresh
        self._centers: dict[int, np.ndarray] = {}

    def _anchor_centers(self, stride: int) -> np.ndarray:
        if stride not in self._centers:
            n = self.INPUT // stride
            grid = np.stack(np.mgrid[:n, :n][::-1], axis=-1).astype(np.float32) * stride
            self._centers[stride] = np.repeat(grid.reshape(-1, 2), 2, axis=0)
        return self._centers[stride]

    def detect(self, img: np.ndarray) -> list[Face]:
        h, w = img.shape[:2]
        scale = self.INPUT / max(h, w)
        resized = cv2.resize(img, (max(1, int(w * scale)), max(1, int(h * scale))))
        canvas = np.zeros((self.INPUT, self.INPUT, 3), dtype=np.uint8)
        canvas[: resized.shape[0], : resized.shape[1]] = resized
        blob = cv2.dnn.blobFromImage(canvas, 1.0 / 128, (self.INPUT, self.INPUT), (127.5, 127.5, 127.5), swapRB=True)
        outs = [o[0] if o.ndim == 3 else o for o in self.session.run(None, {self.input_name: blob})]

        boxes, kpss, scores = [], [], []
        n = len(self.STRIDES)
        for i, stride in enumerate(self.STRIDES):
            s = outs[i].reshape(-1)
            keep = np.where(s >= self.score_thresh)[0]
            if not keep.size:
                continue
            c = self._anchor_centers(stride)[keep]
            d = outs[i + n][keep] * stride
            k = outs[i + 2 * n][keep].reshape(-1, 5, 2) * stride
            boxes.append(np.hstack([c - d[:, :2], c + d[:, 2:]]))
            kpss.append(k + c[:, None, :])
            scores.append(s[keep])
        if not boxes:
            return []
        b = np.vstack(boxes) / scale
        k = np.vstack(kpss) / scale
        sc = np.concatenate(scores)
        keep = _nms(np.hstack([b, sc[:, None]]), self.nms_thresh)
        return [Face(bbox=b[i], kps=k[i], score=float(sc[i])) for i in keep]


def similarity_transform(src: np.ndarray, dst: np.ndarray) -> np.ndarray:
    """Least-squares similarity (Umeyama) mapping src points onto dst, as a 2x3 matrix: InsightFace's alignment."""
    mu_s, mu_d = src.mean(0), dst.mean(0)
    s, d = src - mu_s, dst - mu_d
    u, sigma, vt = np.linalg.svd(d.T @ s / len(src))
    flip = np.eye(2)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        flip[1, 1] = -1
    rot = u @ flip @ vt
    scale = np.trace(np.diag(sigma) @ flip) / s.var(0).sum()
    return np.hstack([scale * rot, (mu_d - scale * rot @ mu_s)[:, None]]).astype(np.float32)


class Recognizer:
    SIZE = 112

    def __init__(self, model: Path, cache: Path | None = None) -> None:
        self.session = _session(model, cache=cache)
        self.input_name = self.session.get_inputs()[0].name

    def embed_many(self, img: np.ndarray, faces: list[Face]) -> np.ndarray:
        """Unit embeddings of faces in img, one row per face.

        One face per run: Core ML recompiles the model whenever the batch size changes, which costs far more
        than the runs it would save."""
        rows = []
        for f in faces:
            m = similarity_transform(f.kps.astype(np.float64), ARCFACE_DST)
            crop = cv2.warpAffine(img, m, (self.SIZE, self.SIZE))
            blob = cv2.dnn.blobFromImage(crop, 1.0 / 127.5, (self.SIZE, self.SIZE), (127.5, 127.5, 127.5), swapRB=True)
            rows.append(self.session.run(None, {self.input_name: blob})[0][0])
        v = np.stack(rows)
        return v / np.linalg.norm(v, axis=1, keepdims=True)


def pack_models(pack: Path) -> tuple[Path, Path] | None:
    """Detector and recognizer ONNX files in an insightface model pack folder, None if either is missing."""
    files = sorted(pack.glob("*.onnx"))
    det = next((f for f in files if f.name.startswith(DET_PREFIXES)), None)
    rec = next((f for f in files if f.name.startswith(REC_PREFIXES)), None)
    return (det, rec) if det and rec else None


class FaceMatcher:
    def __init__(self, model_dir: Path, cache: Path | None = None) -> None:
        """cache keeps the recognizer compiled for Core ML, about 2 s a matcher. The detector would save a tenth of
        that, and a damaged Core ML program can crash the process."""
        models = pack_models(model_dir)
        if models is None:
            raise FileNotFoundError(f"no detector + recognizer pair in {model_dir}")
        self.detector = Detector(models[0])
        self.recognizer = Recognizer(models[1], cache)
        self.centroid: np.ndarray | None = None
        self.refs: np.ndarray | None = None  # kept reference embeddings, one row per photo

    def embeddings(self, img: np.ndarray) -> list[tuple[Face, np.ndarray]]:
        faces = self.detector.detect(img)
        b = 0
        if not faces:
            # SCRFD misses a face that fills the frame (tight crops); a border shrinks it into range
            b = int(max(img.shape[:2]) * PAD_RETRY)
            img = cv2.copyMakeBorder(img, b, b, b, b, cv2.BORDER_CONSTANT, value=(0, 0, 0))
            faces = self.detector.detect(img)
        if not faces:
            return []
        found = self.recognizer.embed_many(img, faces)
        placed = [replace(f, bbox=f.bbox - b, kps=f.kps - b) for f in faces]  # where they are without the border
        return list(zip(placed, found, strict=True))

    def load_references(self, ref_dir: Path) -> int:
        """Build the reference centroid from the person common to the reference photos; returns photos kept.

        A photo may show other people too: in each, the face of the person who appears across the photos is used.
        A photo whose face differs from the average of the other photos is someone else and is dropped."""
        photos: list[tuple[str, np.ndarray]] = []  # name, that photo's embeddings with the largest face first
        ref_paths: dict[str, Path] = {}  # name to file, so the log can link each photo it mentions
        listed = [p for p in sorted(ref_dir.iterdir()) if p.suffix.lower() in IMAGE_EXTS]
        log.info("%d photos in %s", len(listed), ref_dir, extra={"link": ref_dir, "link_text": str(ref_dir)})
        for p in listed:
            try:
                img = read_image(p)
                found = sorted(self.embeddings(img), key=lambda fe: -fe[0].area) if img is not None else None
            except Exception as e:  # an unreadable reference photo is skipped like one with no face
                log.warning("reference photo could not be read: %s: %s", p.name, e, extra={"link": p, "link_text": p.name})
                continue
            if found is None:
                continue
            if not found:
                log.warning("reference has no face: %s", p.name, extra={"link": p, "link_text": p.name})
                continue
            photos.append((p.name, np.stack([e for _, e in found])))
            ref_paths[p.name] = p
        if not photos:
            raise ValueError(f"no faces found in reference folder {ref_dir}")

        person = _common_person(photos)
        chosen = []
        for name, faces in photos:
            i = int(np.argmax(faces @ person))
            if i:
                log.info(
                    "reference %s: %d faces, using the one that matches the other photos", name, len(faces),
                    extra={"link": ref_paths[name], "link_text": name},
                )
            chosen.append((name, faces[i]))
        kept = []
        for i, (name, e) in enumerate(chosen):
            others = [o for j, (_, o) in enumerate(chosen) if j != i]
            sim = float(e @ _unit(np.mean(others, 0))) if others else 1.0
            if sim < REF_OUTLIER_SIM:
                log.warning(
                    "reference dropped, its face is a different person from the others (sim %.3f): %s", sim, name,
                    extra={"link": ref_paths[name], "link_text": name},
                )
                continue
            if sim < REF_WEAK_SIM:
                log.warning(
                    "reference kept, but its face is a poor match for the others (sim %.3f): %s", sim, name,
                    extra={"link": ref_paths[name], "link_text": name},
                )
            else:
                log.info("kept %.3f · %s", sim, name, extra={"link": ref_paths[name], "link_text": name})
            kept.append(e)
        if not kept:
            raise ValueError("references disagree with each other, no consistent face")
        self.refs = np.stack(kept)
        self.centroid = _unit(self.refs.mean(0))
        log.info("reference face: %d kept of %d photos", len(kept), len(listed))
        return len(kept)

    @property
    def ref_count(self) -> int:
        return 0 if self.refs is None else len(self.refs)

    def best_score(self, frames: Iterator[np.ndarray]) -> tuple[float, int, int]:
        """(best centroid similarity, faces seen, reference photos the best face agrees with)."""
        if self.centroid is None or self.refs is None:
            raise RuntimeError("load_references must run before scoring")
        best, count, agree = 0.0, 0, 0
        for img in frames:
            for _, e in self.embeddings(img):
                count += 1
                score = float(e @ self.centroid)
                if score > best:
                    best, agree = score, int((self.refs @ e >= AGREE_SIM).sum())
        return best, count, agree


def _unit(v: np.ndarray) -> np.ndarray:
    return v / np.linalg.norm(v)


def _common_person(photos: list[tuple[str, np.ndarray]]) -> np.ndarray:
    """The embedding of the face whose best matches in the other photos are strongest: the person they share.

    Ties, as with a single photo, go to the larger face. Logs a warning when a second person is about as common."""
    support: list[tuple[float, np.ndarray]] = []
    for i, (_, faces) in enumerate(photos):
        for e in faces:
            s = sum(float((other @ e).max()) for j, (_, other) in enumerate(photos) if j != i)
            support.append((s, e))
    order = sorted(range(len(support)), key=lambda k: -support[k][0])  # stable: larger faces first on ties
    best, e = support[order[0]]
    rival = next((support[k] for k in order[1:] if float(support[k][1] @ e) < AGREE_SIM), None)
    if rival and best > 0 and rival[0] >= REF_AMBIGUOUS * best and rival[0] / max(len(photos) - 1, 1) >= AGREE_SIM:
        log.warning("the reference photos show two people about equally often; add a photo of the person alone")
    return e


def read_image(path: Path) -> np.ndarray | None:
    """The image as BGR pixels, upright per its orientation, or None when it cannot be decoded."""
    if path.suffix.lower() in HEIF_EXTS:
        img = _read_heif(path)
    else:
        # imdecode handles non-ASCII paths that imread can trip on
        data = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if img is None:
        log.warning("unreadable image: %s", path, extra={"link": path, "link_text": str(path)})
    return img


def _read_heif(path: Path) -> np.ndarray | None:
    try:
        # pixels decode on first access, so a damaged file can fail at asarray as well as at open
        px = np.asarray(pi_heif.open_heif(str(path), convert_hdr_to_8bit=True))
    except (ValueError, RuntimeError) as e:  # pi-heif raises these for corrupt or unsupported files
        log.debug("HEIF decode failed for %s: %s", path, e)
        return None
    if px.ndim == 2:
        return cv2.cvtColor(px, cv2.COLOR_GRAY2BGR)
    return cv2.cvtColor(px, cv2.COLOR_RGBA2BGR if px.shape[2] == 4 else cv2.COLOR_RGB2BGR)


def _sample_count(frames: int, fps: float, every: float) -> int:
    """How many frames to check in a video: one per every seconds, no fewer than MIN_VIDEO_FRAMES
    and otherwise no more than it has."""
    if not (math.isfinite(fps) and fps > 0):
        return MIN_VIDEO_FRAMES
    return max(MIN_VIDEO_FRAMES, min(frames, math.ceil(frames / fps / every)))


def video_frames(path: Path, every: float = DEFAULT_FRAME_EVERY) -> Iterator[np.ndarray]:
    """Frames spread evenly through the video, decoded one at a time as they are asked for."""
    threads = [cv2.CAP_PROP_N_THREADS, VIDEO_THREADS]
    cap, stills = cv2.VideoCapture(str(path), cv2.CAP_ANY, threads), None
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not cap.isOpened() or total <= 0:
            log.warning("unreadable video: %s", path, extra={"link": path, "link_text": str(path)})
            return
        fps = cap.get(cv2.CAP_PROP_FPS)
        samples, stills = _sample_count(total, fps, every), Stills(path, cap, fps)
        i, step, ahead, read, missed, skipped = 0, 1, 0, 0, 0, False
        while i < samples:
            frame = stills.read(int(total * (i + 0.5) / samples))
            ok = frame is not None
            if ok and step > 1:  # readable again: back to just after the last unreadable frame
                i, step, ahead, missed = i - step + 1, 1, i, 0
                continue
            if ok:
                missed, read = 0, read + 1
                yield frame
            else:
                missed += 1
                # a damaged part, or a header claiming hours the file lacks: look for more in a few places further on
                if step == 1 and missed >= MIN_VIDEO_FRAMES and i >= ahead:
                    step, skipped = max(1, math.ceil((samples - i) / MIN_VIDEO_FRAMES)), True
            i += step
        link = {"link": path, "link_text": path.name}
        if not read:
            log.warning("no frame of %s could be read", path.name, extra=link)
        elif skipped:
            log.warning("%s could be read only in part; the unreadable parts were not checked", path.name, extra=link)
    finally:
        if stills is not None:
            stills.close()
        cap.release()


def list_media(
    folder: Path,
    include_videos: bool,
    recursive: bool = False,
    exclude: Path | None = None,
    cancelled: Callable[[], bool] = lambda: False,
    found_so_far: Callable[[int], None] = lambda n: None,
) -> list[Path]:
    """Media files in folder, sorted; recursive skips hidden folders and exclude (the move destination).

    One directory read per folder, with no per-file lookups, keeps network shares fast. An unreadable subfolder is
    logged and skipped; an unreadable folder itself raises. Cancelling returns what was found so far; found_so_far
    hears the running count after each folder, as a large share can take a while to list."""
    exts = IMAGE_EXTS | VIDEO_EXTS if include_videos else IMAGE_EXTS
    skip = os.path.realpath(exclude) if exclude else None
    found: list[Path] = []
    stack = [os.fspath(folder)]
    while stack:
        if cancelled():
            break
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as e:
            if current == os.fspath(folder):
                raise
            log.warning(
                "skipped unreadable folder %s: %s", current, e.strerror or e, extra={"link": Path(current), "link_text": current}
            )
            continue
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir(follow_symlinks=False):
                if recursive and os.path.realpath(entry.path) != skip:
                    stack.append(entry.path)
            elif os.path.splitext(entry.name)[1].lower() in exts and entry.is_file():
                found.append(Path(entry.path))
        found_so_far(len(found))
    return sorted(found)


class _DaemonPool:
    """A thread pool whose workers do not hold up quitting: a decode stuck on a share that stopped answering is
    abandoned with the process, where ThreadPoolExecutor's workers are joined at exit."""

    def __init__(self, workers: int) -> None:
        self._work: queue.SimpleQueue[tuple[Future, Callable[[], object]] | None] = queue.SimpleQueue()
        self._workers = workers
        for _ in range(workers):
            threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while (item := self._work.get()) is not None:
            fut, fn = item
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(fn())
            except BaseException as e:  # handed to the waiting scan, which logs it
                fut.set_exception(e)

    def submit(self, fn: Callable[..., object], *args: object) -> Future:
        fut: Future = Future()
        self._work.put((fut, lambda: fn(*args)))
        return fut

    def shutdown(self) -> None:
        """Cancel queued work and let the workers end once their current call returns."""
        drained: list[tuple[Future, Callable[[], object]]] = []
        while True:
            try:
                item = self._work.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                drained.append(item)
        for fut, _ in drained:
            fut.cancel()
        for _ in range(self._workers):
            self._work.put(None)


class SourceGone(RuntimeError):
    """The folder being scanned disappeared mid-scan; the results so far stand."""


def scan(
    matcher: FaceMatcher,
    paths: list[Path],
    cancelled: Callable[[], bool] = lambda: False,
    frame_every: float = DEFAULT_FRAME_EVERY,
    gone: Callable[[], bool] = lambda: False,
) -> Iterator[ScanResult]:
    """Score each file, in the order files finish: a long video does not hold back the files behind it. Images and
    videos each have a pool of their own that reads, decodes and scores ahead of the results, with at most
    MODEL_WORKERS frames in the model at once, so reading, decoding and the model overlap. A video is scored frame
    by frame as it decodes, never held whole.

    A file that fails is logged and skipped. When one fails and gone() says the folder itself has disappeared (a
    drive or share disconnected), raises SourceGone instead of failing every remaining file."""
    model = threading.Semaphore(MODEL_WORKERS)
    ended = threading.Event()

    def in_turn(frames: Iterator[np.ndarray]) -> Iterator[np.ndarray]:
        # decodes outside the semaphore, and holds it while the matcher works on the frame it was handed
        for frame in frames:
            with model:
                if ended.is_set():
                    return
                yield frame

    def score(path: Path) -> tuple[float, int, int]:
        # closed here, so a frame that fails in the matcher gives its turn back at once
        with closing(_load_frames(path, frame_every)) as frames, closing(in_turn(frames)) as turns:
            return matcher.best_score(turns)

    images, videos = _DaemonPool(DECODE_WORKERS), _DaemonPool(VIDEO_WORKERS)
    # (pool, files left, how many ahead): a lane runs one file past its workers so none waits for the next
    lanes = [
        (images, iter([p for p in paths if p.suffix.lower() not in VIDEO_EXTS]), DECODE_WORKERS + 1),
        (videos, iter([p for p in paths if p.suffix.lower() in VIDEO_EXTS]), VIDEO_WORKERS + 1),
    ]
    pending: dict[Future[tuple[float, int, int]], tuple[Path, int]] = {}

    def fill() -> None:
        for i, (pool, queue, depth) in enumerate(lanes):
            while sum(lane == i for _, lane in pending.values()) < depth and (path := next(queue, None)):
                pending[pool.submit(score, path)] = (path, i)

    try:
        fill()
        while pending and not cancelled():
            done, _ = wait(pending, timeout=POLL_SECONDS, return_when=FIRST_COMPLETED)
            for fut in sorted(done, key=lambda f: pending[f][0]):
                path, _ = pending.pop(fut)
                kind = "video" if path.suffix.lower() in VIDEO_EXTS else "image"
                try:
                    best, n, agree = fut.result()
                except Exception as e:  # one unreadable or undecodable file must not end the scan
                    log.error("failed on %s: %s", path.name, e, extra={"link": path, "link_text": path.name})
                    if gone():
                        raise SourceGone(f"{path.parent} is no longer available") from e
                    continue
                yield ScanResult(path=path, kind=kind, score=best, faces=n, agree=agree)
                if cancelled():
                    return
            fill()
    finally:
        # drop queued work without waiting: a video mid-decode on a slow share stops at its next frame
        ended.set()
        for pool in (images, videos):
            pool.shutdown()


def _load_frames(path: Path, frame_every: float) -> Iterator[np.ndarray]:
    if path.suffix.lower() in VIDEO_EXTS:
        yield from video_frames(path, frame_every)
    elif (img := read_image(path)) is not None:
        yield img


class Conflict(StrEnum):
    """What to do when the destination already has a file with the same name."""

    KEEP_BOTH = "keep_both"
    OVERWRITE = "overwrite"


def _free_name(dst: Path) -> Path:
    """Finder-style next free name: 'IMG_1.png' -> 'IMG_1 2.png', 'IMG_1 3.png', ..."""
    n = 2
    while (candidate := dst.with_name(f"{dst.stem} {n}{dst.suffix}")).exists():
        n += 1
    return candidate


class Transfer(StrEnum):
    MOVE = "move"
    COPY = "copy"


# errors that every later file in the batch would hit too: stop instead of failing them one by one
SPACE_RESERVE = 1_000_000_000
FATAL_ERRNOS = frozenset({errno.ENOSPC, errno.EDQUOT, errno.EROFS, errno.ENXIO, errno.ENODEV})


class TransferCounts(NamedTuple):
    done: int
    failed: int
    skipped: int = 0  # already in the destination, as from a run that stopped part way
    replaced: int = 0  # existing files an overwrite replaced, now in the Trash
    kept: int = 0  # existing files that could not go to the Trash, kept beside the new file
    already: int = 0  # moved files the destination already had byte for byte: only the original was removed


class Outcome(NamedTuple):
    """What a copy or move did with one file, as the scan report records it."""

    disposition: str  # e.g. "moved", "moved, replaced existing", "copied, kept both", "failed: ..."
    dst: str = ""  # where the file is now, "" when it was not placed
    trashed: str = ""  # where the file it replaced went in the Trash


class TransferStopped(RuntimeError):
    """The destination stopped taking files (disk full, read-only, unmounted); the batch ended early."""

    def __init__(self, reason: str, counts: TransferCounts) -> None:
        super().__init__(reason)
        self.counts = counts


# FAT and exFAT keep modification times to 2 seconds
MTIME_SLACK_S = 2


def _already_there(src: Path, dst: Path) -> bool:
    """rsync's quick check: same size and modification time. A copy keeps the original's time, so a file copied
    by an earlier run matches, and a different photo that happens to share the name does not."""
    try:
        a, b = src.stat(), dst.stat()
    except OSError:
        return False
    return a.st_size == b.st_size and abs(a.st_mtime - b.st_mtime) <= MTIME_SLACK_S


def _identical(src: Path, dst: Path) -> bool:
    """The same file, byte for byte. The quick check comes first, so only a likely copy is read in full."""
    try:
        return _already_there(src, dst) and filecmp.cmp(src, dst, shallow=False)
    except OSError:
        return False


def _sync(fh: object) -> None:
    """Flush a file to the disk itself: on macOS fsync only reaches the drive's cache, F_FULLFSYNC goes further.
    Network and some external file systems refuse F_FULLFSYNC, so fall back to fsync there."""
    fd = fh.fileno()  # type: ignore[attr-defined]
    try:
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    except (AttributeError, OSError):
        os.fsync(fd)


class Placed(NamedTuple):
    kept_source: bool  # a Move whose source could not be removed after its copy: a copy in effect
    trashed: str  # where the file it replaced went in the Trash, "" when it replaced nothing or had no Trash
    renamed: bool = False  # a Move within one volume: no bytes were copied


class CannotTrash(OSError):
    """The file an overwrite would replace could not go to the Trash; it is left as it is."""


def _make_room(dst: Path) -> str:
    """Send the file about to be replaced to the Trash, so an undo, or the user, can put it back. A file that cannot
    go there (a volume without a Trash, as some network shares are) is never replaced: CannotTrash is raised."""
    if not dst.exists():
        return ""
    if trashed := macos.trash(str(dst)):
        return trashed
    raise CannotTrash(errno.EPERM, "could not go to the Trash", str(dst))


def _place(src: Path, dst: Path, mode: Transfer) -> Placed:
    """Put src at dst, replacing what is there (that file goes to the Trash first; when it cannot, CannotTrash is
    raised and neither file is changed).

    A Move within one volume is a single atomic rename. Anything else is copied to a hidden name beside dst, flushed
    to disk and size-checked, then renamed over dst, so a failed copy never leaves a partial file under the real name
    or touches the file it would replace. A Move removes its source only after that."""
    if mode is Transfer.MOVE and src.stat().st_dev == dst.parent.stat().st_dev:
        trashed = _make_room(dst)
        os.replace(src, dst)
        return Placed(False, trashed, renamed=True)
    tmp = dst.with_name(f".{dst.name}.vaquero-part")
    try:
        shutil.copy2(src, tmp)
        with tmp.open("rb+") as fh:
            _sync(fh)
        if (got := tmp.stat().st_size) != (want := src.stat().st_size):
            raise OSError(errno.EIO, f"copy is {got} bytes, the original {want}", str(dst))
        trashed = _make_room(dst)
        os.replace(tmp, dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    if mode is Transfer.COPY:
        return Placed(False, trashed)
    try:
        src.unlink()
    except OSError as e:
        log.error("copied %s but could not remove the original: %s", src, e, extra={"link": src, "link_text": str(src)})
        return Placed(True, trashed)
    return Placed(False, trashed)


def space_reserve(folder: Path) -> int:
    """Bytes a transfer or trim leaves free on folder's disk: 1 GB, or a twentieth of a small disk."""
    return min(SPACE_RESERVE, shutil.disk_usage(folder).total // 20)


def _check_space(paths: list[Path], dest: Path, mode: Transfer) -> None:
    """Stop before the first file when the destination cannot hold the files that will be copied onto it and still
    keep space_reserve free (a move within one volume needs no space, so is never refused). Files already there
    (by the quick check: a same-size file that differs is copied anyway, uncounted) are not copied again, so they
    need none. Files that cannot be read are left for the transfer to report."""
    dest_dev = dest.stat().st_dev
    need = 0
    for src in paths:
        try:
            st = src.stat()
        except OSError:
            continue
        if (mode is Transfer.COPY or st.st_dev != dest_dev) and not _already_there(src, dest / src.name):
            need += st.st_size
    free, spare = shutil.disk_usage(dest).free, space_reserve(dest)
    if need and need + spare > free:
        reason = f"{dest} has {_size(free)} free and the files need {_size(need)}, plus {_size(spare)} to spare"
        log.error("%s not started: %s", mode.value, reason)
        raise TransferStopped(reason, TransferCounts(0, 0, 0))


def _size(n: int) -> str:
    if n >= 1e9:
        return f"{n / 1e9:.1f} GB"
    return f"{n / 1e6:.0f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"


def transfer_matches(
    paths: list[Path],
    dest: Path,
    journal: Path,
    progress: Callable[[int, int], None] = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
    conflict: Conflict = Conflict.KEEP_BOTH,
    mode: Transfer = Transfer.MOVE,
    on_moved: Callable[[Path], None] = lambda src: None,
    run: str = "",
    on_file: Callable[[Path, Outcome], None] = lambda src, outcome: None,
) -> TransferCounts:
    """Move or copy files into dest.

    The journal records src,dst,action per file for undo: action is moved or copied, plus ", renamed" when the
    name was taken and both were kept, or ", overwrote" when the existing file was replaced. Each row is on disk
    before the next file starts. Overwrite replaces only files that were there before this batch: two matches with
    the same name from different subfolders are both kept. Cancelling stops between files, so no file is ever left
    half moved or copied. on_file hears each file's Outcome, failures included. Rows carry run (a new run id when empty), so Undo can reverse one run, and where a
    replaced file went in the Trash. A file the destination already has byte for byte (see _identical) is never
    copied twice or kept twice: a Copy skips it, so running a stopped copy again does not duplicate what it did, and a
    Move only removes the original, journaled as "moved, already there". Raises TransferStopped when the destination
    stops taking files."""
    dest.mkdir(parents=True, exist_ok=True)
    _check_space(paths, dest, mode)
    for stale in dest.glob(".*.vaquero-part"):  # left by a copy the app was quit or killed in the middle of
        stale.unlink(missing_ok=True)
    verb = "moved" if mode is Transfer.MOVE else "copied"
    run = run or new_run_id()
    done = failed = skipped = replaced = kept = already = 0
    sent, started = 0, time.monotonic()  # bytes written to dest, for the summary's pace
    placed: set[str] = set()  # names written by this batch, casefolded as APFS and HFS+ compare them
    with journal.open("a", newline="") as fh:
        w = csv.writer(fh)

        def record(row: list[str]) -> None:
            try:
                w.writerow(row)
                fh.flush()
                _sync(fh)
            except OSError as e:
                raise OSError(e.errno, f"{Path(row[1]).name} was {verb} but the undo list {journal} could not be written: {e}") from e

        for i, src in enumerate(paths, 1):
            if cancelled():
                log.warning("%s cancelled after %d of %d files", mode.value, i - 1, len(paths))
                _log_pace(verb, sent, started)
                return TransferCounts(done, failed, skipped, replaced, kept, already)
            progress(i - 1, len(paths))
            dst, action = dest / src.name, verb
            earlier = dst.name.casefold() not in placed  # there before this batch, not written by it
            if earlier and _identical(src, dst):
                link = {"link": dst, "link_text": dst.name}
                if mode is Transfer.COPY:
                    log.info("%s is already in the destination, byte for byte, not copied again", src.name, extra=link)
                    skipped += 1
                    on_file(src, Outcome("already there, not copied", str(dst)))
                    continue
                try:
                    src.unlink()
                except OSError as e:
                    log.error(
                        "%s is already in the destination, byte for byte, but the original could not be removed: %s",
                        src, e.strerror or e, extra={"link": src, "link_text": str(src)},
                    )
                    failed += 1
                    on_file(src, Outcome(f"failed: already there, the original could not be removed: {e.strerror or e}", str(dst)))
                    continue
                placed.add(dst.name.casefold())
                on_file(src, Outcome("already there, original removed", str(dst)))
                record([str(src), str(dst), ALREADY_THERE, run, ""])
                done += 1
                already += 1
                on_moved(src)
                log.info("%s is already in the destination, byte for byte; removed the original", src.name, extra=link)
                continue
            if dst.exists():
                if earlier and conflict is Conflict.OVERWRITE:
                    action = f"{verb}, overwrote"
                    log.warning("overwriting existing %s; the old file goes to the Trash", dst, extra={"link": dst, "link_text": str(dst)})
                else:
                    dst, action = _free_name(dst), f"{verb}, renamed"
            no_trash = False
            began = time.monotonic()
            try:
                try:
                    result = _place(src, dst, mode)
                except CannotTrash:
                    no_trash = True
                    log.warning(
                        "%s could not go to the Trash, so it is kept and the new file numbered", dst.name,
                        extra={"link": dst, "link_text": dst.name},
                    )
                    dst, action = _free_name(dst), f"{verb}, renamed"
                    result = _place(src, dst, mode)
                    kept += 1
                if result.kept_source:
                    action = action.replace("moved", "copied", 1)
            except OSError as e:
                log.error("%s failed %s -> %s: %s", mode.value, src, dst, e, extra={"link": src, "link_text": str(src)})
                failed += 1
                on_file(src, Outcome(f"failed: {e.strerror or e}"))
                if e.errno in FATAL_ERRNOS or not dest.is_dir():
                    reason = (
                        f"{dest} is no longer available"
                        if not dest.is_dir()
                        else f"{dest} cannot take more files: {os.strerror(e.errno or 0)}"
                    )
                    log.error("%s stopped after %d of %d files: %s", mode.value, i, len(paths), reason)
                    _log_pace(verb, sent, started)
                    raise TransferStopped(reason, TransferCounts(done, failed, skipped, replaced, kept, already)) from e
                continue
            took, size = time.monotonic() - began, _file_size(dst)
            pace = f" · {_size(size)}"
            if not result.renamed:
                sent += size
                pace += f" in {duration(took)}, {rate(size, took)}" if took >= 1 else ""
            placed.add(dst.name.casefold())
            on_file(src, _outcome(action, result, dst, no_trash))
            record([str(src), str(dst), action, run, result.trashed])
            done += 1
            replaced += bool(result.trashed)
            if action.startswith("moved"):
                on_moved(src)
            link = {"link": dst, "link_text": dst.name}
            if action.endswith("renamed"):
                log.info("%s %s, name taken, kept both as %s%s", verb, src.name, dst.name, pace, extra=link)
            elif result.trashed:
                log.info("%s %s, the file it replaced is in the Trash%s", verb, dst.name, pace, extra=link)
            else:
                # the window shows the progress bar for these; the log file keeps each one
                log.info("%s %s%s", verb, dst.name, pace, extra={**link, "file_only": True})
    _log_pace(verb, sent, started)
    progress(len(paths), len(paths))
    return TransferCounts(done, failed, skipped, replaced, kept, already)


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _log_pace(verb: str, sent: int, started: float) -> None:
    """How much a transfer wrote and how fast, once it ends; a move that only renamed files wrote nothing to report."""
    if sent:
        took = time.monotonic() - started
        log.info("%s %s in %s, %s", verb, _size(sent), duration(took), rate(sent, took))


def _outcome(action: str, result: Placed, dst: Path, no_trash: bool) -> Outcome:
    parts = [action.split(",")[0]]
    if result.trashed:
        parts.append("replaced existing")
    elif action.endswith("renamed"):
        parts.append("kept both (the existing file could not go to the Trash)" if no_trash else "kept both")
    if result.kept_source:
        parts.append("original could not be removed")
    return Outcome(", ".join(parts), str(dst), result.trashed)


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-%f")


class JournalRow(NamedTuple):
    src: Path
    dst: Path
    action: str
    run: str  # "" for rows written before runs were recorded
    trashed: str  # where a replaced file went in the Trash


UNDONE = "undone"
ALREADY_THERE = "moved, already there"  # the destination had the file byte for byte; only the original was removed


def read_journal(journal: Path) -> list[JournalRow]:
    """Every row of the journal; rows from older versions have no run and no Trash location."""
    if not journal.exists():
        return []
    rows = []
    with journal.open(newline="") as fh:
        for cells in csv.reader(fh):
            if len(cells) < 3:
                continue
            cells += [""] * (5 - len(cells))
            rows.append(JournalRow(Path(cells[0]), Path(cells[1]), cells[2], cells[3], cells[4]))
    return rows


def last_run(journal: Path) -> list[JournalRow]:
    """The rows of the newest copy or move that has not been undone, in the order they were done; [] when there is
    none (rows from before runs were recorded cannot be undone here)."""
    rows = read_journal(journal)
    undone = {r.run for r in rows if r.action == UNDONE}
    runs = [r.run for r in rows if r.run and r.action != UNDONE and r.run not in undone]
    if not runs:
        return []
    latest = runs[-1]
    return [r for r in rows if r.run == latest and r.action != UNDONE]


def undo_run(
    rows: list[JournalRow],
    journal: Path,
    progress: Callable[[int, int], None] = lambda done, total: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> TransferCounts:
    """Reverse one run, newest file first: moved files go back where they were, copies go to the Trash, and files
    an overwrite replaced come back out of the Trash. An original a move removed because the destination already had
    it is copied back, the destination keeping its copy. Anything changed since (a file back in its old place, a copy
    edited, the original of a copy gone) is left alone and logged. Completed, the run is marked undone."""
    done = failed = skipped = 0
    for i, row in enumerate(reversed(rows), 1):
        if cancelled():
            log.warning("undo cancelled after %d of %d files; Undo again to finish it", i - 1, len(rows))
            return TransferCounts(done, failed, skipped)
        progress(i - 1, len(rows))
        try:
            if _undo_row(row):
                done += 1
            else:
                skipped += 1
        except OSError as e:
            log.error("could not undo %s: %s", row.dst.name, e, extra={"link": row.dst, "link_text": row.dst.name})
            failed += 1
    progress(len(rows), len(rows))
    if not failed:
        with journal.open("a", newline="") as fh:
            csv.writer(fh).writerow(["", "", UNDONE, rows[0].run, ""])
            fh.flush()
            _sync(fh)
    return TransferCounts(done, failed, skipped)


def _undo_row(row: JournalRow) -> bool:
    """Reverse one row; False when it was left alone (logged why)."""
    link = {"link": row.dst, "link_text": row.dst.name}
    for side in (row.dst, row.src):
        if drive := missing_volume(side):  # not gone, just not connected: fail, so the run can be undone later
            raise OSError(errno.ENXIO, f"the drive {drive} is not connected", str(side))
    if not row.dst.exists():
        log.warning("%s is no longer in the destination; nothing to undo", row.dst.name, extra=link)
        return False
    if row.action == ALREADY_THERE:
        if row.src.exists():
            log.warning("%s is back in its old place already; left as is", row.src.name, extra=link)
            return False
        row.src.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(row.dst, row.src)  # the destination had it before the move, so it stays there too
        log.info("put back the original %s", row.src.name, extra={"link": row.src, "link_text": row.src.name})
        return True
    if row.action.startswith("moved"):
        if row.src.exists():
            log.warning("%s is back in its old place already; left as is", row.src.name, extra=link)
            return False
        row.src.parent.mkdir(parents=True, exist_ok=True)
        _place(row.dst, row.src, Transfer.MOVE)
        log.info("moved %s back", row.src.name, extra={"link": row.src, "link_text": row.src.name})
    elif row.action.startswith("copied"):
        if not row.src.exists():
            log.warning("kept the copy %s: its original is gone", row.dst.name, extra=link)
            return False
        if not _already_there(row.src, row.dst):
            log.warning("kept the copy %s: it changed after the copy", row.dst.name, extra=link)
            return False
        if not macos.trash(str(row.dst)):
            raise OSError(errno.EPERM, "could not move the copy to the Trash", str(row.dst))
        log.info("moved the copy %s to the Trash", row.dst.name, extra=link)
    else:
        log.warning("cannot undo %s (%s)", row.dst.name, row.action, extra=link)
        return False
    if row.trashed and Path(row.trashed).exists() and not row.dst.exists():
        _place(Path(row.trashed), row.dst, Transfer.MOVE)
        log.info("put back %s from the Trash", row.dst.name, extra=link)
    return True
