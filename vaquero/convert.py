"""A copy of a video that AVFoundation reads, for the containers and codecs it does not: MKV, most AVI, HEVC tagged
hev1, AV1. It is made in a process of its own, `Vaquero --convert`: PyAV brings an FFmpeg beside OpenCV's, and the two
must not load together."""

from __future__ import annotations

import heapq
import math
import os
import shutil
import struct
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    import av

FLAG = "--convert"
THREADS = 4  # for decoding; the encoder is the Mac's media engine
VIDEO_TAGS = {"h264": "avc1", "hevc": "hvc1"}  # copied as they are, under the tag AVFoundation knows
COPIED_AUDIO = {"aac", "ac3", "alac", "eac3", "mp3"}
# what a file may turn out to be, whatever its name says: no playlists, which can point at other files and addresses
DEMUXERS = "matroska,mov,avi,mpegts,mpeg,asf,flv,ogg"
BITRATE_ROOM = 2  # times the original's bitrate: an encoded copy is encoded once more by the export
MIN_BITRATE = 4_000_000
REORDERED = 16  # frames at most between a frame's place in the file and on screen, in H.264 and HEVC


class How(StrEnum):
    COPY = "copy"  # the encoded picture goes over unchanged
    ENCODE = "encode"


class ConvertError(OSError):
    pass


class NoRoom(ConvertError):
    pass


class ConvertCancelled(RuntimeError):
    pass


class Picture(NamedTuple):
    """Of the original's picture; 0 for what is unknown."""

    bitrate: int
    length: float  # seconds, as its container says; for one that times only the whole file, when that ends early


def _command() -> list[str]:
    return [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-P", "-m", "vaquero"]


def convert(
    src: Path, dst: Path, how: How, progress: Callable[[float], None], cancelled: Callable[[], bool], spare: int = 0
) -> Picture:
    """Write src to dst as an MP4. Stops when dst's disk is down to spare bytes."""
    no_room = f"not enough room in {dst.parent.parent} for a temporary copy of {src.name}"
    if shutil.disk_usage(dst.parent).free - src.stat().st_size < spare:
        raise NoRoom(no_room)
    process = subprocess.Popen(
        [*_command(), FLAG, how, str(src.absolute()), str(dst.absolute())],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )
    said = {"done": "0"}  # the latest line under each first word, FFmpeg's own messages under ""

    def listen() -> None:
        for line in process.stdout or ():
            word, _, rest = line.strip().partition(" ")
            if word in ("done", "picture", "error"):
                said[word] = rest
            elif line.strip():
                said[""] = line.strip()

    listener = threading.Thread(target=listen, name="convert", daemon=True)
    listener.start()
    try:
        while True:
            try:
                process.wait(0.25)
                break
            except subprocess.TimeoutExpired:
                pass
            if cancelled():
                raise ConvertCancelled
            if shutil.disk_usage(dst.parent).free < spare:
                raise NoRoom(no_room)
            progress(float(said["done"]))
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        listener.join()
    if process.returncode or "picture" not in said:
        raise ConvertError(said.get("error") or said.get("") or f"the converter stopped ({process.returncode})")
    bitrate, length = said["picture"].split()
    return Picture(int(bitrate), float(length))


def run(args: list[str]) -> int:
    """The converting process: `how src dst`. Prints "done <fraction>" lines, then "picture <bitrate> <length>" or "error <why>"."""
    import av

    how, src, dst = args
    shown = 0.0

    def report(done: float) -> None:
        nonlocal shown
        if done - shown >= 0.002:
            shown = done
            print(f"done {min(done, 1.0):.4f}", flush=True)

    try:
        bitrate, length = _write(Path(src), Path(dst), How(how), report)
        print(f"picture {bitrate} {length:.3f}", flush=True)
    except (av.error.FFmpegError, OSError, ValueError) as e:
        print(f"error {' '.join(str(e).split())}", flush=True)
        return 1
    return 0


def _write(src: Path, dst: Path, how: How, report: Callable[[float], None]) -> Picture:
    import av
    from av.stream import Disposition

    with av.open(str(src), options={"format_whitelist": DEMUXERS}) as source, av.open(str(dst), "w", format="mp4") as out:
        video = next((s for s in source.streams.video if not s.disposition & Disposition.attached_pic), None)
        if video is None or video.codec_context is None:
            raise ValueError("no video in it that can be read")
        sounds = source.streams.audio
        audio = next((s for s in sounds if s.disposition & Disposition.default), sounds[0] if sounds else None)
        if audio is not None and audio.codec_context is None:
            raise ValueError("its sound is in an unknown format")
        out.metadata.update(source.metadata)
        opens = (source.start_time or 0) / av.time_base
        length = max(0.0, source.duration / av.time_base - opens) if source.duration else 0.0
        if video.duration:
            length = float(video.duration * video.time_base)
        # AVI holds no display times, and those FFmpeg makes up for these do not follow the order on screen
        untimed = source.format.name == "avi" and video.codec_context.name in VIDEO_TAGS
        if how is How.COPY and untimed:
            raise ValueError("AVI video has no times to copy")
        picture = _copied(video, out) if how is How.COPY else _encoded_video(video, out, source.bit_rate, untimed)
        sound = None
        if audio is not None:
            sound = _copied(audio, out) if audio.codec_context.name in COPIED_AUDIO else _encoded_audio(audio, out)
        size, start, end, reached = 0, math.inf, 0.0, 0.0
        for packet in source.demux([s for s in (video, audio) if s is not None]):
            if os.getppid() == 1:  # Vaquero is gone
                os._exit(1)
            if not packet.size and packet.dts is not None:  # a frame left out, which a decoder would take for the end
                continue
            at = None if packet.pts is None else float(packet.pts * packet.time_base)
            reached = max(reached, (at or 0.0) - opens)
            if packet.stream is video:
                size += packet.size
                if at is not None:
                    start, end = min(start, at), max(end, at)
                    if length:
                        report((end - start) / length)
                out.mux(list(picture(packet)))
            elif sound is not None:
                out.mux(list(sound(packet)))
        if not size:
            raise ValueError("no picture in it")
        if not video.duration and reached > 0.9 * length:  # sound can outlast the picture
            length = 0.0
    return Picture(int(size * 8 / (end - start)) if end > start else 0, length)


Packets = Callable[["av.Packet"], Iterator["av.Packet"]]  # what goes into the copy for a packet; an empty one ends it


def _copied(stream, out) -> Packets:
    name = stream.codec_context.name
    if stream.type == "video":
        if name not in VIDEO_TAGS:
            raise ValueError(f"{name} video cannot be copied into an MP4")
        if (stream.codec_context.sample_aspect_ratio or 1) != 1:  # PyAV leaves it out of the track's size
            raise ValueError("its pixels are not square")
    target = out.add_stream_from_template(stream)
    if name in VIDEO_TAGS:
        target.codec_context.codec_tag = VIDEO_TAGS[name]

    def packets(packet):
        if packet.size and not packet.is_corrupt:  # cut short where the file is
            packet.stream = target
            yield packet

    return packets


def _decoded(packet) -> list:
    """The frames of a packet; none for a damaged one, as in a player."""
    import av

    try:
        return packet.decode()
    except av.error.InvalidDataError:
        return []


def _encoded_video(stream, out, bitrate: int, untimed: bool) -> Packets:
    source = stream.codec_context
    source.thread_count, source.thread_type = THREADS, "AUTO"
    deep = source.format is not None and source.format.components[0].bits > 8
    target = out.add_stream("hevc_videotoolbox", rate=stream.average_rate or 30, options={"allow_sw": "1"})
    encoder = target.codec_context
    wide = float(source.sample_aspect_ratio or 1)  # a widescreen DVD's pixels are; the copy's are square
    encoder.width, encoder.height = max(2, round(source.width * wide / 2) * 2), max(2, source.height // 2 * 2)
    encoder.pix_fmt = "p010le" if deep else "nv12"
    encoder.codec_tag = "hvc1"
    encoder.time_base = stream.time_base
    encoder.bit_rate = max(MIN_BITRATE, BITRATE_ROOM * (bitrate or 0))
    encoder.gop_size = 60
    if turn := source.coded_side_data.get("display_matrix"):  # a phone held upright
        target.set_display_matrix(struct.unpack("=9i", turn))
    for name in ("color_range", "color_primaries", "color_trc", "colorspace"):
        setattr(encoder, name, getattr(source, name))
    last: int | None = None
    held: deque = deque()  # untimed frames, in the order on screen, each with the time of its place in the file
    times: list[int] = []  # those times, which belong to the same frames sorted

    def timed(packet):
        if not untimed:
            yield from _decoded(packet)
            return
        if packet.dts is not None:
            packet.pts = packet.dts
        for frame in _decoded(packet):
            if frame.pts is not None:
                held.append(frame)
                heapq.heappush(times, frame.pts)
        while len(held) > (REORDERED if packet.size else 0):
            frame = held.popleft()
            frame.pts = heapq.heappop(times)
            yield frame

    def packets(packet):
        nonlocal last
        for frame in timed(packet):
            if frame.pts is None or (last is not None and frame.pts <= last):
                continue
            last = frame.pts
            yield from target.encode(frame.reformat(encoder.width, encoder.height, encoder.pix_fmt))
        if not packet.size:
            if last is None:
                raise ValueError(f"no frame of its {source.name} video could be decoded")
            yield from target.encode(None)

    return packets


def _encoded_audio(stream, out) -> Packets:
    import av

    source = stream.codec_context
    rate = source.sample_rate if source.sample_rate in (32000, 44100, 48000) else 48000
    layout, bitrate = {1: ("mono", 128_000), 2: ("stereo", 192_000)}.get(source.channels, ("5.1", 448_000))
    target = out.add_stream("aac", rate=rate)
    target.codec_context.layout, target.codec_context.bit_rate = layout, bitrate
    graph, shape, fed = None, None, 0.0  # fed: where the sound taken in so far ends

    def built(frame):
        graph = av.filter.Graph()
        graph.link_nodes(
            graph.add_abuffer(
                sample_rate=frame.sample_rate, format=frame.format.name, layout=frame.layout.name,
                time_base=frame.time_base,
            ),
            graph.add("aresample", "async=1"),  # silence for a gap, or the rest comes too early
            graph.add("aformat", f"sample_fmts=fltp:sample_rates={rate}:channel_layouts={layout}"),
            graph.add("abuffersink"),
        ).configure()
        return graph

    def pulled(end: bool = False):
        if end:
            graph.push(None)
        while True:
            try:
                yield from target.encode(graph.pull())
            except (av.error.BlockingIOError, av.error.EOFError):
                return

    def packets(packet):
        nonlocal graph, shape, fed
        for frame in _decoded(packet):
            if shape != (now := (frame.sample_rate, frame.format.name, frame.layout.name)):  # a broadcast can switch
                if graph is not None:
                    if frame.pts is not None and frame.time < fed - 1e-3:  # a new graph cannot step back
                        continue
                    yield from pulled(end=True)
                graph, shape = built(frame), now
            if frame.pts is not None:
                fed = frame.time + frame.samples / frame.sample_rate
            graph.push(frame)
            yield from pulled()
        if not packet.size and graph is not None:
            yield from pulled(end=True)
            yield from target.encode(None)

    return packets
