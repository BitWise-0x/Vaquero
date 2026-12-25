"""The folders trims are working in, kept on disk: what a crash or a force quit leaves there goes at the next launch."""

import json
import logging
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from vaquero.remote import SUPPORT_DIR
from vaquero.trim import COPY_PARTIAL, PARTIAL, TrimCancelled

log = logging.getLogger("vaquero")

RECORD = SUPPORT_DIR / "trimming.json"  # each folder with the mount point of its drive
_guard = threading.Lock()  # the record and the locks below
_in_use: dict[object, threading.Lock] = {}  # one for each folder: a trim and the cleanup never share one


def _lock(folder: Path) -> threading.Lock:
    try:
        st = folder.stat()
        key: object = (st.st_dev, st.st_ino)  # a path can be spelled in several ways
    except OSError:
        key = folder
    with _guard:
        return _in_use.setdefault(key, threading.Lock())


def _read() -> dict[Path, Path]:
    try:
        noted = json.loads(RECORD.read_text())
    except FileNotFoundError:
        return {}
    except ValueError as e:
        log.warning("%s is damaged: %s", RECORD, e)
        return {}
    if not isinstance(noted, dict):
        log.warning("%s is damaged", RECORD)
        return {}
    return {
        Path(f): Path(m) for f, m in noted.items() if os.path.isabs(f) and isinstance(m, str) and os.path.isabs(m)
    }


def _note(folder: Path, mount: Path | None) -> None:
    """Add folder to the record, or take it out without a mount. A record that cannot be written never stops a trim."""
    with _guard:
        try:
            noted = _read()
            noted.pop(folder, None)
            if mount:
                noted[folder] = mount
            if not noted:
                RECORD.unlink(missing_ok=True)
                return
            RECORD.parent.mkdir(parents=True, exist_ok=True)
            new = RECORD.with_suffix(".new")
            with new.open("w") as f:
                json.dump({str(f): str(m) for f, m in noted.items()}, f)
                f.flush()
                os.fsync(f.fileno())
            new.replace(RECORD)
        except OSError as e:
            log.warning("could not update %s: %s", RECORD, e)


def _mount(folder: Path) -> Path:
    """The mount point of folder's drive: the one in the record while that drive is away, or it would read as /."""
    try:
        with _guard:
            noted = _read().get(folder)
    except OSError:  # reported when the record is updated
        noted = None
    if noted and not os.path.ismount(noted):
        return noted
    while not os.path.ismount(folder):
        folder = folder.parent
    return folder


def _left(folder: Path) -> list[Path]:
    return [w for name in (PARTIAL, COPY_PARTIAL) if (w := folder / name).is_dir() and not w.is_symlink()]


def _forget_if_clean(folder: Path, mount: Path) -> bool:
    """Take folder out of the record once nothing is left there; a drive that is gone cannot tell."""
    try:
        clean = not _left(folder) and os.path.ismount(mount)
    except OSError as e:
        log.warning("could not check %s for what the trim left: %s", folder, e)
        return False
    if clean:
        _note(folder, None)
    return clean


@contextmanager
def working_in(folder: Path, cancelled: Callable[[], bool]) -> Iterator[None]:
    """Keeps folder in the record while a trim works there, and after it when something could not be removed."""
    folder = Path(os.path.realpath(folder))  # a link to a drive leads nowhere once the drive is gone
    lock = _lock(folder)
    while not lock.acquire(timeout=0.25):  # the cleanup is there, on a drive that can be slow
        if cancelled():
            raise TrimCancelled
    try:
        mount = _mount(folder)
        _note(folder, mount)
        try:
            yield
        finally:
            _forget_if_clean(folder, mount)
    finally:
        lock.release()


def clear() -> None:
    """Remove what trims cut short left behind. A folder on a drive that is not connected waits for a later launch."""
    try:
        with _guard:
            noted = _read()
    except OSError as e:
        log.warning("could not read %s: %s", RECORD, e)
        return
    for folder, mount in noted.items():
        if not os.path.ismount(mount):
            continue
        lock = _lock(folder)
        if not lock.acquire(blocking=False):
            continue  # a trim is there again; the folder stays in the record until nothing is left
        try:
            works = _left(folder)
            for work in works:
                shutil.rmtree(work, ignore_errors=True)
            if _forget_if_clean(folder, mount):
                for work in works:
                    log.info("removed %s, left by a trim that was cut short", work)
            else:
                log.warning("could not remove all that a trim cut short left in %s", folder)
        except OSError as e:
            log.warning("could not clear what a trim cut short left in %s: %s", folder, e)
        finally:
            lock.release()
