"""Trim a video to the stretches where the reference person is on screen.

A coarse pass scores frames spread through the whole video, a fine pass six a second where the person enters or
leaves, and the kept stretches are exported with Apple's encoder at its highest quality, cut to within a frame."""

from __future__ import annotations

import bisect
import logging
import math
import os
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from enum import Enum, StrEnum, auto
from pathlib import Path
from typing import Any, NamedTuple

import cv2
import numpy as np
import objc

# by name: the framework modules look a name up on its first use, and two threads doing so at once can fail
from AVFoundation import (
    AVAssetExportPresetHEVCHighestQuality,
    AVAssetExportPresetHighestQuality,
    AVAssetExportPresetPassthrough,
    AVAssetExportSession,
    AVAssetExportSessionStatusCancelled,
    AVAssetExportSessionStatusCompleted,
    AVFileTypeMPEG4,
    AVMediaTypeAudio,
    AVMediaTypeVideo,
    AVMetadataCommonKeyCreationDate,
    AVMutableAudioMix,
    AVMutableAudioMixInputParameters,
    AVMutableComposition,
    AVURLAsset,
    AVURLAssetPreferPreciseDurationAndTimingKey,
)
from CoreMedia import (
    CMTimeAdd,
    CMTimeGetSeconds,
    CMTimeMakeWithSeconds,
    CMTimeRangeGetEnd,
    CMTimeRangeMake,
    kCMPersistentTrackID_Invalid,
    kCMTimeZero,
)
from Foundation import NSURL

from vaquero.engine import FaceMatcher, _free_name

log = logging.getLogger("vaquero")

# AVFoundation reads these; .avi and .mkv are scanned but cannot be trimmed
TRIM_EXTS = {".mov", ".mp4", ".m4v"}
FINE_FPS = 6.0
SHORT_VIDEO = 60.0  # videos up to this long get the fine pass throughout
PAD = 0.08  # seconds kept on each side of a stretch, under one frame of slack at 6 fps
JOIN_GAP = 1.0  # with a margin, stretches this close after it in one shot are joined: so short a skip reads as a glitch
BETWEEN = 10.0  # seconds; shots without a face are kept between two of the person's this close
NEAR = 3.0  # seconds either side of a match, in its shot, searched closely for a face turned sideways
CUT = 12.0  # a frame differs from the one before by this much (mean of 0 to 255) where the camera cuts
CUT_SLACK = 2e-3  # seconds
CUT_ALONE = 2.0  # and by this many times more than the frames around it do: movement changes many in a row
FAINT_CUT = 5.0  # dark or flat pictures differ less, so a smaller change counts
FAINT_ALONE = 8.0  # where the frames around it hardly change at all
WEAK = 0.1  # a face near a match may score this much under the threshold
WEAK_FLOOR = 0.25  # but no less than this: strangers reach it
SAME_PLACE = 0.3  # a followed face overlaps its box in the sample before by this much (intersection over union)
SAME_FACE = 0.5  # and is this similar to it
SCORE_SHARE = 0.5  # share of the progress bar the face passes take; the export takes the rest
JOIN_SHARE = 0.1  # share of the export its last steps, the sound and the join, take
SEEK_SLACK = 0.05  # a seek landing later than this past its target is retried from earlier
STALL_SECONDS = 60.0  # an export whose progress and file both stay still this long is restarted
EXPORT_TRIES = 4
LANES = 3  # parts of a video searched, and stretches encoded, side by side; more only compete for the same processors
MIN_PART = 10.0  # seconds; a shorter part costs more to open than it saves
ENDED_EARLY = 0.9  # decoding that stops before this share of the container's length is reported
PARTIAL = ".vaquero-trim.partial"  # the export's working folder, in the destination


class Format(StrEnum):
    HEVC = "hevc"
    H264 = "h264"


class Search(StrEnum):
    FAST = "fast"
    STANDARD = "standard"
    THOROUGH = "thorough"


PRESETS = {Format.HEVC: AVAssetExportPresetHEVCHighestQuality, Format.H264: AVAssetExportPresetHighestQuality}
COARSE_FPS = {Search.FAST: 0.5, Search.STANDARD: 1.0, Search.THOROUGH: 2.0}


@dataclass(frozen=True)
class TrimOptions:
    format: Format = Format.HEVC
    search: Search = Search.STANDARD
    margin: float = 0.5  # seconds kept on each side of a stretch, beyond PAD
    folder: Path | None = None  # where the trimmed video goes; None is beside the original
    # seconds a shot the person is in is kept either side of a match, face in view or not; a video filmed in one take
    # is one shot. 0 is off
    whole_shot: float = 10.0
    between: bool = True  # with whole_shot, also the shots between them where no face shows

    def kept(self) -> str:
        """What is kept around a match, for the log."""
        if self.whole_shot:
            return f"whole shots up to {self.whole_shot:g} s" + (", faceless shots in between" if self.between else "")
        return f"margin {self.margin:g} s" if self.margin else "no margin"


Progress = Callable[[float], None]  # fraction done, 0 to 1
Cancelled = Callable[[], bool]


class TrimCancelled(RuntimeError):
    pass


class ExportStalled(OSError):
    pass


def can_trim(path: Path) -> bool:
    return path.suffix.lower() in TRIM_EXTS


def trimmed_name(src: Path, person: str, folder: Path | None = None) -> Path:
    """'clip.mov' and person 'Anna' -> 'clip.Anna.mp4' in folder (beside src by default), numbered if taken."""
    dst = (folder or src.parent) / f"{src.stem}.{person}.mp4"
    return _free_name(dst) if dst.exists() else dst


def stretches(
    hits: list[float], step: float, end: float, margin: float = 0.0, cuts: list[float] | None = None
) -> list[tuple[float, float]]:
    """Join sample times that matched, no more than two samples apart, into (start, end) stretches: each runs from
    its first hit to one sample past its last, widened by PAD and margin, kept within its shot, 0 and end. Stretches
    that then touch are joined, and with a margin those left within JOIN_GAP in one shot."""
    bounds = [0.0, *(c for c in cuts or [] if 0.0 < c < end), end]
    runs: list[list[float]] = []  # first hit, last hit, shot
    for t in sorted(hits):
        shot = min(bisect.bisect_right(bounds, t + 1e-3), len(bounds) - 1)
        if runs and runs[-1][2] == shot and t - runs[-1][1] <= 2 * step + 1e-6:
            runs[-1][1] = t
        else:
            runs.append([t, t, shot])
    gap = JOIN_GAP if margin else 0.0
    out: list[list[float]] = []
    for first, last, shot in runs:
        opens, closes = bounds[int(shot) - 1], bounds[int(shot)]
        a, b = max(opens, first - PAD - margin), min(closes, last + step + PAD + margin)
        if opens > 0.0 and first - opens <= step + PAD:  # there since the cut, a sample or less before
            a = opens
        if out and (a <= out[-1][1] or (out[-1][2] == shot and a <= out[-1][1] + gap)):
            out[-1][1:] = [max(out[-1][1], b), shot]
        else:
            out.append([a, b, shot])
    shots = set(bounds[1:-1])
    # just inside a cut, or rounding could let in a frame of the shot across it
    return [(a + CUT_SLACK * (a in shots), b - CUT_SLACK * (b in shots)) for a, b, _ in out]


def find_cuts(changes: list[tuple[float, float]]) -> list[float]:
    """The times a new shot starts, from each frame's time and how much it differs from the frame before."""
    cuts = []
    for i, (t, change) in enumerate(changes):
        around = max((c for _, c in changes[max(0, i - 3) : i] + changes[i + 1 : i + 4]), default=0.0)
        if (change > CUT and change > CUT_ALONE * around) or (change > FAINT_CUT and change > FAINT_ALONE * around):
            cuts.append(t)
    return cuts


def _thumbnail(frame) -> np.ndarray:
    skip = max(1, min(frame.shape[:2]) // 144)
    return cv2.resize(frame[::skip, ::skip], (64, 36), interpolation=cv2.INTER_AREA).astype(np.int16)


def gaps(kept: list[tuple[float, float]], end: float, reach: float, whole: float) -> list[tuple[float, float]]:
    """The time around kept stretches, up to reach from each, and all of what lies between two when that is no more
    than whole."""
    out: list[tuple[float, float]] = []
    for k, (a, b) in enumerate([(0.0, 0.0), *kept]):
        c = kept[k][0] if k < len(kept) else end
        if k and k < len(kept) and c - b <= max(whole, 2 * reach):
            out.append((b, c))
            continue
        if k:
            out.append((b, min(b + reach, c)))
        if k < len(kept):
            out.append((max(b, c - reach), c))
    return [(a, b) for a, b in out if b - a > 2 * CUT_SLACK]


def bridge(
    kept: list[tuple[float, float]], seen: dict[float, list[Look]], cuts: list[float], between: bool
) -> list[tuple[float, float]]:
    """kept with the stretches that meet at a cut joined and, with between, the shots without a face added where no
    more than BETWEEN separates two whole shots."""
    out = list(kept)
    if between:
        times = sorted(seen)
        for (_, b), (c, _) in zip(kept, kept[1:]):
            inside = [t for t in cuts if b <= t <= c]
            if c - b > BETWEEN or not inside or inside[0] - b > 2 * CUT_SLACK or c - inside[-1] > 2 * CUT_SLACK:
                continue
            for start, stop in zip(inside, inside[1:]):
                looked = times[bisect.bisect_left(times, start - 1e-3) : bisect.bisect_left(times, stop - 1e-3)]
                # the coarse pass alone could step over a brief face
                close = looked and np.diff([start, *looked, stop]).max() <= 2.5 / FINE_FPS
                if close and not any(seen[t] for t in looked):
                    out.append((start + CUT_SLACK, stop - CUT_SLACK))
    joined: list[tuple[float, float]] = []
    for a, b in sorted(out):
        if joined and a - joined[-1][1] <= 2 * CUT_SLACK + 1e-6:
            joined[-1] = (joined[-1][0], b)
        else:
            joined.append((a, b))
    return joined


def windows(hits: list[float], end: float, reach: float) -> list[tuple[float, float]]:
    """The fine pass's ranges: reach either side of each coarse hit, overlaps merged."""
    out: list[list[float]] = []
    for t in sorted(hits):
        a, b = max(0.0, t - reach), min(end, t + reach)
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


class Look(NamedTuple):
    """A face in one sampled frame."""

    score: float  # similarity to the reference photos
    bbox: np.ndarray  # x1, y1, x2, y2
    embedding: np.ndarray


def _looks(matcher: FaceMatcher, frame) -> list[Look]:
    if matcher.centroid is None:
        raise RuntimeError("load_references must run before trimming")
    return [Look(float(e @ matcher.centroid), face.bbox, e) for face, e in matcher.embeddings(frame)]


def _overlap(a: np.ndarray, b: np.ndarray) -> float:
    """Intersection over union of two boxes."""
    w, h = np.minimum(a[2:], b[2:]) - np.maximum(a[:2], b[:2])
    if w <= 0 or h <= 0:
        return 0.0
    both = float(w * h)
    return both / (float(np.prod(a[2:] - a[:2]) + np.prod(b[2:] - b[:2])) - both)


def turned(seen: dict[float, list[Look]], threshold: float, cuts: list[float]) -> list[float]:
    """The sampled times that show the person sideways, in a shot that also matches: near a match, a face scoring a
    little under the threshold, or one that follows on, sample by sample, from the person's face in the same place."""
    weak = min(threshold, max(threshold - WEAK, WEAK_FLOOR))
    shots: dict[int, list[float]] = {}
    for t in sorted(seen):
        shots.setdefault(bisect.bisect_right(cuts, t + 1e-3), []).append(t)
    out: list[float] = []
    for times in shots.values():
        matched = {t for t in times if any(f.score >= threshold for f in seen[t])}
        if not matched:
            continue
        near = np.array(sorted(matched))
        person: dict[float, Look] = {}
        for t in times:
            best = max(seen[t], key=lambda f: f.score, default=None)
            if best is not None and best.score >= weak and np.abs(near - t).min() <= NEAR:
                person[t] = best
        for order in (times, times[::-1]):  # a face turns away after a match, or towards one
            for before, t in zip(order, order[1:]):
                if t in person or before not in person or abs(t - before) > 2.5 / FINE_FPS:
                    continue
                was = person[before]
                on = max(seen[t], key=lambda f: _overlap(f.bbox, was.bbox), default=None)
                if on is None or _overlap(on.bbox, was.bbox) < SAME_PLACE:
                    continue
                if float(on.embedding @ was.embedding) >= SAME_FACE:
                    person[t] = on
        out += person.keys() - matched
    return sorted(out)


class Landing(Enum):
    GOOD = auto()
    LATE = auto()  # past start: frames in between are missed
    END = auto()  # no frame there


def _seek(cap: cv2.VideoCapture, start: float) -> Landing:
    """Grab the frame at or just before start. A seek in variable frame rate video can land seconds late; it is
    retried from earlier by the overshoot, and the frames before start are skipped by the caller."""
    target = start
    for _ in range(3):
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, target) * 1000)
        if not cap.grab():
            return Landing.END
        landed = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if landed <= start + SEEK_SLACK or target <= 0:
            return Landing.GOOD
        target -= landed - start + 0.5
    return Landing.LATE


class Sampled(NamedTuple):
    last: float  # the time of the last frame decoded
    checked: int  # frames handed to check
    ended: bool  # the video ran out before the range did
    late: bool = False  # the seek to the range's start missed frames
    changes: list[tuple[float, float]] = []  # each frame's time and difference from the one before, when asked for


def _sample(
    cap: cv2.VideoCapture, start: float, end: float, fps: float, check: Callable[[float, Any], None],
    cancelled: Cancelled, watch: bool = False,
) -> Sampled:
    """Decode start..end in order and hand check every frame that falls on the fps grid; with watch, note how much
    every frame differs from the one before. Sequential decoding: seeking per sample would decode from the keyframe
    before each one, seconds of frames apart."""
    # every range seeks, from 0 too: the one before it left the decoder elsewhere
    landing = _seek(cap, start)
    grabbed, late = landing is not Landing.END, landing is Landing.LATE
    step = 1 / fps
    due = last = start
    checked = 0
    changes: list[tuple[float, float]] = []
    before = None
    if not grabbed:
        return Sampled(last, checked, True)
    while not cancelled():
        if grabbed:  # the seek's frame comes first
            grabbed = False
        elif not cap.grab():
            return Sampled(last, checked, True, late, changes)
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if t > end:
            if before is not None:  # the next range's first frame, which has none before it there
                ok, frame = cap.retrieve()
                if ok:
                    changes.append((t, float(np.abs(_thumbnail(frame) - before).mean())))
            return Sampled(last, checked, False, late, changes)
        if t + 1e-3 < start:  # a seek lands at or before its target
            continue
        last = t
        sample = t + 1e-3 >= due
        if not sample and not watch:
            continue
        ok, frame = cap.retrieve()
        if ok and watch:
            now = _thumbnail(frame)
            if before is not None:
                changes.append((t, float(np.abs(now - before).mean())))
            before = now
        if not sample:
            continue
        if ok:
            check(t, frame)
            checked += 1
        due += step * max(1, int((t - due) / step) + 1)
    raise TrimCancelled


def _finish(jobs: list[Future], stop: threading.Event, tick: Callable[[], None]) -> None:
    """Wait for jobs, calling tick meanwhile; the first failure, or a tick that raises, sets stop to end the rest."""
    try:
        while wait(jobs, timeout=0.25, return_when=FIRST_EXCEPTION).not_done:
            if any(f.done() and f.exception() for f in jobs):
                break
            tick()
    finally:
        stop.set()
    errors = [e for f in jobs if (e := f.exception())]
    if errors:  # the failure itself, not the cancel it caused in the others
        raise next((e for e in errors if not isinstance(e, TrimCancelled)), errors[0])


def _sample_all(
    path: Path, length: float, ranges: list[tuple[float, float]], fps: float, check: Callable[[float, Any], None],
    cancelled: Cancelled, progress: Progress, watch: bool = False,
) -> list[Sampled]:
    """_sample over each range, LANES at a time, each lane with a decoder of its own; check is called from the lanes'
    threads. progress gets the share of the ranges covered, from the calling thread."""
    results: list[Sampled | None] = [None] * len(ranges)
    at = [a for a, _ in ranges]
    todo = iter(range(len(ranges)))
    lock, stop = threading.Lock(), threading.Event()

    def lane() -> None:
        cap = cv2.VideoCapture(str(path))
        try:
            while not stop.is_set():
                with lock:
                    i = next(todo, None)
                if i is None:
                    return

                def seen(t: float, frame, i: int = i) -> None:
                    check(t, frame)
                    at[i] = t

                a, b = ranges[i]
                results[i] = _sample(cap, a, b, fps, seen, lambda: stop.is_set() or cancelled(), watch)
                at[i] = b
        finally:
            cap.release()

    ends = [b if math.isfinite(b) else max(a, length) for a, b in ranges]  # a range to the end, by the estimate
    total = sum(b - a for (a, _), b in zip(ranges, ends)) or 1.0
    with ThreadPoolExecutor(min(LANES, len(ranges)) or 1, thread_name_prefix="trim") as pool:
        lanes = [pool.submit(lane) for _ in range(min(LANES, len(ranges)))]
        _finish(lanes, stop, lambda: progress(
            min(sum(min(t, b) - a for t, (a, _), b in zip(at, ranges, ends)) / total, 1.0)
        ))
    progress(1.0)
    return [s for s in results if s is not None]


def _parts(length: float, fps: float) -> list[tuple[float, float]]:
    """The whole video in ranges to sample side by side, cut on the fps grid so the frames checked stay the same;
    the last has no end, since a container's length is an estimate."""
    n = max(1, min(2 * LANES, int(length // MIN_PART)))
    cuts = [math.floor(length * k / n * fps) / fps for k in range(n)]
    # _sample takes frames from 1 ms before a range's start: end there, for no frame to fall between two
    return [(a, b - 1e-3) for a, b in zip(cuts, cuts[1:])] + [(cuts[-1], math.inf)]


def _sweep(
    path: Path, length: float, fps: float, matches: Callable[[float, Any], bool], cancelled: Cancelled,
    progress: Progress,
) -> tuple[list[float], float, int, list[float]]:
    """Check the whole video at fps: the times that match, the time of its last frame, how many frames were checked,
    and the times the camera cuts."""

    def attempt(parts: list[tuple[float, float]]) -> tuple[list[float], list[Sampled]]:
        hits: list[float] = []

        def check(t: float, frame) -> None:
            if matches(t, frame):
                hits.append(t)

        return hits, _sample_all(path, length, parts, fps, check, cancelled, progress, watch=True)

    parts = _parts(length, fps)
    hits, got = attempt(parts)
    if len(parts) > 1 and (any(s.late for s in got) or any(s.ended for s in got[:-1]) or not got[-1].checked):
        # variable frame rate, damaged, or shorter than its container says: seeks in it miss frames or land past the
        # end, and only decoding from the start sees what is there
        hits, got = attempt([(0.0, math.inf)])
    return hits, got[-1].last, sum(s.checked for s in got), find_cuts(sorted({c for s in got for c in s.changes}))


@dataclass(frozen=True)
class Found:
    stretches: list[tuple[float, float]]
    length: float  # seconds decoded
    estimate: float  # seconds the container claims


def edges(
    hits: list[float], end: float, reach: float, joined: float, cuts: list[float] | None = None
) -> tuple[list[tuple[float, float]], list[float]]:
    """Where the person enters and leaves: the ranges before and after each run of hits no more than joined apart in
    one shot, and the hits themselves with the runs filled in at the fine pass's rate. A range goes on for reach, but
    no more than joined past a cut."""
    cuts = cuts or []
    filled: list[float] = []
    runs: list[list[float]] = []
    for t in sorted(hits):
        same = runs and bisect.bisect(cuts, t + 1e-3) == bisect.bisect(cuts, runs[-1][1] + 1e-3)
        if same and t - runs[-1][1] <= joined:
            runs[-1][1] = t
        else:
            runs.append([t, t])
    wanted: list[tuple[float, float]] = []
    for k, (a, b) in enumerate(runs):
        filled += [a + n / FINE_FPS for n in range(int((b - a) * FINE_FPS) + 1)] + [b]
        shot = bisect.bisect(cuts, a + 1e-3), bisect.bisect(cuts, b + 1e-3)
        opens = cuts[shot[0] - 1] if shot[0] else 0.0
        closes = cuts[shot[1]] if shot[1] < len(cuts) else end
        before = max(a - reach, min(opens, a - joined), runs[k - 1][1] + 2e-3 if k else 0.0)
        after = min(b + reach, max(closes, b + joined), runs[k + 1][0] - 2e-3 if k + 1 < len(runs) else end)
        wanted += [(before, a - 2e-3), (b + 2e-3, after)]
    ranges: list[tuple[float, float]] = []
    for a, b in wanted:
        if ranges and a <= ranges[-1][1]:
            a = ranges[-1][1] + 2e-3
        if a < b:
            ranges.append((a, b))
    return ranges, filled


def find_person(
    matcher: FaceMatcher, path: Path, threshold: float, progress: Progress, cancelled: Cancelled,
    coarse_fps: float = COARSE_FPS[Search.STANDARD], margin: float = 0.0, whole_shot: float = 0.0,
    between: bool = False,
) -> Found:
    """The stretches of the video at path where a face matches, or is the person's turned sideways; with whole_shot,
    the shots where one does, up to that many seconds either side of it."""
    if whole_shot:
        margin = whole_shot
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise OSError(f"cannot read the video {path.name}")
        frames, fps = cap.get(cv2.CAP_PROP_FRAME_COUNT), cap.get(cv2.CAP_PROP_FPS)
    finally:
        cap.release()
    # the container's estimate, for progress and the choice of passes only: variable frame rate videos often run
    # past it, so the sweep decodes to the real end
    estimate = frames / fps if frames > 0 and fps > 0 else 0.0
    if estimate <= 0:
        raise OSError(f"cannot read the length of {path.name}")
    short = estimate <= SHORT_VIDEO
    base = SCORE_SHARE if short else SCORE_SHARE * 0.8
    shown = 0.0

    def report(f: float) -> None:  # a second attempt, or a pass that starts over, never takes the bar back
        nonlocal shown
        shown = max(shown, f)
        progress(shown)

    seen: dict[float, list[Look]] = {}

    def matches(t: float, frame) -> bool:
        seen[t] = _looks(matcher, frame)
        return any(f.score >= threshold for f in seen[t])

    hits, last, checked, cuts = _sweep(
        path, estimate, FINE_FPS if short else coarse_fps, matches, cancelled, lambda f: report(base * f)
    )
    if not checked:
        raise OSError(f"no frame of {path.name} could be decoded")
    length = last + 1 / fps
    if not short and hits:
        # the person's first frame lies within one coarse step before a hit
        step = 1 / coarse_fps
        coarse, hits = hits, []
        if whole_shot:  # a shot with a hit is settled: only what lies around it is left to check
            hits = coarse
            ranges = gaps(
                stretches(coarse, 1 / FINE_FPS, length, margin, cuts), length, max(step, NEAR), BETWEEN * between
            )
        elif margin and step - 2 * (margin + PAD) < JOIN_GAP:
            # between two hits a step apart in one shot, the margin and JOIN_GAP close all but rare sub-second flicker
            ranges, hits = edges(coarse, length, max(step, NEAR), 1.5 * step, cuts)
        else:
            ranges = windows(coarse, length, max(step, NEAR))

        def check(t: float, frame) -> None:
            if matches(t, frame):
                hits.append(t)

        def fine(where: list[tuple[float, float]], look: Callable[[float, Any], None]) -> list[Sampled]:
            return _sample_all(
                path, estimate, where, FINE_FPS, look, cancelled, lambda f: report(base + (SCORE_SHARE - base) * f)
            )

        missed = [r for r, s in zip(ranges, fine(ranges, check)) if s.late or (s.ended and not s.checked)]
        if missed:  # their seeks skipped frames: read through from the start, checking only there
            fine([(0.0, max(b for _, b in missed))], lambda t, frame: any(a <= t <= b for a, b in missed) and check(t, frame))
    if hits:
        hits = hits + turned(seen, threshold, cuts)
    kept = stretches(hits, 1 / FINE_FPS, length, margin, cuts)
    return Found(bridge(kept, seen, cuts, between) if whole_shot else kept, length, estimate)


def _media_start(track) -> float:
    """Where a track's media begins on the asset's timeline, past any leading empty edit; OpenCV's frame times
    count from there."""
    for segment in track.segments():
        if not segment.isEmpty():
            return float(CMTimeGetSeconds(segment.timeMapping().target.start))
    return 0.0


def _asset(path: Path):
    return AVURLAsset.URLAssetWithURL_options_(
        NSURL.fileURLWithPath_(str(path)), {AVURLAssetPreferPreciseDurationAndTimingKey: True}
    )


def _insert(track, span, source, at) -> None:
    ok, err = track.insertTimeRange_ofTrack_atTime_error_(span, source, at, None)
    if not ok:
        raise OSError(f"cannot cut the video: {err.localizedDescription() if err else 'unknown error'}")


def _picture(asset, stretch: tuple[float, float]):
    """One stretch of the asset's video. Subtitle and data tracks do not survive an MP4 export."""
    (source, *_), (a, b) = asset.tracksWithMediaType_(AVMediaTypeVideo), stretch
    comp = AVMutableComposition.composition()
    track = comp.addMutableTrackWithMediaType_preferredTrackID_(AVMediaTypeVideo, kCMPersistentTrackID_Invalid)
    track.setPreferredTransform_(source.preferredTransform())  # portrait phone videos stay upright
    start = CMTimeMakeWithSeconds(a + _media_start(source), 6000)
    _insert(track, CMTimeRangeMake(start, CMTimeMakeWithSeconds(b - a, 6000)), source, kCMTimeZero)
    return comp


def _sound(asset, keep: list[tuple[float, float]], lengths: list):
    """The asset's sound from the start of each stretch, for as long as its encoded picture runs, back to back; None
    when there is none there."""
    sources = asset.tracksWithMediaType_(AVMediaTypeAudio)
    if not sources:
        return None
    comp = AVMutableComposition.composition()
    track = comp.addMutableTrackWithMediaType_preferredTrackID_(AVMediaTypeAudio, kCMPersistentTrackID_Invalid)
    offset, at = _media_start(asset.tracksWithMediaType_(AVMediaTypeVideo)[0]), kCMTimeZero
    for (a, _), length in zip(keep, lengths, strict=True):
        _insert(track, CMTimeRangeMake(CMTimeMakeWithSeconds(a + offset, 6000), length), sources[0], at)
        at = CMTimeAdd(at, length)
    return comp if CMTimeGetSeconds(track.timeRange().duration) > 0 else None


def _audio_mix(comp):
    """An unchanged mix, which makes the export encode the audio: copied as it is, each cut carries up to a second of
    earlier sound that only an edit list hides, and a player that ignores edit lists drifts out of sync."""
    params = []
    for track in comp.tracksWithMediaType_(AVMediaTypeAudio):
        p = AVMutableAudioMixInputParameters.audioMixInputParametersWithTrack_(track)
        p.setVolume_atTime_(1.0, kCMTimeZero)
        params.append(p)
    mix = AVMutableAudioMix.audioMix()
    mix.setInputParameters_(params)
    return mix


def has_audio(path: Path) -> bool:
    asset = AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(path)), None)
    return bool(asset.tracksWithMediaType_(AVMediaTypeAudio))


def _metadata(asset) -> list:
    """The source's metadata (capture date, location, title), with the movie header's creation date added when no
    item carries one: an export stamps its own."""
    items = list(asset.metadata())
    created = asset.creationDate()
    if created is not None and not any(i.commonKey() == AVMetadataCommonKeyCreationDate for i in items):
        items.append(created)
    return items


def _size(path: Path | None) -> int:
    try:
        return path.stat().st_size if path else 0
    except OSError:
        return 0


def _await(
    session, progress: Progress, cancelled: Cancelled, out: Path | None = None, stall: float = STALL_SECONDS
) -> None:
    """Wait for an export to end, cancelling it on request, or when neither its progress nor the size of out has
    moved for stall seconds: the last step of a large export, or one onto a slow share, holds its progress still
    while the file grows."""
    finished = threading.Event()
    session.exportAsynchronouslyWithCompletionHandler_(finished.set)
    seen, size, moved = -1.0, -1, time.monotonic()
    while not finished.wait(0.25):
        if cancelled():
            session.cancelExport()
        now, done, grown = time.monotonic(), float(session.progress()), _size(out)
        if done > seen or grown > size:
            seen, size, moved = max(seen, done), max(size, grown), now
        elif now - moved > stall:
            session.cancelExport()
            if not finished.wait(30):  # a session still writing must not share its file with a retry
                raise OSError(f"the export stopped moving at {seen:.0%} and could not be stopped")
            if session.status() == AVAssetExportSessionStatusCompleted:  # it finished as it was stopped
                break
            if cancelled():
                raise TrimCancelled
            raise ExportStalled(f"the export stopped moving at {seen:.0%}")
        progress(done)
    if session.status() == AVAssetExportSessionStatusCancelled:
        raise TrimCancelled
    if session.status() != AVAssetExportSessionStatusCompleted:
        err = session.error()
        raise OSError(f"export failed: {err.localizedDescription() if err else 'unknown error'}")


def _encode(
    name: str, comp, preset: str, out: Path, progress: Progress, cancelled: Cancelled, metadata: list | None = None,
    mix=None,
) -> None:
    """Export comp, a part of the video name, to out, starting again when macOS stalls."""
    for attempt in range(1, EXPORT_TRIES + 1):
        if cancelled():
            raise TrimCancelled
        session = AVAssetExportSession.alloc().initWithAsset_presetName_(comp, preset)
        if session is None:
            raise OSError(f"this Mac cannot export with {preset}")
        session.setOutputURL_(NSURL.fileURLWithPath_(str(out)))
        session.setOutputFileType_(AVFileTypeMPEG4)
        session.setShouldOptimizeForNetworkUse_(True)
        if metadata is not None:
            session.setMetadata_(metadata)
        if mix is not None:
            session.setAudioMix_(mix)
        out.unlink(missing_ok=True)
        try:
            return _await(session, progress, cancelled, out)
        except ExportStalled as e:
            if attempt == EXPORT_TRIES or cancelled():
                raise
            log.warning("trim export of %s: %s; starting it again (try %d of %d)", name, e, attempt + 1, EXPORT_TRIES)


def _join(pieces: list[Path], lengths: list, sound: Path | None):
    """The encoded pieces back to back, each whole, over the sound."""
    comp = AVMutableComposition.composition()
    track = comp.addMutableTrackWithMediaType_preferredTrackID_(AVMediaTypeVideo, kCMPersistentTrackID_Invalid)
    at = kCMTimeZero
    for path, length in zip(pieces, lengths, strict=True):
        source = _track(path, AVMediaTypeVideo)
        _insert(track, source.timeRange(), source, at)
        at = CMTimeAdd(at, length)
    if sound is not None:
        source = _track(sound, AVMediaTypeAudio)
        track = comp.addMutableTrackWithMediaType_preferredTrackID_(AVMediaTypeAudio, kCMPersistentTrackID_Invalid)
        _insert(track, source.timeRange(), source, kCMTimeZero)
    return comp


def _track(path: Path, media: str):
    tracks = _asset(path).tracksWithMediaType_(media)
    if not tracks:
        raise OSError(f"{path.name} was encoded without a track")
    return tracks[0]


def _write(
    src: Path, keep: list[tuple[float, float]], work: Path, progress: Progress, cancelled: Cancelled, fmt: Format
) -> Path:
    """Encode each stretch of src on its own, then the sound in one go, and join them without encoding again. macOS
    stalls a HEVC export of many cuts at random, and nearly every long one."""
    asset = _asset(src)
    videos = asset.tracksWithMediaType_(AVMediaTypeVideo)
    if not videos:
        raise OSError(f"no video track in {src.name}")
    # past the last frame there is nothing to encode
    last = CMTimeGetSeconds(CMTimeRangeGetEnd(videos[0].timeRange())) - _media_start(videos[0])
    keep = [(a, min(b, last)) for a, b in keep if a < last]
    if not keep:
        raise OSError(f"nothing of {src.name} is left to keep")
    pieces = [work / f"{i}.mp4" for i in range(len(keep))]
    done = [0.0] * len(keep)
    stop = threading.Event()

    def encode(i: int) -> None:
        with objc.autorelease_pool():
            _encode(
                src.name, _picture(_asset(src), keep[i]), PRESETS[fmt], pieces[i], lambda f: done.__setitem__(i, f),
                lambda: stop.is_set() or cancelled(),
            )
            done[i] = 1.0

    total = sum(b - a for a, b in keep) or 1.0
    with ThreadPoolExecutor(LANES, thread_name_prefix="trim") as pool:
        _finish([pool.submit(encode, i) for i in range(len(keep))], stop, lambda: progress(
            (1 - JOIN_SHARE) * sum(f * (b - a) for f, (a, b) in zip(done, keep)) / total
        ))

    # a piece ends with a whole frame, so it can outlast its stretch by most of one; the sound follows the pieces
    lengths = [_track(p, AVMediaTypeVideo).timeRange().duration for p in pieces]
    heard, sound = _sound(asset, keep, lengths), None
    if heard is not None:
        sound = work / "sound.mp4"
        _encode(
            src.name, heard, PRESETS[fmt], sound, lambda f: progress(1 - JOIN_SHARE + JOIN_SHARE / 2 * f), cancelled,
            mix=_audio_mix(heard),
        )
    out = work / "joined.mp4"
    _encode(
        src.name, _join(pieces, lengths, sound), AVAssetExportPresetPassthrough, out,
        lambda f: progress(1 - JOIN_SHARE / 2 + JOIN_SHARE / 2 * f), cancelled, _metadata(asset),
    )
    return out


def export(
    src: Path, keep: list[tuple[float, float]], dst: Path, progress: Progress, cancelled: Cancelled,
    fmt: Format = Format.HEVC,
) -> Path:
    """Write the kept stretches of src, back to back, to dst with its audio, metadata and dates; the file appears
    only when complete, numbered if dst was taken meanwhile. Returns where it went."""
    if cancelled():
        raise TrimCancelled
    work = dst.with_name(PARTIAL)
    # left by a force quit; on exFAT a file's ._ companion goes with it, which rmtree reports as an error
    shutil.rmtree(work, ignore_errors=True)
    for old in dst.parent.glob(f"{PARTIAL}.mp4*"):  # working files 0.36 and earlier could leave
        old.unlink(missing_ok=True)
    work.mkdir()
    try:
        with objc.autorelease_pool():
            made = _write(src, keep, work, lambda f: progress(SCORE_SHARE + (1 - SCORE_SHARE) * f), cancelled, fmt)
        if dst.exists():  # something took the name while the export ran
            dst = _free_name(dst)
        os.replace(made, dst)
    finally:
        shutil.rmtree(work, ignore_errors=True)  # what a dropped share keeps, the next trim there removes
    try:
        st = src.stat()
        os.utime(dst, (st.st_atime, st.st_mtime))
    except OSError as e:  # the video is written; only its dates are off
        log.warning("%s keeps today's date: %s", dst.name, e)
    progress(1.0)
    return dst


def trim_video(
    matcher: FaceMatcher, src: Path, person: str, threshold: float, progress: Progress, cancelled: Cancelled,
    options: TrimOptions = TrimOptions(),
) -> tuple[Path, list[tuple[float, float]]] | None:
    """Trim src to the person; the new file and its stretches, or None when no frame matches (nothing written)."""
    # checked before the search, which can take minutes
    if options.folder is not None:
        options.folder.mkdir(parents=True, exist_ok=True)
    folder = options.folder or src.parent
    if not os.access(folder, os.W_OK | os.X_OK):
        raise PermissionError(f"no permission to add files to {folder}")
    found = find_person(
        matcher, src, threshold, progress, cancelled, COARSE_FPS[options.search], options.margin, options.whole_shot,
        options.between,
    )
    if found.length < ENDED_EARLY * found.estimate:
        log.warning(
            "%s could be read only to %.0f s of its %.0f s; the rest is left out", src.name, found.length, found.estimate,
            extra={"link": src, "link_text": src.name},
        )
    if not found.stretches:
        return None
    dst = trimmed_name(src, person, options.folder)
    return export(src, found.stretches, dst, progress, cancelled, options.format), found.stretches
