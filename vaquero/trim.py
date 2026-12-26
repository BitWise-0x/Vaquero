"""Trim a video to the stretches where the reference person is on screen.

A coarse pass scores frames spread through the whole video, a fine pass six a second where the person enters or
leaves, and the kept stretches are exported with Apple's encoder at the original's bitrate, cut to whole frames."""

from __future__ import annotations

import bisect
import functools
import itertools
import logging
import math
import os
import shutil
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from enum import StrEnum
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
    AVAssetReader,
    AVAssetReaderStatusCompleted,
    AVAssetReaderTrackOutput,
    AVAssetWriter,
    AVAssetWriterInput,
    AVAssetWriterStatusCompleted,
    AVFileTypeMPEG4,
    AVMediaTypeAudio,
    AVMediaTypeVideo,
    AVMetadataCommonKeyCreationDate,
    AVMutableAudioMix,
    AVMutableAudioMixInputParameters,
    AVMutableComposition,
    AVMutableVideoComposition,
    AVURLAsset,
)
from CoreMedia import (
    CMFormatDescriptionGetMediaSubType,
    CMSampleBufferCreateCopyWithNewTiming,
    CMSampleBufferGetDecodeTimeStamp,
    CMSampleBufferGetDuration,
    CMSampleBufferGetNumSamples,
    CMSampleBufferGetPresentationTimeStamp,
    CMTimeAdd,
    CMTimeGetSeconds,
    CMTimeMakeWithSeconds,
    CMTimeMaximum,
    CMTimeMinimum,
    CMTimeRangeFromTimeToTime,
    CMTimeRangeGetEnd,
    CMTimeRangeMake,
    CMTimeSubtract,
    kCMPersistentTrackID_Invalid,
    kCMTimeFlags_Valid,
    kCMTimeZero,
    kCMVideoCodecType_H264,
    kCMVideoCodecType_HEVC,
)
from Foundation import NSURL

from vaquero import scenes
from vaquero.convert import ConvertCancelled, ConvertError, How, NoRoom, Picture, convert
from vaquero.engine import VIDEO_EXTS, FaceMatcher, _free_name, space_reserve
from vaquero.video import (
    Frames,
    HardwareFrames,
    Landing,
    SoftwareFrames,
    Undecodable,
    media_start,
    open_asset,
    unplayable,
)

log = logging.getLogger("vaquero")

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
FADE_FPS = 12.0  # small gray pictures kept each second to find where one shot fades into the next
FADES = (5, 8, 12, 18, 24, 36)  # how long a fade can run, in those pictures
FADE_BATCH = 4096  # pictures looked at together
FADE_CHANGE = 12.0  # the pictures at its two ends differ by this much (0 to 255), as does each pixel looked at
FADE_ALIKE = 0.35  # and show different scenes: their correlation is under this
FADE_STEADY = 0.2  # the share of the new picture grows evenly, within this
FADE_TOGETHER = 0.3  # and over the whole picture at once, within this; a moving camera changes it bit by bit
FADE_STILL = 0.5  # the shots on either side change less than this share of what the fade does
FADE_OFF = 0.41  # and the three together stay under this
UNSEEN = 1.0  # seconds kept without a match before the model looks for a change of scene in them
BESIDE = 0.5  # and on either side of them, where a slow change can begin or end
FADE_FACE = 0.5  # seconds a face has to hold within a fade: two mixed pictures can pass for the person in a sample or two
WEAK = 0.1  # a face near a match may score this much under the threshold
WEAK_FLOOR = 0.25  # but no less than this: strangers reach it
SAME_PLACE = 0.3  # a followed face overlaps its box in the sample before by this much (intersection over union)
SAME_FACE = 0.5  # and is this similar to it
SCORE_SHARE = 0.5  # share of the progress bar the face passes take; the export takes the rest
SCENE_SHARE = 0.3  # share of the search's second part that looking for changes of scene takes, before the fine pass
FINE_SHARE = 0.9  # and that both take; what is left goes to the shots the fine pass adds
SCENE_BATCH = 1200.0  # seconds of pictures for the model held at once, some 60 MB
READ_SHARE = 0.6  # share of a look for changes of scene that reading the pictures takes, the model the rest
JOIN_SHARE = 0.1  # share of the export its last steps, the sound and the join, take
STALL_SECONDS = 60.0  # an export whose progress and file both stay still this long is restarted
EXPORT_TRIES = 4
LANES = 3  # parts of a video searched, and stretches encoded, side by side; more only compete for the same processors
MIN_PART = 10.0  # seconds; a shorter part costs more to open than it saves
ENDED_EARLY = 0.9  # decoding that stops before this share of the container's length is reported
PARTIAL = ".vaquero-trim.partial"  # the export's working folder, in the destination
COPY_PARTIAL = ".vaquero-copy.partial"  # beside it, for the copy of a video AVFoundation cannot read
COPY_SHARE = 0.2  # share of the progress bar making that copy takes


class Format(StrEnum):
    HEVC = "hevc"
    H264 = "h264"


class Search(StrEnum):
    FAST = "fast"
    STANDARD = "standard"
    THOROUGH = "thorough"


PRESETS = {Format.HEVC: AVAssetExportPresetHEVCHighestQuality, Format.H264: AVAssetExportPresetHighestQuality}
INSIDE = 1e-3  # seconds a stretch's ends are moved in to find its first and last frame, against rounding
KEYFRAME_ROOM = 1.0  # seconds of the original's bitrate a stretch gets on top of its length: it opens with a whole picture
H264_ROOM = 2.0  # H.264 takes about this many times the bits newer formats do for the same picture
CODECS = {Format.HEVC: kCMVideoCodecType_HEVC, Format.H264: kCMVideoCodecType_H264}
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
    return path.suffix.lower() in VIDEO_EXTS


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


def _fade(p: np.ndarray, i: int, j: int) -> float | None:
    """How far the pictures from i to j are from one shot fading into another, or None when they do not."""
    d = p[j] - p[i]
    size = np.abs(d)
    big = size >= FADE_CHANGE
    if big.mean() < 0.25:
        return None
    around = (p[max(0, i - 6)] - p[i], p[min(len(p) - 1, j + 6)] - p[j])
    still = max(float(np.median(np.abs(a)[big] / size[big])) for a in around)
    if still >= FADE_STILL:
        return None
    shares = (p[i + 1 : j, big] - p[i, big]) / d[big]  # of the new picture, in each pixel
    share = np.median(shares, axis=1)
    steady = float(np.abs(share - np.arange(1, j - i) / (j - i)).max())
    if steady >= FADE_STEADY:
        return None
    together = float(np.median(np.abs(shares - share[:, None]), axis=1).max())
    off = together + steady / 2 + 0.3 * still
    return off if together < FADE_TOGETHER and off < FADE_OFF else None


def find_fades(pictures: list[tuple[float, np.ndarray]], cuts: list[float]) -> list[tuple[float, float]]:
    """Where one shot fades into the next, or to or from black, as (start, end), from small gray pictures FADE_FPS
    apart."""
    found: list[tuple[float, float, float]] = []
    for k in range(0, len(pictures), FADE_BATCH):  # hours of them as floating point would take gigabytes
        found += _fades(pictures[max(0, k - FADES[-1] - 12) : k + FADE_BATCH], cuts)
    out: list[tuple[float, float]] = []
    for _, start, stop in sorted(found):
        if all(stop <= a or start >= b for a, b in out):
            out.append((start, stop))
    return sorted(out)


def _fades(pictures: list[tuple[float, np.ndarray]], cuts: list[float]) -> list[tuple[float, float, float]]:
    """Every pair of pictures one shot could have faded into another between: how far off it is, start and end."""
    if len(pictures) <= FADES[0]:
        return []
    times = np.array([t for t, _ in pictures])
    p = np.stack([x for _, x in pictures]).reshape(len(pictures), -1).astype(np.float32)
    relief = p - p.mean(axis=1, keepdims=True)
    size = np.linalg.norm(relief, axis=1, keepdims=True)
    plain = size[:, 0] < 3.0 * math.sqrt(p.shape[1])
    relief /= size + 30.0  # a black picture is like no other
    shot = np.searchsorted(np.array(cuts), times + 1e-3)
    found: list[tuple[float, float, float]] = []
    for n in FADES:
        if n >= len(p):
            break
        alike = np.einsum("ij,ij->i", relief[:-n], relief[n:])
        alike[plain[:-n] & plain[n:]] = 1.0  # nothing in either to tell them apart by: only the light changed
        close = times[n:] - times[:-n] <= 1.5 * n / FADE_FPS  # no gap in the video in between
        for i in np.flatnonzero((alike < FADE_ALIKE) & (shot[:-n] == shot[n:]) & close):
            if np.abs(p[i + n] - p[i]).mean() >= FADE_CHANGE and (off := _fade(p, int(i), int(i + n))) is not None:
                found.append((off, float(times[i]), float(times[i + n])))
    return found


def split_fades(hits: list[float], fades: list[tuple[float, float]]) -> tuple[list[float], list[float]]:
    """The hits in the shots, and those within a fade."""
    within = {t for t in hits if any(a <= t + 1e-3 < b for a, b in fades)}
    return [t for t in hits if t not in within], sorted(within)


def unseen(kept: list[tuple[float, float]], hits: list[float], step: float) -> list[tuple[float, float]]:
    """The parts of kept stretches without a match: over UNSEEN at either end, and over a step or so between two."""
    hits = sorted(hits)
    out: list[tuple[float, float]] = []
    for a, b in kept:
        inside = hits[bisect.bisect_left(hits, a) : bisect.bisect_right(hits, b)]
        if not inside:
            continue
        out += [(x, y) for x, y in ((a, inside[0]), (inside[-1], b)) if y - x > UNSEEN]
        out += [(x, y) for x, y in zip(inside, inside[1:]) if y - x > max(UNSEEN, 1.5 * step)]
    return sorted(out)


def find_scenes(
    pictures: list[tuple[float, np.ndarray]], changes: list[tuple[float, float]], where: list[tuple[float, float]],
    known: list[float], tick: Callable[[], None] = lambda: None,
) -> tuple[list[float], list[tuple[float, float]]]:
    """The cuts, and the slower changes of scene as (start, end), that the model finds in where and that are not
    known: from its pictures of the video and each frame's difference from the one before."""
    cuts: list[float] = []
    slow: list[tuple[float, float]] = []
    step = 1 / scenes.FPS
    times = [t for t, _ in pictures]
    asked = [(a, b) for a, b in where if times and a <= times[-1] and b >= times[0]]
    if not asked:
        return cuts, slow
    start = bisect.bisect_left(times, min(a for a, _ in asked) - BESIDE)
    stop = bisect.bisect_right(times, max(b for _, b in asked) + BESIDE)
    for first, last in scenes.find_changes([p for _, p in pictures], start, stop, tick):
        begins = times[first]
        ends = times[last + 1] if last + 1 < len(times) else times[last] + step
        if not any(begins <= b + step and ends >= a - step for a, b in asked):
            continue
        if any(begins - step <= t <= ends + step for t in known):
            continue
        near = [(change, t) for t, change in changes if begins - step <= t <= ends + step]
        if last - first < 2 and near and max(near)[0] > CUT_ALONE * float(np.median([c for c, _ in near])):
            cuts.append(max(near)[1])
        else:
            slow.append((begins, ends))
    return cuts, slow


def over_fades(kept: list[tuple[float, float]], fades: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """kept with the fades between two shots that are both kept."""
    out = list(kept)
    for start, stop in fades:
        before = any(a < start and b >= start - 2 * CUT_SLACK for a, b in kept)
        after = any(b > stop and a <= stop + 2 * CUT_SLACK for a, b in kept)
        if before and after:
            out.append((start - 2 * CUT_SLACK, stop + 2 * CUT_SLACK))
    return _joined(out) if len(out) > len(kept) else kept


def _joined(kept: list[tuple[float, float]], gap: float = 0.0) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for a, b in sorted(kept):
        if out and a - out[-1][1] <= gap:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _thumbnail(small: np.ndarray) -> np.ndarray:
    return cv2.resize(small, (64, 36), interpolation=cv2.INTER_AREA).astype(np.int16)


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
    return _joined(out, 2 * CUT_SLACK + 1e-6)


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


class Sampled(NamedTuple):
    last: float  # the time of the last frame decoded
    checked: int  # frames handed to check
    ended: bool  # the video ran out before the range did
    late: bool = False  # the seek to the range's start missed frames
    changes: list[tuple[float, float]] = []  # each frame's time and difference from the one before, when asked for
    pictures: list[tuple[float, np.ndarray]] = []  # and small gray pictures, FADE_FPS a second


def _sample(
    video: Frames, start: float, end: float, fps: float, check: Callable[[float, Any], None],
    cancelled: Cancelled, watch: bool = False,
) -> Sampled:
    """Decode start..end in order and hand check every frame that falls on the fps grid; with watch, note how much
    every frame differs from the one before and keep small pictures. Sequential decoding: seeking per sample would decode from the keyframe
    before each one, seconds of frames apart."""
    # every range seeks, from 0 too: the one before it left the decoder elsewhere
    landing = video.seek(start)
    grabbed, late = landing is not Landing.END, landing is Landing.LATE
    step = 1 / fps
    due = last = start
    checked = 0
    changes: list[tuple[float, float]] = []
    pictures: list[tuple[float, np.ndarray]] = []
    before = None
    if not grabbed:
        return Sampled(last, checked, True)
    while not cancelled():
        if grabbed:  # the seek's frame comes first
            grabbed = False
        elif not video.grab():
            return Sampled(last, checked, True, late, changes, pictures)
        t = video.time
        if t > end:
            if before is not None:  # the next range's first frame, which has none before it there
                small = video.small()
                if small is not None:
                    changes.append((t, float(np.abs(_thumbnail(small) - before).mean())))
            return Sampled(last, checked, False, late, changes, pictures)
        if t + 1e-3 < start:  # a seek lands at or before its target
            continue
        last = t
        sample = t + 1e-3 >= due
        if not sample and not watch:
            continue
        if watch and (small := video.small()) is not None:
            now = _thumbnail(small)
            if before is not None:
                changes.append((t, float(np.abs(now - before).mean())))
            before = now
            if not pictures or t - pictures[-1][0] >= 1 / FADE_FPS - 5e-3:
                pictures.append((t, now.reshape(18, 2, 32, 2, 3).mean(axis=(1, 3, 4)).astype(np.uint8)))
        if not sample:
            continue
        if (frame := video.frame()) is not None:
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
    cancelled: Cancelled, progress: Progress, decoder: Callable[[Path], Frames], watch: bool = False,
) -> list[Sampled]:
    """_sample over each range, LANES at a time, each lane with a decoder of its own; check is called from the lanes'
    threads. progress gets the share of the ranges covered, from the calling thread."""
    results: list[Sampled | None] = [None] * len(ranges)
    at = [a for a, _ in ranges]
    todo = iter(range(len(ranges)))
    lock, stop = threading.Lock(), threading.Event()

    def lane() -> None:
        video = decoder(path)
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
                results[i] = _sample(video, a, b, fps, seen, lambda: stop.is_set() or cancelled(), watch)
                at[i] = b
        finally:
            video.close()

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
    progress: Progress, decoder: Callable[[Path], Frames],
) -> tuple[list[float], float, int, list[float], list[tuple[float, float]]]:
    """Check the whole video at fps: the times that match, the time of its last frame, how many frames were checked,
    the times the camera cuts, and where one shot fades into the next."""

    def attempt(parts: list[tuple[float, float]]) -> tuple[list[float], list[Sampled]]:
        hits: list[float] = []

        def check(t: float, frame) -> None:
            if matches(t, frame):
                hits.append(t)

        return hits, _sample_all(path, length, parts, fps, check, cancelled, progress, decoder, watch=True)

    parts = _parts(length, fps)
    hits, got = attempt(parts)
    if len(parts) > 1 and (any(s.late for s in got) or any(s.ended for s in got[:-1]) or not got[-1].checked):
        # variable frame rate, damaged, or shorter than its container says: seeks in it miss frames or land past the
        # end, and only decoding from the start sees what is there
        hits, got = attempt([(0.0, math.inf)])
    cuts = find_cuts(sorted({c for s in got for c in s.changes}))
    fades = find_fades([p for s in got for p in s.pictures], cuts)
    return hits, got[-1].last, sum(s.checked for s in got), cuts, fades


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
    shown = 0.0

    def report(f: float) -> None:  # a second attempt, or a pass that starts over, never takes the bar back
        nonlocal shown
        shown = max(shown, f)
        progress(shown)

    def search(decoder: Callable[[Path], Frames]) -> Found:
        return _find(matcher, path, threshold, report, cancelled, coarse_fps, margin, whole_shot, between, decoder)

    try:
        return search(HardwareFrames)
    except Undecodable as e:
        log.info("%s: searching without hardware decoding (%s)", path.name, e)
        return search(SoftwareFrames)


def _find(
    matcher: FaceMatcher, path: Path, threshold: float, report: Progress, cancelled: Cancelled, coarse_fps: float,
    margin: float, whole_shot: float, between: bool, decoder: Callable[[Path], Frames],
) -> Found:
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
    seen: dict[float, list[Look]] = {}

    def matches(t: float, frame) -> bool:
        seen[t] = _looks(matcher, frame)
        return any(f.score >= threshold for f in seen[t])

    hits, last, checked, cuts, fades = _sweep(
        path, estimate, FINE_FPS if short else coarse_fps, matches, cancelled, lambda f: report(base * f), decoder
    )
    if not checked:
        raise OSError(f"no frame of {path.name} could be decoded")
    length = last + 1 / fps
    # a fade is a shot of its own: a face that shows through it says nothing of the shot it came from
    cuts = sorted({*cuts, *(t for fade in fades for t in fade)})

    def closely(
        ranges: list[tuple[float, float]], fps: float, look: Callable[[float, Any], None], upto: float,
        watch: bool = False,
    ) -> list[Sampled]:
        """_sample_all over ranges, taking the progress to upto."""
        begun = shown[0]

        def tick(f: float) -> None:
            shown[0] = max(shown[0], begun + (upto - begun) * f)
            report(shown[0])

        got = _sample_all(path, estimate, ranges, fps, look, cancelled, tick, decoder, watch)
        missed = [r for r, s in zip(ranges, got) if s.late or (s.ended and not s.checked)]
        if missed:  # their seeks skipped frames: read through from the start, looking only there

            def there(t: float, frame) -> None:
                if any(a <= t <= b for a, b in missed):
                    look(t, frame)

            got += _sample_all(
                path, estimate, [(0.0, max(b for _, b in missed))], fps, there, cancelled, tick, decoder, watch
            )
        return got

    shown = [base]
    examined: list[tuple[float, float]] = []

    def shots_of(hits: list[float], step: float, upto: float) -> list[tuple[float, float]]:
        """The stretches around hits, once the model has looked for changes of scene where they show no match."""
        nonlocal cuts, fades
        kept = stretches(split_fades(hits, fades)[0], 1 / FINE_FPS, length, margin, cuts)
        where = [r for r in unseen(kept, hits, step) if not any(a <= r[0] and r[1] <= b for a, b in examined)]
        if not where:
            return kept
        ranges = _joined([(max(0.0, a - scenes.CONTEXT), min(length, b + scenes.CONTEXT)) for a, b in where])
        total, done, begun = sum(b - a for a, b in ranges), 0.0, shown[0]
        while ranges:
            size = max(1, bisect.bisect_right(list(itertools.accumulate(b - a for a, b in ranges)), SCENE_BATCH))
            batch, ranges = ranges[:size], ranges[size:]
            share = (upto - begun) * sum(b - a for a, b in batch) / total
            pictures: dict[float, np.ndarray] = {}
            got = closely(
                batch, scenes.FPS, lambda t, frame: pictures.__setitem__(t, scenes.picture(frame)),
                begun + done + share * READ_SHARE, watch=True,
            )
            changes = sorted({c for s in got for c in s.changes})
            times = sorted(pictures)
            for k, (a, b) in enumerate(batch, 1):

                def tick() -> None:
                    if cancelled():
                        raise TrimCancelled

                tick()
                sharp, slow = find_scenes(
                    [(t, pictures[t]) for t in times[bisect.bisect_left(times, a) : bisect.bisect_right(times, b)]],
                    changes[bisect.bisect_left(changes, (a,)) : bisect.bisect_right(changes, (b, math.inf))],
                    where, cuts, tick,
                )
                fades = sorted([*fades, *slow])
                cuts = sorted({*cuts, *sharp, *(t for fade in slow for t in fade)})
                shown[0] = max(shown[0], begun + done + share * (READ_SHARE + (1 - READ_SHARE) * k / len(batch)))
                report(shown[0])
            done += share
        examined.extend(where)
        return stretches(split_fades(hits, fades)[0], 1 / FINE_FPS, length, margin, cuts)

    if not short and hits:
        # the person's first frame lies within one coarse step before a hit
        step = 1 / coarse_fps
        coarse, hits = hits, []
        if whole_shot:  # a shot with a hit is settled: only what lies around it is left to check
            hits = coarse
            settled = shots_of(coarse, step, base + (SCORE_SHARE - base) * SCENE_SHARE)
            within = split_fades(coarse, fades)[1]
            ranges = _joined(
                gaps(settled, length, max(step, NEAR), BETWEEN * between) + windows(within, length, max(step, NEAR))
            )
        elif margin and step - 2 * (margin + PAD) < JOIN_GAP:
            # between two hits a step apart in one shot, the margin and JOIN_GAP close all but rare sub-second flicker
            ranges, hits = edges(coarse, length, max(step, NEAR), 1.5 * step, cuts)
        else:
            ranges = windows(coarse, length, max(step, NEAR))

        def check(t: float, frame) -> None:
            if matches(t, frame):
                hits.append(t)

        closely(ranges, FINE_FPS, check, base + (SCORE_SHARE - base) * FINE_SHARE)
    spacing = 1 / FINE_FPS if short else 1 / coarse_fps
    if hits:
        shots_of(hits, spacing, SCORE_SHARE)  # for its cuts: a turned face is not followed across one
        hits = hits + turned(seen, threshold, cuts)
    # a face within a fade keeps only the time it holds there: the rest shows the shot it came from
    kept = shots_of(hits, spacing, SCORE_SHARE)
    within = split_fades(hits, fades)[1]
    if whole_shot:
        kept = bridge(kept, seen, cuts, between)
    kept = over_fades(kept, fades)
    held = [
        (a, b) for a, b in stretches(within, 1 / FINE_FPS, length, 0.0, cuts)
        if (inside := [t for t in within if a - 2 * CUT_SLACK <= t <= b]) and inside[-1] - inside[0] >= FADE_FACE - 0.05
    ]
    return Found(_joined(kept + held, 2 * CUT_SLACK + 1e-6) if held else kept, length, estimate)


def _insert(track, span, source, at) -> None:
    ok, err = track.insertTimeRange_ofTrack_atTime_error_(span, source, at, None)
    if not ok:
        raise OSError(f"cannot cut the video: {err.localizedDescription() if err else 'unknown error'}")


def _whole_frames(track, stretch: tuple[float, float]):
    """The time range, on the asset's timeline, of the frames of track on screen during stretch. A part that starts or
    ends inside a frame leaves a sliver of it, which plays as a hitch."""
    offset, (a, b) = media_start(track), stretch
    inside = min(INSIDE, (b - a) / 2)
    start, end = (CMTimeMakeWithSeconds(t + offset, 6000) for t in (a + inside, b - inside))
    if track.canProvideSampleCursors():
        first, _ = _frame_at(track, start)
        last, length = _frame_at(track, end)
        start, end = first, CMTimeAdd(last, length)
    whole = track.timeRange()  # an edit can open or close inside a frame
    start = CMTimeMaximum(start, whole.start)
    return CMTimeRangeFromTimeToTime(start, CMTimeMaximum(start, CMTimeMinimum(end, CMTimeRangeGetEnd(whole))))


def _frame_at(track, at):
    """When the frame on screen at a time on the asset's timeline starts there, and how long it lasts."""
    media = track.samplePresentationTimeForTrackTime_(at)
    if not media.flags & kCMTimeFlags_Valid:  # a gap in the video, with no frame to find
        return at, kCMTimeZero
    frame = track.makeSampleCursorWithPresentationTimeStamp_(media)
    return CMTimeAdd(frame.presentationTimeStamp(), CMTimeSubtract(at, media)), frame.currentSampleDuration()


def _picture(asset, span):
    """One time range of the asset's video. Subtitle and data tracks do not survive an MP4 export."""
    source, *_ = asset.tracksWithMediaType_(AVMediaTypeVideo)
    comp = AVMutableComposition.composition()
    track = comp.addMutableTrackWithMediaType_preferredTrackID_(AVMediaTypeVideo, kCMPersistentTrackID_Invalid)
    track.setPreferredTransform_(source.preferredTransform())  # portrait phone videos stay upright
    _insert(track, span, source, kCMTimeZero)
    return comp


def _is(track, fmt: Format) -> bool:
    return any(CMFormatDescriptionGetMediaSubType(d) == CODECS[fmt] for d in track.formatDescriptions())


def _drawn(comp):
    """The video of comp drawn frame by frame, which makes the export encode it: a video already in the chosen format
    is copied as it is, with the hidden frames from the last keyframe before each cut."""
    drawn = AVMutableVideoComposition.videoCompositionWithPropertiesOfAsset_(comp)
    (track,) = comp.tracksWithMediaType_(AVMediaTypeVideo)
    size, turn = track.naturalSize(), track.preferredTransform()
    if abs(turn.b) > abs(turn.a):  # the picture is turned upright, but not the canvas
        drawn.setRenderSize_((size.height, size.width))
    return drawn


def _most_bytes(track, seconds: float, fmt: Format, bitrate: int = 0) -> int:
    """The size that keeps a stretch of track to about bitrate, its own average by default, 0 when that is unknown."""
    room = H264_ROOM if fmt is Format.H264 and not _is(track, Format.H264) else 1.0
    return int((bitrate or track.estimatedDataRate()) / 8 * room * (seconds + KEYFRAME_ROOM))


def _sound(asset, spans: list, lengths: list):
    """The asset's sound from the start of each time range, for as long as its encoded picture runs, back to back; None
    when there is none there."""
    sources = asset.tracksWithMediaType_(AVMediaTypeAudio)
    if not sources:
        return None
    comp = AVMutableComposition.composition()
    track = comp.addMutableTrackWithMediaType_preferredTrackID_(AVMediaTypeAudio, kCMPersistentTrackID_Invalid)
    at = kCMTimeZero
    for span, length in zip(spans, lengths, strict=True):
        _insert(track, CMTimeRangeMake(span.start, length), sources[0], at)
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
    mix=None, drawn=None, most_bytes: int = 0,
) -> None:
    """Export comp, a part of the video name, to out, starting again when macOS stalls. most_bytes is about
    the size it is held to; 0 leaves it to the preset."""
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
        if drawn is not None:
            session.setVideoComposition_(drawn)
        if most_bytes:
            session.setFileLengthLimit_(most_bytes)
        out.unlink(missing_ok=True)
        try:
            return _await(session, progress, cancelled, out)
        except ExportStalled as e:
            if attempt == EXPORT_TRIES or cancelled():
                raise
            log.warning("trim export of %s: %s; starting it again (try %d of %d)", name, e, attempt + 1, EXPORT_TRIES)


def _failed(doing: str, source) -> OSError:
    err = source.error()
    return OSError(f"{doing}: {err.localizedDescription() if err else 'unknown error'}")


def _samples(piece: Path):
    """The encoded frames of piece as stored, in decode order: each with when it is shown and decoded, and how long it
    lasts."""
    track = _track(piece, AVMediaTypeVideo)
    reader, _ = AVAssetReader.alloc().initWithAsset_error_(track.asset(), None)
    if reader is None:
        raise OSError(f"cannot read {piece.name} back")
    output = AVAssetReaderTrackOutput.alloc().initWithTrack_outputSettings_(track, None)
    reader.addOutput_(output)
    if not reader.startReading():
        raise _failed(f"cannot read {piece.name} back", reader)
    while (sample := output.copyNextSampleBuffer()) is not None:
        if CMSampleBufferGetNumSamples(sample):
            shown, decoded = CMSampleBufferGetPresentationTimeStamp(sample), CMSampleBufferGetDecodeTimeStamp(sample)
            if not decoded.flags & kCMTimeFlags_Valid:  # the same time, with no frames out of order
                decoded = shown
            yield sample, shown, decoded, CMSampleBufferGetDuration(sample)
    if reader.status() != AVAssetReaderStatusCompleted:
        raise _failed(f"cannot read {piece.name} back", reader)


def _delay(piece: Path):
    """How long before its first frame is shown piece starts decoding: pieces of one video can differ."""
    with objc.autorelease_pool():
        for _, shown, decoded, _ in _samples(piece):
            return CMTimeSubtract(shown, decoded)
    raise OSError(f"{piece.name} was encoded without a frame")


def _chain(pieces: list[Path], out: Path, progress: Progress, cancelled: Cancelled) -> list:
    """Write the encoded pieces back to back to out, unchanged, and return how long each runs. A composition can leave
    an edit at each join instead, and VLC shows no picture from the second edit on."""
    first = _track(pieces[0], AVMediaTypeVideo)
    delays = [_delay(p) for p in pieces]
    # every piece decodes as early as the one that needs it most, or decode times would go back at a join
    delay = functools.reduce(CMTimeMaximum, delays)
    writer, err = AVAssetWriter.alloc().initWithURL_fileType_error_(NSURL.fileURLWithPath_(str(out)), AVFileTypeMPEG4, None)
    if writer is None:
        raise OSError(f"cannot join the video: {err.localizedDescription() if err else 'unknown error'}")
    sink = AVAssetWriterInput.alloc().initWithMediaType_outputSettings_sourceFormatHint_(
        AVMediaTypeVideo, None, first.formatDescriptions()[0]
    )
    sink.setMediaTimeScale_(first.naturalTimeScale())
    writer.setMovieTimeScale_(first.naturalTimeScale())
    writer.addInput_(sink)
    if not writer.startWriting():
        raise _failed("cannot join the video", writer)
    writer.startSessionAtSourceTime_(delay)
    lengths: list = []
    at = delay  # where the next piece starts, late enough that no frame is decoded before 0
    try:
        for i, piece in enumerate(pieces):
            with objc.autorelease_pool():
                opens = end = None
                for sample, shown, decoded, length in _samples(piece):
                    if opens is None:  # a piece's first frame can come after 0, which its track hides
                        opens = end = shown
                        shift = CMTimeSubtract(at, opens)
                        early = CMTimeSubtract(shift, CMTimeSubtract(delay, delays[i]))
                    timing = (length, CMTimeAdd(shown, shift), CMTimeAdd(decoded, early))
                    status, moved = CMSampleBufferCreateCopyWithNewTiming(None, sample, 1, (timing,), None)
                    if status:
                        raise OSError(f"cannot join the video: error {status}")
                    _until(sink.isReadyForMoreMediaData, cancelled, out)
                    if not sink.appendSampleBuffer_(moved):
                        raise _failed("cannot join the video", writer)
                    end = CMTimeMaximum(end, CMTimeAdd(shown, length))
            lengths.append(CMTimeSubtract(end, opens))
            at = CMTimeAdd(at, lengths[-1])
            progress((i + 1) / len(pieces))
        sink.markAsFinished()
        writer.endSessionAtSourceTime_(at)
        finished = threading.Event()
        writer.finishWritingWithCompletionHandler_(finished.set)
        _until(finished.is_set, cancelled, out)
        if writer.status() != AVAssetWriterStatusCompleted:
            raise _failed("cannot join the video", writer)
    except BaseException:
        writer.cancelWriting()
        raise
    return lengths


def _until(ready: Callable[[], bool], cancelled: Cancelled, out: Path, stall: float = STALL_SECONDS) -> None:
    """Wait for the writer of out to be ready, for as long as out grows: a slow share can take minutes."""
    size, moved = -1, time.monotonic()
    while not ready():
        if cancelled():
            raise TrimCancelled
        if (grown := _size(out)) != size:
            size, moved = grown, time.monotonic()
        elif time.monotonic() - moved > stall:
            raise OSError("joining the video stopped moving")
        time.sleep(0.005)


def _join(picture: Path, sound: Path | None):
    """The joined picture over the sound."""
    comp = AVMutableComposition.composition()
    for path, media in ((picture, AVMediaTypeVideo), (sound, AVMediaTypeAudio)):
        if path is not None:
            source = _track(path, media)
            track = comp.addMutableTrackWithMediaType_preferredTrackID_(media, kCMPersistentTrackID_Invalid)
            _insert(track, source.timeRange(), source, kCMTimeZero)
    return comp


def _track(path: Path, media: str):
    tracks = open_asset(path).tracksWithMediaType_(media)
    if not tracks:
        raise OSError(f"{path.name} was encoded without a track")
    return tracks[0]


def _write(
    src: Path, keep: list[tuple[float, float]], work: Path, progress: Progress, cancelled: Cancelled, fmt: Format,
    original: Path, bitrate: int,
) -> Path:
    """Encode each stretch of src on its own, then the sound in one go, and join them without encoding again. macOS
    stalls a HEVC export of many cuts at random, and nearly every long one."""
    asset = open_asset(src)
    videos = asset.tracksWithMediaType_(AVMediaTypeVideo)
    if not videos:
        raise OSError(f"no video track in {src.name}")
    # past the last frame there is nothing to encode
    last = CMTimeGetSeconds(CMTimeRangeGetEnd(videos[0].timeRange())) - media_start(videos[0])
    keep = [(a, min(b, last)) for a, b in keep if a < last]
    if not keep:
        raise OSError(f"nothing of {src.name} is left to keep")
    spans = [_whole_frames(videos[0], k) for k in keep]
    pieces = [work / f"{i}.mp4" for i in range(len(keep))]
    done = [0.0] * len(keep)
    stop = threading.Event()

    def encode(i: int) -> None:
        with objc.autorelease_pool():
            comp = _picture(open_asset(src), spans[i])
            _encode(
                src.name, comp, PRESETS[fmt], pieces[i], lambda f: done.__setitem__(i, f),
                lambda: stop.is_set() or cancelled(), drawn=_drawn(comp) if _is(videos[0], fmt) else None,
                most_bytes=_most_bytes(videos[0], CMTimeGetSeconds(spans[i].duration), fmt, bitrate),
            )
            done[i] = 1.0

    total = sum(b - a for a, b in keep) or 1.0
    with ThreadPoolExecutor(LANES, thread_name_prefix="trim") as pool:
        _finish([pool.submit(encode, i) for i in range(len(keep))], stop, lambda: progress(
            (1 - JOIN_SHARE) * sum(f * (b - a) for f, (a, b) in zip(done, keep)) / total
        ))

    def joining(part: int) -> Progress:
        return lambda f: progress(1 - JOIN_SHARE + JOIN_SHARE * (part + f) / 3)

    picture = work / "picture.mp4"
    lengths = _chain(pieces, picture, joining(0), cancelled)
    for piece in pieces:  # or the working folder would hold the video three times
        piece.unlink()
    # the encoder can round a piece's length; the sound follows the pieces
    heard, sound = _sound(asset, spans, lengths), None
    if heard is not None:
        sound = work / "sound.mp4"
        _encode(src.name, heard, PRESETS[fmt], sound, joining(1), cancelled, mix=_audio_mix(heard))
    out = work / "joined.mp4"
    _encode(
        src.name, _join(picture, sound), AVAssetExportPresetPassthrough, out, joining(2), cancelled,
        _metadata(open_asset(original)) or _metadata(asset),
    )
    return out


def export(
    src: Path, keep: list[tuple[float, float]], dst: Path, progress: Progress, cancelled: Cancelled,
    fmt: Format = Format.HEVC, original: Path | None = None, bitrate: int = 0,
) -> Path:
    """Write the kept stretches of src, back to back, to dst with its audio, metadata and dates; the file appears
    only when complete, numbered if dst was taken meanwhile. Returns where it went. When src is a copy made to be
    read, the metadata, dates and bitrate are those of the original."""
    original = original or src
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
            made = _write(
                src, keep, work, lambda f: progress(SCORE_SHARE + (1 - SCORE_SHARE) * f), cancelled, fmt, original, bitrate
            )
        if dst.exists():  # something took the name while the export ran
            dst = _free_name(dst)
        os.replace(made, dst)
    finally:
        shutil.rmtree(work, ignore_errors=True)  # what a dropped share keeps, the next trim there removes
    try:
        st = original.stat()
        os.utime(dst, (st.st_atime, st.st_mtime))
    except OSError as e:  # the video is written; only its dates are off
        log.warning("%s keeps today's date: %s", dst.name, e)
    progress(1.0)
    return dst


def _playable(src: Path, why: str, work: Path, progress: Progress, cancelled: Cancelled) -> tuple[Path, Picture]:
    """A copy of src in work that AVFoundation can read, encoded only when the picture cannot be copied as it is."""
    log.info("%s: macOS cannot read it (%s), making a temporary copy", src.name, why)
    copy, spare, began = work / f"{src.stem}.mp4", space_reserve(work), time.monotonic()
    shown = 0.0

    def report(f: float) -> None:  # encoding after a copy that failed never takes the bar back
        nonlocal shown
        shown = max(shown, f)
        progress(shown)

    for how in How:
        copy.unlink(missing_ok=True)
        try:
            picture = convert(src, copy, how, report, cancelled, spare)
            why = unplayable(copy)
        except ConvertCancelled:
            raise TrimCancelled from None
        except NoRoom:
            raise
        except ConvertError as e:
            why = str(e)
        if not why:
            log.info("%s: temporary copy %s in %.0f s", src.name, {How.COPY: "made", How.ENCODE: "encoded"}[how],
                     time.monotonic() - began)
            return copy, picture
        log.debug("%s: %s failed (%s)", src.name, how, why)
    raise OSError(f"{src.name} cannot be read: {why}")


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
    work = folder / COPY_PARTIAL
    shutil.rmtree(work, ignore_errors=True)  # left by a force quit
    source, original = src, Picture(0, 0.0)
    try:
        if why := unplayable(src):
            work.mkdir()
            whole = progress
            source, original = _playable(src, why, work, lambda f: whole(COPY_SHARE * f), cancelled)
            progress = lambda f: whole(COPY_SHARE + (1 - COPY_SHARE) * f)  # noqa: E731
        found = find_person(
            matcher, source, threshold, progress, cancelled, COARSE_FPS[options.search], options.margin,
            options.whole_shot, options.between,
        )
        estimate = max(found.estimate, original.length)
        if found.length < ENDED_EARLY * estimate:
            log.warning(
                "%s could be read only to %.0f s of its %.0f s; the rest is left out", src.name, found.length,
                estimate, extra={"link": src, "link_text": src.name},
            )
        if not found.stretches:
            return None
        dst = trimmed_name(src, person, options.folder)
        dst = export(source, found.stretches, dst, progress, cancelled, options.format, src, original.bitrate)
        return dst, found.stretches
    finally:
        shutil.rmtree(work, ignore_errors=True)
