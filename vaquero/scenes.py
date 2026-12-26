"""Where one scene turns into another, by any cut, fade, wipe or effect, found by TransNet V2 (Souček and Lokoč, 2020)
in small color pictures of the video."""

from __future__ import annotations

import functools
import sys
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

from vaquero.engine import _session
from vaquero.remote import COREML_CACHE

FPS = 12.0  # pictures a second the model is shown
WIDTH, HEIGHT = 48, 27  # of its pictures
WINDOW, MARGIN = 100, 25  # pictures it takes at once, and those at either end it only takes as context
CONTEXT = MARGIN / FPS  # seconds
CHANGE = 0.2  # a picture scoring this much is at a change
SAME = 0.96  # pictures correlating this much show one scene: across a real change they stay under it
BLACK = 24  # rows and columns no brighter than this throughout are bars, alike in any two scenes
DURING = 0.5  # and those beside it that score this much on the model's other output are part of it


def model_file() -> Path:
    """Bundled into the app by build.sh, read from the repo when run from source."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return root / "assets" / "transnetv2.onnx"


@functools.cache
def _model() -> ort.InferenceSession:
    return _session(model_file(), cache=COREML_CACHE, program=True)


def picture(frame: np.ndarray) -> np.ndarray:
    """A BGR frame as the model takes it."""
    return cv2.cvtColor(cv2.resize(frame, (WIDTH, HEIGHT), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)


def _alike(before: list[np.ndarray], after: list[np.ndarray]) -> bool:
    """Whether any of before shows the scene any of after does, in whatever light."""
    if not before or not after:
        return False
    a, b = np.stack(before), np.stack(after)
    lit = np.maximum(a.max(axis=(0, 3)), b.max(axis=(0, 3))) > BLACK
    if not lit.any():
        return False
    a, b = (
        p[:, lit.any(axis=1)][:, :, lit.any(axis=0)].reshape(len(p), -1, 3).astype(np.float32) for p in (a, b)
    )
    a, b = ((p - p.mean(axis=1, keepdims=True)).reshape(len(p), -1) for p in (a, b))
    size = np.linalg.norm(a, axis=1)[:, None] * np.linalg.norm(b, axis=1)
    return bool((a @ b.T >= SAME * np.maximum(size, 1.0)).any())


def _lasting(found: list[tuple[int, int]], pictures: list[np.ndarray]) -> list[tuple[int, int]]:
    """found without what leaves the scene as it was: a flash, flickering light, someone passing close by."""
    second = round(FPS)
    out: list[tuple[int, int]] = []
    k = 0
    while k < len(found):
        run = k + 1  # one more within a second, and any that follow within half of one
        while run < len(found) and found[run][0] - found[run - 1][1] <= (second if run == k + 1 else second // 2):
            run += 1
        # up to a picture off, the change itself is left out on either side
        before = pictures[max(found[k][0] - second, found[k - 1][1] + 2 if k else 0) : max(found[k][0] - 1, 0)]
        for m in range(k, run):
            closes = found[m + 1][0] - 1 if m + 1 < len(found) else len(pictures)
            if _alike(before, pictures[found[m][1] + 3 : min(found[m][1] + 3 + second, closes)]):
                k = m + 1
                break
        else:
            out.append(found[k])
            k += 1
    return out


def find_changes(
    pictures: list[np.ndarray], start: int = 0, stop: int | None = None, tick: Callable[[], None] = lambda: None
) -> list[tuple[int, int]]:
    """The first and last picture of each change of scene from start to stop, in pictures FPS a second; those around
    them are only looked at for context. tick is called before each run of the model."""
    stop = len(pictures) if stop is None else stop
    if start >= stop:
        return []
    size = WINDOW - 2 * MARGIN
    singles, durings = [], []
    for at in range(start - MARGIN, stop - MARGIN, size):
        tick()
        window = [pictures[min(max(k, 0), len(pictures) - 1)] for k in range(at, at + WINDOW)]
        one, all_ = _model().run(None, {"frames": np.stack(window)[None]})
        singles.append(one[0, MARGIN:-MARGIN])
        durings.append(all_[0, MARGIN:-MARGIN])
    single, during = (np.concatenate(scores)[: stop - start] for scores in (singles, durings))
    out: list[tuple[int, int]] = []
    for i in np.flatnonzero(single > CHANGE).tolist():
        if out and i <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], i))
            continue
        first = last = i
        while first and during[first - 1] > DURING:
            first -= 1
        while last + 1 < len(during) and during[last + 1] > DURING:
            last += 1
        out.append((first, last))
    return _lasting([(start + first, start + last) for first, last in out], pictures)
