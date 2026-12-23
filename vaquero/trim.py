"""Trim a video to the stretches where the reference person is on screen.

A coarse pass scores frames spread through the whole video, a fine pass six a second where the person enters or
leaves, and the kept stretches are exported with Apple's encoder at its highest quality, cut to within a frame."""

from __future__ import annotations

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
JOIN_GAP = 1.0  # with a margin, stretches this close after it are joined: a cut under a second reads as a glitch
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


def stretches(hits: list[float], step: float, end: float, margin: float = 0.0) -> list[tuple[float, float]]:
    """Join sample times that matched, no more than two samples apart, into (start, end) stretches: each runs from
    its first hit to one sample past its last, widened by PAD and margin, kept within 0 and end; stretches the
    widening makes touch are joined, and with a margin those left within JOIN_GAP."""
    runs: list[list[float]] = []
    for t in sorted(hits):
        if runs and t - runs[-1][1] <= 2 * step + 1e-6:
            runs[-1][1] = t
        else:
            runs.append([t, t])
    gap = JOIN_GAP if margin else 0.0
    out: list[list[float]] = []
    for a, b in runs:
        a, b = max(0.0, a - PAD - margin), min(end, b + step + PAD + margin)
        if out and a <= out[-1][1] + gap:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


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


def _matches(matcher: FaceMatcher, frame, threshold: float) -> bool:
    if matcher.centroid is None:
        raise RuntimeError("load_references must run before trimming")
    return any(float(e @ matcher.centroid) >= threshold for _, e in matcher.embeddings(frame))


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


def _sample(
    cap: cv2.VideoCapture, start: float, end: float, fps: float, check: Callable[[float, Any], None],
    cancelled: Cancelled,
) -> Sampled:
    """Decode start..end in order and hand check every frame that falls on the fps grid. Sequential decoding: seeking
    per sample would decode from the keyframe before each one, seconds of frames apart."""
    # every range seeks, from 0 too: the one before it left the decoder elsewhere
    landing = _seek(cap, start)
    grabbed, late = landing is not Landing.END, landing is Landing.LATE
    step = 1 / fps
    due = last = start
    checked = 0
    if not grabbed:
        return Sampled(last, checked, True)
    while not cancelled():
        if grabbed:  # the seek's frame comes first
            grabbed = False
        elif not cap.grab():
            return Sampled(last, checked, True, late)
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if t > end:
            return Sampled(last, checked, False, late)
        if t + 1e-3 < start:  # a seek lands at or before its target
            continue
        last = t
        if t + 1e-3 < due:
            continue
        ok, frame = cap.retrieve()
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
    cancelled: Cancelled, progress: Progress,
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
                results[i] = _sample(cap, a, b, fps, seen, lambda: stop.is_set() or cancelled())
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
    return [(a, b - 2e-3) for a, b in zip(cuts, cuts[1:])] + [(cuts[-1], math.inf)]


def _sweep(
    path: Path, length: float, fps: float, matches: Callable[[Any], bool], cancelled: Cancelled, progress: Progress,
) -> tuple[list[float], float, int]:
    """Check the whole video at fps: the times that match, the time of its last frame, and how many frames were
    checked."""

    def attempt(parts: list[tuple[float, float]]) -> tuple[list[float], list[Sampled]]:
        hits: list[float] = []

        def check(t: float, frame) -> None:
            if matches(frame):
                hits.append(t)

        return hits, _sample_all(path, length, parts, fps, check, cancelled, progress)

    parts = _parts(length, fps)
    hits, got = attempt(parts)
    if len(parts) > 1 and (any(s.late for s in got) or any(s.ended for s in got[:-1]) or not got[-1].checked):
        # variable frame rate, damaged, or shorter than its container says: seeks in it miss frames or land past the
        # end, and only decoding from the start sees what is there
        hits, got = attempt([(0.0, math.inf)])
    return hits, got[-1].last, sum(s.checked for s in got)


@dataclass(frozen=True)
class Found:
    stretches: list[tuple[float, float]]
    length: float  # seconds decoded
    estimate: float  # seconds the container claims


def edges(hits: list[float], end: float, reach: float, joined: float) -> tuple[list[tuple[float, float]], list[float]]:
    """Where the person enters and leaves: the ranges reach before and after each run of hits no more than joined
    apart, and the hits themselves with the runs filled in at the fine pass's rate."""
    ranges: list[tuple[float, float]] = []
    filled: list[float] = []
    runs: list[list[float]] = []
    for t in sorted(hits):
        if runs and t - runs[-1][1] <= joined:
            runs[-1][1] = t
        else:
            runs.append([t, t])
    for a, b in runs:
        filled += [a + k / FINE_FPS for k in range(int((b - a) * FINE_FPS) + 1)] + [b]
        before = max(0.0, a - reach, ranges[-1][1] if ranges else 0.0)
        if before < a:
            ranges.append((before, a - 2e-3))
        if b < end:
            ranges.append((b + 2e-3, min(end, b + reach)))
    return ranges, filled


def find_person(
    matcher: FaceMatcher, path: Path, threshold: float, progress: Progress, cancelled: Cancelled,
    coarse_fps: float = COARSE_FPS[Search.STANDARD], margin: float = 0.0,
) -> Found:
    """The stretches of the video at path where a face matches."""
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

    def matches(frame) -> bool:
        return _matches(matcher, frame, threshold)

    hits, last, checked = _sweep(
        path, estimate, FINE_FPS if short else coarse_fps, matches, cancelled, lambda f: report(base * f)
    )
    if not checked:
        raise OSError(f"no frame of {path.name} could be decoded")
    length = last + 1 / fps
    if not short and hits:
        # the person's first frame lies within one coarse step before a hit
        step = 1 / coarse_fps
        coarse, hits = hits, []
        if margin and step - 2 * (margin + PAD) < JOIN_GAP:
            # between two hits a step apart, the margin and JOIN_GAP close all but rare sub-second flicker
            ranges, hits = edges(coarse, length, step, 1.5 * step)
        else:
            ranges = windows(coarse, length, step)

        def check(t: float, frame) -> None:
            if matches(frame):
                hits.append(t)

        def fine(where: list[tuple[float, float]], look: Callable[[float, Any], None]) -> list[Sampled]:
            return _sample_all(
                path, estimate, where, FINE_FPS, look, cancelled, lambda f: report(base + (SCORE_SHARE - base) * f)
            )

        missed = [r for r, s in zip(ranges, fine(ranges, check)) if s.late or (s.ended and not s.checked)]
        if missed:  # their seeks skipped frames: read through from the start, checking only there
            fine([(0.0, max(b for _, b in missed))], lambda t, frame: any(a <= t <= b for a, b in missed) and check(t, frame))
    return Found(stretches(hits, 1 / FINE_FPS, length, margin), length, estimate)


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
    found = find_person(matcher, src, threshold, progress, cancelled, COARSE_FPS[options.search], options.margin)
    if found.length < ENDED_EARLY * found.estimate:
        log.warning(
            "%s could be read only to %.0f s of its %.0f s; the rest is left out", src.name, found.length, found.estimate,
            extra={"link": src, "link_text": src.name},
        )
    if not found.stretches:
        return None
    dst = trimmed_name(src, person, options.folder)
    return export(src, found.stretches, dst, progress, cancelled, options.format), found.stretches
