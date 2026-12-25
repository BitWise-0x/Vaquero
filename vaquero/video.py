"""The frames of a video in order from any time: decoded by the Mac's media engine through AVFoundation, or on the
processor by OpenCV for a file the engine cannot decode."""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum, auto
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np
import objc

# by name: the framework modules look a name up on its first use, and two threads doing so at once can fail
from AVFoundation import (
    AVAssetReader,
    AVAssetReaderStatusCompleted,
    AVAssetReaderTrackOutput,
    AVMediaTypeAudio,
    AVMediaTypeVideo,
    AVURLAsset,
    AVURLAssetPreferPreciseDurationAndTimingKey,
)
from CoreMedia import (
    CMSampleBufferGetImageBuffer,
    CMSampleBufferGetPresentationTimeStamp,
    CMTimeAdd,
    CMTimeGetSeconds,
    CMTimeMakeWithSeconds,
    CMTimeRangeMake,
    CMTimeSubtract,
    kCMTimePositiveInfinity,
    kCMTimeZero,
)
from Foundation import NSURL
from Quartz import (
    CVPixelBufferGetBaseAddressOfPlane,
    CVPixelBufferGetBytesPerRowOfPlane,
    CVPixelBufferGetHeightOfPlane,
    CVPixelBufferGetWidthOfPlane,
    CVPixelBufferLockBaseAddress,
    CVPixelBufferUnlockBaseAddress,
    kCVPixelBufferLock_ReadOnly,
    kCVPixelBufferPixelFormatTypeKey,
    kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange,
)

log = logging.getLogger("vaquero")

SEEK_SLACK = 0.05  # a seek landing later than this past its target is retried from earlier
LEAD = 0.05  # seconds a hardware read starts early: its first frame is stamped with the start, not its own time
SMALL_SIDE = 144  # the short side small() aims for


class Undecodable(OSError):
    """The media engine cannot read the video."""


class Landing(Enum):
    GOOD = auto()
    LATE = auto()  # past start: frames in between are missed
    END = auto()  # no frame there


class Frames(Protocol):
    time: float  # seconds of the grabbed frame, from the start of the video track

    def seek(self, start: float) -> Landing:
        """Grab a frame at or shortly before start."""

    def grab(self) -> bool:
        """Move to the next frame; False at the end."""

    def frame(self) -> np.ndarray | None:
        """The grabbed frame as BGR pixels, upright, or None when it cannot be decoded."""

    def small(self) -> np.ndarray | None:
        """Every few pixels of the grabbed frame, cheap to take from each one."""

    def close(self) -> None: ...


def unplayable(path: Path) -> str:
    """Why AVFoundation cannot read the video, picture and sound, from a frame in each quarter of it; "" when it can."""
    try:
        frames = HardwareFrames(path)
    except Undecodable as e:
        return str(e)
    try:
        length = float(CMTimeGetSeconds(frames.track.timeRange().duration))
        for quarter in range(4):
            if frames.seek(length * quarter / 4) is Landing.END and not quarter:
                return "no frame in it"
    except Undecodable as e:
        return str(e)
    finally:
        frames.close()
    with objc.autorelease_pool():
        sounds = frames.asset.tracksWithMediaType_(AVMediaTypeAudio)
        return "Cannot Decode its sound" if sounds and not sounds[0].isDecodable() else ""


def open_asset(path: Path):
    return AVURLAsset.URLAssetWithURL_options_(
        NSURL.fileURLWithPath_(str(path)), {AVURLAssetPreferPreciseDurationAndTimingKey: True}
    )


def _media_start(track):
    for segment in track.segments():
        if not segment.isEmpty():
            return segment.timeMapping().target.start
    return kCMTimeZero


def media_start(track) -> float:
    """Where a track's media begins on the asset's timeline, past any leading empty edit; frame times count from
    there."""
    return float(CMTimeGetSeconds(_media_start(track)))


def _skip(height: int, width: int) -> int:
    return max(1, min(height, width) // SMALL_SIDE)


def _rotation(track) -> int | None:
    """The cv2.rotate code that turns the track's frames upright."""
    t = track.preferredTransform()
    if abs(t.b) > abs(t.a):
        return cv2.ROTATE_90_CLOCKWISE if t.b > 0 else cv2.ROTATE_90_COUNTERCLOCKWISE
    return cv2.ROTATE_180 if t.a < 0 and t.d < 0 else None


@contextmanager
def _media_engine() -> Iterator[None]:
    """Any failure in the block as Undecodable, and its objects freed at the end: a worker thread has no
    autorelease pool of its own."""
    with objc.autorelease_pool():
        try:
            yield
        except (objc.error, cv2.error, ValueError) as e:
            raise Undecodable(str(e)) from e


class HardwareFrames:
    def __init__(self, path: Path) -> None:
        with _media_engine():
            self.asset = open_asset(path)
            tracks = self.asset.tracksWithMediaType_(AVMediaTypeVideo)
            if not tracks:
                raise Undecodable("no video track")
            self.track = tracks[0]
            self.origin = _media_start(self.track)
            self.rotation = _rotation(self.track)
        self.reader = self.output = self.sample = None
        self.time = 0.0

    def seek(self, start: float) -> Landing:
        self.close()
        with _media_engine():
            self.reader, err = AVAssetReader.assetReaderWithAsset_error_(self.asset, None)
            if self.reader is None:
                raise Undecodable(err.localizedDescription() if err else "unknown error")
            self.output = AVAssetReaderTrackOutput.assetReaderTrackOutputWithTrack_outputSettings_(
                self.track, {kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange}
            )
            self.output.setAlwaysCopiesSampleData_(False)
            if not self.reader.canAddOutput_(self.output):
                raise Undecodable("unsupported video format")
            self.reader.addOutput_(self.output)
            # added as exact times: a start rounded into an empty edit reads the first frame twice
            begin = CMTimeAdd(self.origin, CMTimeMakeWithSeconds(max(0.0, start - LEAD), 6000))
            self.reader.setTimeRange_(CMTimeRangeMake(begin, kCMTimePositiveInfinity))
            if not self.reader.startReading():
                raise self._failure()
        return Landing.GOOD if self.grab() else Landing.END

    def grab(self) -> bool:
        with _media_engine():
            self.sample = None
            while (sample := self.output.copyNextSampleBuffer()) is not None:
                if CMSampleBufferGetImageBuffer(sample) is not None:  # some buffers only mark a gap
                    self.sample = sample
                    shown = CMSampleBufferGetPresentationTimeStamp(sample)
                    self.time = float(CMTimeGetSeconds(CMTimeSubtract(shown, self.origin)))
                    return True
            if self.reader.status() != AVAssetReaderStatusCompleted:
                raise self._failure()
        return False

    def _failure(self) -> Undecodable:
        err = self.reader.error()
        return Undecodable(err.localizedDescription() if err else "unknown error")

    @contextmanager
    def _planes(self) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        """The frame's brightness and its half-size color pairs, valid only inside the with block."""
        pixels = CMSampleBufferGetImageBuffer(self.sample)
        if CVPixelBufferLockBaseAddress(pixels, kCVPixelBufferLock_ReadOnly):
            raise Undecodable("cannot read a frame's pixels")
        try:
            planes = []
            for i in range(2):
                height, stride = CVPixelBufferGetHeightOfPlane(pixels, i), CVPixelBufferGetBytesPerRowOfPlane(pixels, i)
                base = CVPixelBufferGetBaseAddressOfPlane(pixels, i)
                if base is None:
                    raise Undecodable("cannot read a frame's pixels")
                data = base.as_buffer(height * stride)
                width = CVPixelBufferGetWidthOfPlane(pixels, i) * (i + 1)
                planes.append(np.frombuffer(data, np.uint8).reshape(height, stride)[:, :width])
            y, uv = planes
            yield y, uv.reshape(uv.shape[0], -1, 2)
        finally:
            CVPixelBufferUnlockBaseAddress(pixels, kCVPixelBufferLock_ReadOnly)

    def _bgr(self, small: bool) -> np.ndarray:
        with _media_engine(), self._planes() as (y, uv):
            skip = _skip(*y.shape) if small else 1
            y, uv = y[::skip, ::skip], uv[::skip, ::skip]
            h, w = min(y.shape[0] // 2, uv.shape[0]), min(y.shape[1] // 2, uv.shape[1])
            return cv2.cvtColorTwoPlane(y[: 2 * h, : 2 * w], uv[:h, :w], cv2.COLOR_YUV2BGR_NV12)

    def frame(self) -> np.ndarray:
        img = self._bgr(small=False)
        return img if self.rotation is None else cv2.rotate(img, self.rotation)

    def small(self) -> np.ndarray:
        return self._bgr(small=True)

    def close(self) -> None:
        with objc.autorelease_pool():
            self.sample = None
            if self.reader is not None:
                self.reader.cancelReading()
            self.reader = self.output = None


class SoftwareFrames:
    def __init__(self, path: Path) -> None:
        self.cap = cv2.VideoCapture(str(path))
        self.time = 0.0
        self._frame: np.ndarray | None = None

    def seek(self, start: float) -> Landing:
        """A seek in variable frame rate video can land seconds late; it is retried from earlier by the overshoot."""
        target = start
        for _ in range(3):
            self.cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, target) * 1000)
            if not self.grab():
                return Landing.END
            if self.time <= start + SEEK_SLACK or target <= 0:
                return Landing.GOOD
            target -= self.time - start + 0.5
        return Landing.LATE

    def grab(self) -> bool:
        self._frame = None
        if not self.cap.grab():
            return False
        self.time = self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        return True

    def frame(self) -> np.ndarray | None:
        if self._frame is None:
            ok, frame = self.cap.retrieve()
            self._frame = frame if ok else None
        return self._frame

    def small(self) -> np.ndarray | None:
        if (frame := self.frame()) is None:
            return None
        skip = _skip(*frame.shape[:2])
        return frame[::skip, ::skip]

    def close(self) -> None:
        self.cap.release()


class Stills:
    """Single frames of an open capture's video by number, read by the media engine for as long as it can: OpenCV
    keeps hundreds of megabytes of buffers for a 4K video."""

    def __init__(self, path: Path, cap: cv2.VideoCapture, fps: float) -> None:
        self.cap, self.fps = cap, fps
        self.fast: HardwareFrames | None = None
        try:
            if math.isfinite(fps) and fps > 0:
                self.fast = HardwareFrames(path)
        except Undecodable as e:
            log.debug("%s: read without hardware decoding (%s)", path.name, e)

    def read(self, n: int) -> np.ndarray | None:
        if self.fast is not None:
            try:
                start = n / self.fps
                more = self.fast.seek(start) is not Landing.END
                while more and self.fast.time + 1e-3 < start:
                    more = self.fast.grab()
                return self.fast.frame() if more else None
            except Undecodable as e:
                log.debug("frame %d: hardware decoding stopped (%s)", n, e)
                self.close()
        self.cap.set(cv2.CAP_PROP_POS_FRAMES, n)
        ok, frame = self.cap.read()
        return frame if ok else None

    def close(self) -> None:
        if self.fast is not None:
            self.fast.close()
        self.fast = None
