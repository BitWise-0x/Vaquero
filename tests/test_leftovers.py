"""What a trim cut short leaves behind is removed at the next launch, and nothing else is."""

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from vaquero import app as ui
from vaquero import leftovers, trim
from vaquero.trim import COPY_PARTIAL, PARTIAL

AWAY = Path("/Volumes/vaquero-test-not-connected")


def never() -> bool:
    return False


def note(record: Path, *folders: Path) -> None:
    record.write_text(json.dumps({str(f): "/" for f in folders}))


def noted(record: Path) -> list[str]:
    return list(json.loads(record.read_text()))


def leave(folder: Path) -> None:
    for name in (PARTIAL, COPY_PARTIAL):
        (folder / name).mkdir(parents=True)
        (folder / name / "0.mp4").write_bytes(b"part")


def test_what_a_killed_trim_left_goes_at_the_next_launch(tmp_path: Path, trim_record: Path) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "film.mp4").write_bytes(b"film")
    killed = subprocess.run(
        [sys.executable, "-c", f"""
import os, signal
from pathlib import Path
from vaquero import leftovers
leftovers.RECORD = Path({str(trim_record)!r})
with leftovers.working_in(Path({str(out)!r}), lambda: False):
    for name in {(PARTIAL, COPY_PARTIAL)!r}:
        (Path({str(out)!r}) / name).mkdir()
        (Path({str(out)!r}) / name / "0.mp4").write_bytes(b"part")
    os.kill(os.getpid(), signal.SIGKILL)
"""],
        timeout=60,
    )
    assert killed.returncode == -signal.SIGKILL and len(list(out.iterdir())) == 3

    leftovers.clear()

    assert [p.name for p in out.iterdir()] == ["film.mp4"]
    assert not trim_record.exists()


@pytest.mark.parametrize("error", [None, trim.TrimCancelled, OSError])
def test_the_record_holds_the_folder_only_while_a_trim_runs(
    tmp_path: Path, trim_record: Path, monkeypatch: pytest.MonkeyPatch, error: type[Exception] | None
) -> None:
    during: list[object] = []

    def trimming(*_: object) -> None:
        during.append(noted(trim_record))
        if error:
            raise error("stopped")

    monkeypatch.setattr(ui, "trim_video", trimming)
    ui.TrimWorker(object(), [tmp_path / "a.mp4"], "Anna", 0.35, trim.TrimOptions()).run()  # type: ignore[arg-type]

    assert during == [[str(tmp_path)]]
    assert not trim_record.exists()


def test_a_folder_that_could_not_be_cleared_stays_in_the_record(tmp_path: Path, trim_record: Path) -> None:
    with leftovers.working_in(tmp_path, never):
        leave(tmp_path)

    assert noted(trim_record) == [str(tmp_path)]


def test_a_drive_that_is_not_connected_waits_for_a_later_launch(tmp_path: Path, trim_record: Path) -> None:
    leave(tmp_path)
    trim_record.write_text(json.dumps({str(AWAY / "out"): str(AWAY), str(tmp_path): "/"}))

    leftovers.clear()

    assert noted(trim_record) == [str(AWAY / "out")]
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("linked", [False, True])
def test_a_drive_that_goes_away_during_a_trim_stays_in_the_record(
    tmp_path: Path, trim_record: Path, monkeypatch: pytest.MonkeyPatch, linked: bool
) -> None:
    drive, link, connected = tmp_path / "drive", tmp_path / "link", True
    (drive / "out").mkdir(parents=True)
    link.symlink_to(drive)
    ismount = os.path.ismount
    monkeypatch.setattr(os.path, "ismount", lambda p: connected if Path(p) == drive else ismount(p))

    with leftovers.working_in((link if linked else drive) / "out", never):
        leave(drive / "out")
        drive.rename(tmp_path / "unplugged")
        connected = False
    with leftovers.working_in((link if linked else drive) / "out", never):  # the next video of the batch
        pass
    leftovers.clear()
    assert noted(trim_record) == [str(drive / "out")]

    (tmp_path / "unplugged").rename(drive)
    connected = True
    leftovers.clear()
    assert not list((drive / "out").iterdir()) and not trim_record.exists()


def test_a_drive_that_goes_away_during_the_cleanup_stays_in_the_record(
    tmp_path: Path, trim_record: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    drive, connected = tmp_path / "drive", True
    leave(drive)
    trim_record.write_text(json.dumps({str(drive): str(drive)}))
    monkeypatch.setattr(os.path, "ismount", lambda p: connected)

    def unplugged(*_: object, **__: object) -> None:
        nonlocal connected
        connected = False
        if drive.exists():
            drive.rename(tmp_path / "unplugged")

    monkeypatch.setattr(shutil, "rmtree", unplugged)
    leftovers.clear()

    assert noted(trim_record) == [str(drive)]
    assert "removed" not in caplog.text


def test_a_folder_that_cannot_be_read_stops_neither_the_trim_nor_the_cleanup(tmp_path: Path, trim_record: Path) -> None:
    shut, out = tmp_path / "shut", tmp_path / "out"
    shut.mkdir()
    leave(out)
    try:
        with pytest.raises(trim.TrimCancelled), leftovers.working_in(shut, never):
            shut.chmod(0)
            raise trim.TrimCancelled
        assert noted(trim_record) == [str(shut)]
        note(trim_record, shut, out)

        leftovers.clear()

        assert noted(trim_record) == [str(shut)] and not list(out.iterdir())
    finally:
        shut.chmod(0o700)


def test_a_trim_that_waits_for_the_cleanup_can_be_cancelled(tmp_path: Path) -> None:
    with leftovers._lock(tmp_path), pytest.raises(trim.TrimCancelled), leftovers.working_in(tmp_path, lambda: True):
        pass


def test_the_cleanup_leaves_a_folder_a_trim_is_working_in(tmp_path: Path, trim_record: Path) -> None:
    other = tmp_path.with_name(tmp_path.name.upper())  # the same folder on a disk that ignores case
    with leftovers.working_in(tmp_path, never):
        leave(tmp_path)
        note(trim_record, tmp_path, *[other] * other.exists())
        cleanup = threading.Thread(target=leftovers.clear, daemon=True)
        cleanup.start()
        cleanup.join(10)

        assert not cleanup.is_alive()
        assert len(list(tmp_path.iterdir())) == 2


@pytest.mark.parametrize("text", ["", "{", '["relative"]', '{"relative": "/"}', '{"/": 1}'])
def test_a_damaged_record_removes_nothing(
    tmp_path: Path, trim_record: Path, monkeypatch: pytest.MonkeyPatch, text: str
) -> None:
    monkeypatch.chdir(tmp_path)
    leave(tmp_path / "relative")
    trim_record.write_text(text)

    leftovers.clear()

    assert len(list((tmp_path / "relative").iterdir())) == 2


def test_a_link_in_place_of_the_folder_is_left_alone(tmp_path: Path, trim_record: Path) -> None:
    out, elsewhere = tmp_path / "out", tmp_path / "elsewhere"
    out.mkdir()
    elsewhere.mkdir()
    (elsewhere / "film.mp4").write_bytes(b"film")
    (out / PARTIAL).symlink_to(elsewhere)
    note(trim_record, out)

    leftovers.clear()

    assert (elsewhere / "film.mp4").read_bytes() == b"film"
    assert not trim_record.exists()


def test_a_record_that_cannot_be_read_is_not_overwritten(tmp_path: Path, trim_record: Path) -> None:
    note(trim_record, tmp_path / "earlier")
    before = trim_record.read_text()
    trim_record.chmod(0)
    with leftovers.working_in(tmp_path, never):
        pass
    leftovers.clear()
    trim_record.chmod(0o600)

    assert trim_record.read_text() == before


def test_opening_the_app_starts_the_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    started = threading.Event()
    for name in ("logs", "theme", "remote", "QApplication", "QLockFile", "QSettings", "Window", "qInstallMessageHandler"):
        monkeypatch.setattr(ui, name, MagicMock())
    ui.logs.prune_scan_logs.return_value = 0
    ui.remote.SUPPORT_DIR = tmp_path
    ui.remote.running_bundle.return_value = ui.remote.take_update_failure.return_value = None
    monkeypatch.setattr(leftovers, "clear", started.set)

    with pytest.raises(SystemExit):
        ui.main()

    assert started.wait(5)


def test_a_record_that_cannot_be_written_does_not_stop_the_trim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "file").write_bytes(b"")
    monkeypatch.setattr(leftovers, "RECORD", tmp_path / "file" / "trimming.json")
    ran = False
    with leftovers.working_in(tmp_path, never):
        ran = True

    assert ran
