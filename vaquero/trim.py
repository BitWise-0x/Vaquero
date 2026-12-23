"""Trim a video to the stretches where the reference person is on screen.

A coarse pass scores frames spread through the whole video, a fine pass six a second around each hit, and the kept
stretches are exported with Apple's encoder at its highest quality, cut to within a frame."""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

import AVFoundation as AVF  # noqa: N814 (framework module)
import CoreMedia as CM  # noqa: N813
import cv2
import objc
from Foundation import NSURL

from vaquero.engine import FaceMatcher, _free_name

log = logging.getLogger("vaquero")

# AVFoundation reads these; .avi and .mkv are scanned but cannot be trimmed
TRIM_EXTS = {".mov", ".mp4", ".m4v"}
FINE_FPS = 6.0
SHORT_VIDEO = 60.0  # videos up to this long get the fine pass throughout
PAD = 0.08  # seconds kept on each side of a stretch, under one frame of slack at 6 fps
JOIN_GAP = 1.0  # with a margin, stretches this close after it are joined: a cut under a second reads as a glitch
SCORE_SHARE = 0.85  # share of the progress bar the face passes take; the export takes the rest
SEEK_SLACK = 0.05  # a seek landing later than this past its target is retried from earlier
STALL_SECONDS = 60.0  # an export whose progress and file both stay still this long is restarted
EXPORT_TRIES = 4  # macOS stalls an export at random, about one in ten of short ones
ENDED_EARLY = 0.9  # decoding that stops before this share of the container's length is reported
PARTIAL = ".vaquero-trim.partial.mp4"  # the export's working name in the destination folder


class Format(StrEnum):
    HEVC = "hevc"
    H264 = "h264"


class Search(StrEnum):
    FAST = "fast"
    STANDARD = "standard"
    THOROUGH = "thorough"


PRESETS = {Format.HEVC: AVF.AVAssetExportPresetHEVCHighestQuality, Format.H264: AVF.AVAssetExportPresetHighestQuality}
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


def _seek(cap: cv2.VideoCapture, start: float) -> bool:
    """Grab the frame at or just before start; False at the end of the video. A seek in variable frame rate video
    can land seconds late; it is retried from earlier by the overshoot, and the frames before start are skipped by
    the caller."""
    target = start
    for _ in range(3):
        cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, target) * 1000)
        if not cap.grab():
            return False
        landed = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if landed <= start + SEEK_SLACK or target <= 0:
            break
        target -= landed - start + 0.5
    return True


def _sample(
    cap: cv2.VideoCapture, start: float, end: float, fps: float, check: Callable[[float, Any], None],
    cancelled: Cancelled,
) -> tuple[float, int]:
    """Decode start..end in order and hand check every frame that falls on the fps grid; returns the time of the
    last frame decoded and how many frames check got. Sequential decoding: seeking per sample would decode from
    the keyframe before each one, seconds of frames apart."""
    # every pass seeks, from 0 too: the pass before it left the decoder at the end of the video
    grabbed = _seek(cap, start)
    step = 1 / fps
    due = last = start
    checked = 0
    if not grabbed:
        return last, checked
    while not cancelled():
        if grabbed:  # the seek's frame comes first
            grabbed = False
        elif not cap.grab():
            return last, checked
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        if t > end:
            return last, checked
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


@dataclass(frozen=True)
class Found:
    stretches: list[tuple[float, float]]
    length: float  # seconds decoded
    estimate: float  # seconds the container claims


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
        # the container's estimate, for progress and the choice of passes only: variable frame rate videos often
        # run past it, so every pass decodes to the real end
        estimate = frames / fps if frames > 0 and fps > 0 else 0.0
        if estimate <= 0:
            raise OSError(f"cannot read the length of {path.name}")
        frame_time = 1 / fps
        fine_hits: list[float] = []
        short = estimate <= SHORT_VIDEO
        base = 0.0 if short else SCORE_SHARE * 0.8

        if short:

            def all_check(t: float, frame) -> None:
                progress(SCORE_SHARE * min(t / estimate, 1.0))
                if _matches(matcher, frame, threshold):
                    fine_hits.append(t)

            last, checked = _sample(cap, 0.0, math.inf, FINE_FPS, all_check, cancelled)
        else:
            coarse: list[float] = []

            def coarse_check(t: float, frame) -> None:
                progress(base * min(t / estimate, 1.0))
                if _matches(matcher, frame, threshold):
                    coarse.append(t)

            last, checked = _sample(cap, 0.0, math.inf, coarse_fps, coarse_check, cancelled)
            # the person's first frame lies within one coarse step before a hit
            ranges = windows(coarse, last + frame_time, 1 / coarse_fps)
            total = sum(b - a for a, b in ranges) or 1.0
            done = 0.0
            for a, b in ranges:

                def fine_check(t: float, frame, a: float = a) -> None:
                    progress(base + (SCORE_SHARE - base) * min((done + t - a) / total, 1.0))
                    if _matches(matcher, frame, threshold):
                        fine_hits.append(t)

                _sample(cap, a, b, FINE_FPS, fine_check, cancelled)
                done += b - a
        if not checked:
            raise OSError(f"no frame of {path.name} could be decoded")
        length = last + frame_time
        return Found(stretches(fine_hits, 1 / FINE_FPS, length, margin), length, estimate)
    finally:
        cap.release()


def _media_start(track) -> float:
    """Where a track's media begins on the asset's timeline, past any leading empty edit; OpenCV's frame times
    count from there."""
    for segment in track.segments():
        if not segment.isEmpty():
            return float(CM.CMTimeGetSeconds(segment.timeMapping().target.start))
    return 0.0


def _composition(src: Path, keep: list[tuple[float, float]]):
    """The kept stretches of src back to back: video and audio only, since subtitle and data tracks do not survive
    an MP4 export. Each stretch starts where the video so far ends, on CMTime ticks, so no gap opens between them."""
    asset = AVF.AVURLAsset.URLAssetWithURL_options_(
        NSURL.fileURLWithPath_(str(src)), {AVF.AVURLAssetPreferPreciseDurationAndTimingKey: True}
    )
    videos = asset.tracksWithMediaType_(AVF.AVMediaTypeVideo)
    if not videos:
        raise OSError(f"no video track in {src.name}")
    comp = AVF.AVMutableComposition.composition()
    pairs = []
    for source in (videos[0], *asset.tracksWithMediaType_(AVF.AVMediaTypeAudio)[:1]):
        track = comp.addMutableTrackWithMediaType_preferredTrackID_(source.mediaType(), CM.kCMPersistentTrackID_Invalid)
        pairs.append((source, track))
    pairs[0][1].setPreferredTransform_(videos[0].preferredTransform())  # portrait phone videos stay upright
    offset = _media_start(videos[0])
    at = CM.kCMTimeZero
    for a, b in keep:
        span = CM.CMTimeRangeMake(CM.CMTimeMakeWithSeconds(a + offset, 6000), CM.CMTimeMakeWithSeconds(b - a, 6000))
        for source, track in pairs:
            ok, err = track.insertTimeRange_ofTrack_atTime_error_(span, source, at, None)
            if not ok:
                raise OSError(f"cannot cut {src.name} at {a:.2f}s: {err.localizedDescription() if err else 'unknown error'}")
        at = CM.CMTimeRangeGetEnd(pairs[0][1].timeRange())
    return asset, comp


def _audio_mix(comp):
    """An unchanged mix, which makes the export encode the audio: copied as it is, each cut carries up to a second of
    earlier sound that only an edit list hides, and a player that ignores edit lists drifts out of sync."""
    params = []
    for track in comp.tracksWithMediaType_(AVF.AVMediaTypeAudio):
        p = AVF.AVMutableAudioMixInputParameters.audioMixInputParametersWithTrack_(track)
        p.setVolume_atTime_(1.0, CM.kCMTimeZero)
        params.append(p)
    mix = AVF.AVMutableAudioMix.audioMix()
    mix.setInputParameters_(params)
    return mix


def has_audio(path: Path) -> bool:
    asset = AVF.AVURLAsset.URLAssetWithURL_options_(NSURL.fileURLWithPath_(str(path)), None)
    return bool(asset.tracksWithMediaType_(AVF.AVMediaTypeAudio))


def _metadata(asset) -> list:
    """The source's metadata (capture date, location, title), with the movie header's creation date added when no
    item carries one: an export stamps its own."""
    items = list(asset.metadata())
    created = asset.creationDate()
    if created is not None and not any(i.commonKey() == AVF.AVMetadataCommonKeyCreationDate for i in items):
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
            if session.status() == AVF.AVAssetExportSessionStatusCompleted:  # it finished as it was stopped
                break
            if cancelled():
                raise TrimCancelled
            raise ExportStalled(f"the export stopped moving at {seen:.0%}")
        progress(SCORE_SHARE + (1 - SCORE_SHARE) * done)
    if session.status() == AVF.AVAssetExportSessionStatusCancelled:
        raise TrimCancelled
    if session.status() != AVF.AVAssetExportSessionStatusCompleted:
        err = session.error()
        raise OSError(f"export failed: {err.localizedDescription() if err else 'unknown error'}")


def export(
    src: Path, keep: list[tuple[float, float]], dst: Path, progress: Progress, cancelled: Cancelled,
    fmt: Format = Format.HEVC,
) -> Path:
    """Write the kept stretches of src, back to back, to dst with its audio, metadata and dates; the file appears
    only when complete, numbered if dst was taken meanwhile. Returns where it went."""
    if cancelled():
        raise TrimCancelled
    tmp = dst.with_name(PARTIAL)
    with objc.autorelease_pool():
        asset, comp = _composition(src, keep)
        try:
            for attempt in range(1, EXPORT_TRIES + 1):
                session = AVF.AVAssetExportSession.alloc().initWithAsset_presetName_(comp, PRESETS[fmt])
                if session is None:
                    raise OSError(f"this Mac cannot export {fmt.name} video")
                session.setOutputURL_(NSURL.fileURLWithPath_(str(tmp)))
                session.setOutputFileType_(AVF.AVFileTypeMPEG4)
                session.setShouldOptimizeForNetworkUse_(True)
                session.setMetadata_(_metadata(asset))
                session.setAudioMix_(_audio_mix(comp))
                tmp.unlink(missing_ok=True)
                try:
                    _await(session, progress, cancelled, tmp)
                    break
                except ExportStalled as e:
                    if attempt == EXPORT_TRIES or cancelled():
                        raise
                    log.warning("trim export of %s: %s; starting it again (try %d of %d)", src.name, e, attempt + 1, EXPORT_TRIES)
            if dst.exists():  # something took the name while the export ran
                dst = _free_name(dst)
            os.replace(tmp, dst)
            try:
                st = src.stat()
                os.utime(dst, (st.st_atime, st.st_mtime))
            except OSError as e:  # the video is written; only its dates are off
                log.warning("%s keeps today's date: %s", dst.name, e)
        finally:
            tmp.unlink(missing_ok=True)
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
