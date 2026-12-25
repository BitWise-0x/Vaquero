import gc
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QSettings, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from vaquero import app as ui

JOBS = 1000


def test_short_jobs_back_to_back_do_not_crash_or_leak(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The launch update check is a job that ends within milliseconds; its cleanup once segfaulted at random."""
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    qa = QApplication.instance() or QApplication([])
    w = ui.Window()
    left = [JOBS]

    def tick() -> None:
        if w.job is not None:
            return
        if left[0] == 0:
            qa.quit()
            return
        left[0] -= 1
        w._run(ui.TaskWorker(lambda progress, cancelled: None))

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(0)
    qa.exec()
    timer.stop()

    assert left[0] == 0
    gc.collect()
    assert not [o for o in gc.get_objects() if isinstance(o, ui.TaskWorker)]


def test_quit_asks_before_stopping_a_running_scan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    w = ui.Window()
    asked: list[str] = []
    monkeypatch.setattr(ui.QMessageBox, "exec", lambda box: asked.append(box.text()) or 0)  # closed: keep running
    job = ui.TaskWorker(lambda progress, cancelled: None)
    w.job, w.task = job, "a scan"

    event = QCloseEvent()
    w.closeEvent(event)
    w.cancel_job()

    assert asked == ["A scan is in progress.", "A scan is in progress."]
    assert not event.isAccepted()
    assert not job._cancel
    w.job = w.task = None


@pytest.mark.parametrize("next_job", [False, True])
def test_a_job_that_ends_while_cancel_asks_is_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, next_job: bool
) -> None:
    """Stop clicked after the job ended once left "Cancelling" on the status line, and stopped the next job."""
    w = _window(tmp_path, monkeypatch)
    ended = ui.TaskWorker(lambda progress, cancelled: None)
    following = ui.TaskWorker(lambda progress, cancelled: None)
    w.job, w.task = ended, "a copy"

    def finish_while_asking(box: ui.QMessageBox) -> int:
        w.status.setText("DONE")
        if next_job:  # the next job started from the ended one's handler
            w.job, w.task = following, "the trim"
        else:  # ended, its thread not yet released
            ended.ended = True
        return 0

    monkeypatch.setattr(ui.QMessageBox, "exec", finish_while_asking)
    monkeypatch.setattr(ui.QMessageBox, "clickedButton", lambda box: next(b for b in box.buttons() if b.text() == "Stop"))
    w.cancel_job()

    assert w.status.text() == "DONE"
    assert not ended._cancel and not following._cancel
    assert not w.stopping
    w.job = w.task = None


def test_scan_stays_off_without_a_face_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    w = ui.Window()
    w.packs = {}
    w._set_busy(False)  # a failed or cancelled model download ends here
    assert not w.scan_btn.isEnabled()


def test_a_second_job_does_not_start_while_one_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Changing the threshold during a move once re-enabled Round up, and a second transfer orphaned the first."""
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    w = ui.Window()
    running = ui.TaskWorker(lambda progress, cancelled: None)
    w.job, w.task = running, "a move"
    w.results = [ui.ScanResult(tmp_path / "a.jpg", "image", 0.99, 1, 1)]

    w.threshold.setValue(w.threshold.value() - 0.01)
    w._run(ui.TaskWorker(lambda progress, cancelled: None), "another move")

    assert not w.execute_btn.isEnabled()
    assert w.job is running and w.task == "a move"
    w.job = w.task = None


def test_a_task_that_raises_anything_ends_and_frees_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A KeyError once escaped TaskWorker: the thread never finished and quit hung for 30 s, then refused."""
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    qa = QApplication.instance() or QApplication([])
    w = ui.Window()

    def boom(progress: object, cancelled: object) -> None:
        raise KeyError("tag_name")

    w._run(ui.TaskWorker(boom), "the update check")
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(qa.quit)
    deadline.start(5000)
    poll = QTimer()
    poll.timeout.connect(lambda: w.job is None and qa.quit())
    poll.start(10)
    qa.exec()
    poll.stop()

    assert w.job is None
    assert w.status.text().startswith("Failed: Something went wrong")
    assert w.scan_btn.isEnabled() == bool(w.packs)


def _window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> "ui.Window":
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    return ui.Window()


class _OnMain(QObject):
    """A receiver living on the main thread: a queued call to a bare lambda would run on the worker's thread, which
    is already winding down, whereas the window's own handlers run on the main thread."""

    def __init__(self, fn: object) -> None:
        super().__init__()
        self.fn = fn

    def call(self, *args: object) -> None:
        self.fn(*args)  # type: ignore[operator]


def _wait_idle(w: "ui.Window", ms: int = 5000) -> None:
    qa = QApplication.instance()
    deadline = QTimer()
    deadline.setSingleShot(True)
    deadline.timeout.connect(qa.quit)
    deadline.start(ms)
    poll = QTimer()
    poll.timeout.connect(lambda: w.job is None and qa.quit())
    poll.start(10)
    qa.exec()
    poll.stop()
    deadline.stop()


def test_execute_is_enabled_after_a_scan_finishes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The finished handler runs while the job is still recorded; it must count as over."""
    w = _window(tmp_path, monkeypatch)
    w.scan_root = tmp_path
    hit = ui.ScanResult(tmp_path / "a.jpg", "image", 0.99, 1, 1)

    class Scan(ui.TaskWorker):
        def run(self) -> None:
            self._emit_end(self.finished, None)

    job = Scan(lambda progress, cancelled: None)
    handler = _OnMain(lambda _: w._on_finished([hit], False, 1, ""))
    job.finished.connect(handler.call, ui.QUEUED)
    w._run(job, "a scan")
    _wait_idle(w)

    assert w.execute_btn.isEnabled()
    assert w.scan_btn.isEnabled() == bool(w.packs)


def test_a_finished_handler_can_start_the_next_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The update check's handler starts the update download; that second job must not be refused."""
    w = _window(tmp_path, monkeypatch)
    ran: list[str] = []
    second = ui.TaskWorker(lambda progress, cancelled: ran.append("download"))
    first = ui.TaskWorker(lambda progress, cancelled: ran.append("check"))
    handler = _OnMain(lambda _: w._run(second, "the update download"))
    first.finished.connect(handler.call, ui.QUEUED)
    w._run(first)
    _wait_idle(w)
    _wait_idle(w)

    assert ran == ["check", "download"]


def test_a_failed_model_download_offers_try_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = _window(tmp_path, monkeypatch)
    calls: list[str] = []

    def fail(progress: object, cancelled: object) -> None:
        raise ui.RemoteError("could not reach GitHub: offline")

    w._run(ui.TaskWorker(fail), "the face model download", retry=lambda: calls.append("again"))
    _wait_idle(w)

    assert 'href="retry"' in w.status.text() and "could not reach GitHub" in w.status.text()
    w._on_status_link("retry")
    assert calls == ["again"]
    w._on_status_link("retry")  # used up: a second click does nothing
    assert calls == ["again"]


def test_a_job_keeps_the_mac_awake_only_while_it_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = _window(tmp_path, monkeypatch)
    w._run(ui.TaskWorker(lambda progress, cancelled: None), "a scan")
    assert w.activity is not None and w.activity.active
    _wait_idle(w)
    assert w.activity is None


def test_the_launch_update_check_waits_for_the_model_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading as th

    w = _window(tmp_path, monkeypatch)
    checks: list[bool] = []
    downloading = th.Event()  # the download runs until the check has been asked for, as the real one does
    w._run(ui.TaskWorker(lambda progress, cancelled: downloading.wait(5)), "the face model download")
    w.check_updates(quiet=True)  # busy: deferred
    monkeypatch.setattr(w, "check_updates", lambda quiet=False: checks.append(quiet))
    downloading.set()
    _wait_idle(w)

    assert checks == [True]


def test_a_folder_check_that_hangs_is_reported_not_waited_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading as th

    w = _window(tmp_path, monkeypatch)
    for edit in (w.refs, w.source, w.dest):
        edit.setText(str(tmp_path))
    release = th.Event()

    def stalled(named: object, current: list[str]) -> tuple[str, list[Path]]:
        current[0] = "Folder to scan"
        release.wait(5)
        return "", []

    monkeypatch.setattr(ui, "folder_problem", stalled)
    monkeypatch.setattr(ui, "PREFLIGHT_TIMEOUT_MS", 200)
    started: list[object] = []
    w._preflight("Scan", lambda *folders: started.append(folders))
    assert not w.scan_btn.isEnabled()
    qa = QApplication.instance()
    QTimer.singleShot(600, qa.quit)
    qa.exec()
    release.set()
    QTimer.singleShot(200, qa.quit)
    qa.exec()

    assert "Folder to scan is not responding" in w.status.text()
    assert not started  # the late answer is ignored
    assert w.scan_btn.isEnabled() == bool(w.packs)


def test_folder_problems_are_found_before_a_scan(tmp_path: Path) -> None:
    ok = tmp_path / "ok"
    ok.mkdir()
    named = {"Reference face": ok, "Folder to scan": ok, "Destination": tmp_path / "new"}
    assert ui.folder_problem(named, [""]) == ("", [])
    assert ui.folder_problem({**named, "Folder to scan": tmp_path / "nope"}, [""])[0] == "Folder to scan: not a folder"
    gone = {**named, "Destination": Path("/Volumes/NoSuchDriveXYZ/out")}
    assert "NoSuchDriveXYZ is not connected" in ui.folder_problem(gone, [""])[0]
    same = {**named, "Destination": ok}
    assert ui.folder_problem(same, [""])[0] == "Destination must differ from the folder being scanned"
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        assert "no permission to add files" in ui.folder_problem({**named, "Destination": locked}, [""])[0]
    finally:
        locked.chmod(0o755)


def test_the_move_summary_points_out_replaced_and_kept_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    w = ui.Window()
    caplog.set_level("INFO", logger="vaquero")

    w._on_transfer_finished(ui.TransferCounts(5, 0, 0, replaced=2, kept=1), False, "")

    warned = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert any(m.startswith("2 existing files replaced: the old ones are in the Trash") for m in warned)
    assert any(m.startswith("1 existing file could not go to the Trash and stayed") for m in warned)
    assert "move done: 5 moved, 2 replaced, 1 kept beside the new file, 0 failed" in caplog.text


def test_a_quit_from_macos_does_not_quit_again_from_the_close(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A Dock Quit or logout closed the window inside Qt's own quit; the second quit made AppKit end the process on
    the spot, and PySide crashed tearing down the widgets."""
    from PySide6.QtCore import QEvent

    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    app = QApplication.instance() or QApplication([])
    quits: list[bool] = []
    monkeypatch.setattr(ui.QApplication, "quit", staticmethod(lambda: quits.append(True)))
    w = ui.Window()

    w.eventFilter(app, QEvent(QEvent.Type.Quit))
    w.close()
    assert quits == []

    w.show()
    w.quit_app()
    assert quits == [True]


def test_matches_list_fills_while_the_scan_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each match shows as the scan reports it, best first; files under the threshold do not."""
    w = _window(tmp_path, monkeypatch)
    w.scan_root = tmp_path
    w.threshold.setValue(0.35)
    for i, score in enumerate((0.5, 0.1, 0.9)):
        w._on_progress(i + 1, 3, ui.ScanResult(tmp_path / f"{i}.jpg", "image", score, 1, 1), 2)

    rows = [w.match_list.item(row, 1).text() for row in range(w.match_list.rowCount())]
    assert rows == ["0.900", "0.500"]
    assert w.match_list.item(0, 2).text() == "1/2"


def test_a_live_match_goes_into_place_without_sorting_the_whole_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full sort per match held the window up for a minute over 2,000 matches."""
    w = _window(tmp_path, monkeypatch)
    w.scan_root = tmp_path
    w.threshold.setValue(0.35)
    compares = 0
    less = ui._Cell.__lt__

    def counted(a: ui._Cell, b: ui._Cell) -> bool:
        nonlocal compares
        compares += 1
        return less(a, b)

    monkeypatch.setattr(ui._Cell, "__lt__", counted)
    found = [(f"{0.4 + i * 7919 % 500 / 1000:.3f}", f"{i:03}.jpg") for i in range(500)]
    for i, (score, name) in enumerate(found):
        w._on_progress(i + 1, 500, ui.ScanResult(tmp_path / name, "image", float(score), 1, 1), 2)

    rows = [(w.match_list.item(r, 1).text(), w.match_list.item(r, 4).text()) for r in range(w.match_list.rowCount())]
    assert rows == sorted(found, reverse=True)
    assert compares < 500 * 20


@pytest.mark.parametrize("others", [0, 1])
def test_moved_matches_stay_listed_where_they_went(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, others: int
) -> None:
    """A move once emptied the list, while the count kept its old number when every scanned file had matched."""
    source, dest = tmp_path / "source", tmp_path / "dest"
    source.mkdir()
    (source / "a.jpg").write_bytes(b"a")
    w = _window(tmp_path, monkeypatch)
    w.journal = tmp_path / "moves.csv"
    w.scan_root = source
    w.threshold.setValue(0.35)
    w.transfer_move.setChecked(True)
    w._on_finished(
        [ui.ScanResult(source / "a.jpg", "image", 0.5, 1, 1)]
        + [ui.ScanResult(source / f"other{i}.jpg", "image", 0.1, 1) for i in range(others)],
        False, 1, "",
    )

    def listed() -> list[str]:
        return [w.match_list.url_at(row).toLocalFile() for row in range(w.match_list.rowCount())]

    w._execute(source, source, dest)
    _wait_idle(w)

    assert (dest / "a.jpg").exists()
    assert listed() == [str(dest / "a.jpg")]
    assert w.found.text() == f"Matches found: {ui.status_value('1')}"
    assert not w._matches()
    assert not w.execute_btn.isEnabled()

    w.threshold.setValue(0.6)
    assert listed() == []
    w.threshold.setValue(0.35)
    assert listed() == [str(dest / "a.jpg")]

    undo = ui.UndoWorker(ui.last_run(w.journal), w.journal)
    undo.finished.connect(w._on_undo_finished, ui.QUEUED)
    w._run(undo, "the undo")
    _wait_idle(w)

    assert listed() == [str(source / "a.jpg")]
    assert w.execute_btn.isEnabled()
