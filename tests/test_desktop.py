"""The desktop layer: menu bar icon, Dock and menu bar presence, closing and quitting, undo from the window,
the Settings window, the log's links, and moving the app into Applications."""

import os
import plistlib
import subprocess
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtWidgets import QApplication

from vaquero import access, menubar, trim
from vaquero import app as ui
from vaquero.engine import Transfer, transfer_matches


def bright_is_the_person(_matcher, frame) -> list[trim.Look]:
    return [trim.Look(1.0, np.zeros(4), np.zeros(1))] if frame.mean() > 100 else []


@pytest.fixture
def w(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> "ui.Window":
    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    window = ui.Window()
    window.journal = tmp_path / "moves.csv"
    yield window
    window.status_item.timer.stop()


def touch(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_progress_view_draws_an_amber_bar_and_a_short_line() -> None:
    assert menubar.progress_text("scan", 1225, 2486) == "Scanning 1,225 of 2,486"
    assert menubar.progress_text("download", 120_400_000, 288_621_354) == "Downloading 120 of 289 MB"
    assert menubar.progress_text("move", 3, 6) == "Moving 3 of 6"
    assert menubar.progress_text("trim", 345, 1000) == "Trimming 34%"
    assert menubar.fraction(5, 0) == 0.0 and menubar.fraction(300, 200) == 1.0
    QApplication.instance() or QApplication([])
    view = menubar.ProgressView()
    # the longest likely lines fit beside the time left without being cut: whole, or without their verb
    from PySide6.QtGui import QFont, QFontMetrics

    font = QFont(view.font())
    font.setPointSizeF(menubar.ProgressView.TEXT_PT)
    metrics = QFontMetrics(font)
    room = view.WIDTH - view.INSET - view.RIGHT - metrics.horizontalAdvance("59 min left") - 12
    for line in ("Downloading 288 of 289 MB", "Scanning 123,456 of 987,654", "Copying 98,765 of 98,765"):
        view.line = line
        assert "…" not in view.fit_line(metrics, room), line
        assert view.fit_line(metrics, room).endswith(line.split(" ", 1)[1])
    view.show_state(0.25, "Scanning 50 of 200", "2 min left", dark=True)
    img = view.grab().toImage()
    v = menubar.ProgressView
    bar_w = v.WIDTH - v.INSET - v.RIGHT - v.PCT_W - v.GAP
    y = (v.BAR_Y + v.BAR_H // 2) * img.width() // v.WIDTH
    scale = img.width() / v.WIDTH
    filled = img.pixelColor(int((v.INSET + bar_w * 0.1) * scale), y)
    empty = img.pixelColor(int((v.INSET + bar_w * 0.9) * scale), y)
    assert filled.name() == ui.theme.SIGNAL  # filled in the accent up to 25%
    assert empty.name() != ui.theme.SIGNAL


def test_icon_sweeps_while_working_and_holds_still_otherwise(w: "ui.Window") -> None:
    item = w.status_item
    assert len(item.frames) == menubar.SWEEP_FRAMES + menubar.HOLD_FRAMES
    assert item.still.isMask()  # idle: a template macOS tints for the menu bar
    assert not any(icon.isMask() for icon in item.frames)  # working: drawn in color, the amber line included
    mid = item.frames[menubar.SWEEP_FRAMES // 2].pixmap(36, 36).toImage()
    colors = {mid.pixelColor(x, y).name() for x in range(36) for y in range(36) if mid.pixelColor(x, y).alpha() > 200}
    assert any(c.startswith("#e") or c.startswith("#f") for c in colors - {"#ffffff"})  # amber in the frame
    item.set_working(True)
    assert item.working
    item.set_working(False)
    assert not item.working


def test_menu_follows_the_running_job(w: "ui.Window") -> None:
    w.job, w.task = ui.TaskWorker(lambda p, c: None), "a scan"
    w.progress_state = ("scan", 30, 120, "2 min left")
    w.status.setText("Scanned: <b>30 of 120</b>")
    item = w.status_item
    item.refresh()

    assert item.progress_action.isVisible() and not item.status_action.isVisible()
    view = item.progress_view
    assert (view.frac, view.line, view.left) == (0.25, "Scanning 30 of 120", "2 min left")
    assert item.cancel_action.isEnabled() and not item.scan_action.isEnabled()
    w.job = w.task = None
    w._done("scanned 120, 6 matches at threshold 0.35 (1 to review)", short="6 matches in 120 files")
    item.refresh()
    assert item.status_action.isVisible() and not item.progress_action.isVisible()
    assert item.status_action.text() == "6 matches in 120 files"  # short: one line of the menu


def test_time_left() -> None:
    assert ui.time_left(2, 10, 100) == ""  # too early to tell
    assert ui.time_left(30, 50, 100) == " · under a minute left"
    assert ui.time_left(60, 10, 100) == " · about 9 min left"
    assert ui.time_left(600, 10, 100) == " · about 1.5 h left"
    assert ui.time_left(60, 100, 100) == ""
    assert ui.time_left(60, 10, 100, short=True) == "9 min left"
    assert ui.time_left(30, 50, 100, short=True) == "under a minute left"


def test_time_left_follows_the_slowest_lane() -> None:
    # the photos are done; the 126 videos left go at the video lane's pace, not the photos'
    lanes = ((512, 512), (48, 174))
    assert ui.time_left(225, 560, 686, lanes=lanes) == " · about 10 min left"
    assert ui.time_left(225, 560, 686) == " · under a minute left"  # the overall pace hides them
    assert ui.time_left(30, 200, 686, lanes=((200, 512), (0, 174))) == ""  # no video done yet: no pace for them


def test_menu_lines_are_short() -> None:
    from vaquero.logs import shorten

    assert shorten("6 matches in 2,486 files") == "6 matches in 2,486 files"
    long = "Failed: could not reach GitHub: [Errno 8] nodename nor servname provided"
    assert len(shorten(long)) <= 44 and shorten(long).endswith("…")
    assert ui.plural(1, "match") == "1 match" and ui.plural(2486, "file") == "2,486 files"


def test_closing_with_the_menu_bar_icon_keeps_vaquero_running(w: "ui.Window", monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w.status_item.tray, "isVisible", lambda: True)
    w.show()
    assert w.close() is False
    assert not w.isVisible()
    quits: list[bool] = []
    monkeypatch.setattr(ui.QApplication, "quit", lambda: quits.append(True))
    w.quit_app()
    assert quits == [True]


def test_a_quit_from_macos_is_not_turned_into_a_hide(w: "ui.Window", monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtCore import QEvent

    monkeypatch.setattr(w.status_item.tray, "isVisible", lambda: True)
    w.eventFilter(QApplication.instance(), QEvent(QEvent.Type.Quit))
    assert w.quitting


def test_dock_and_menu_bar_are_never_both_off(w: "ui.Window") -> None:
    w.set_presence(dock=False, menu_bar=False)
    assert w.dock_shown()
    w.set_presence(dock=False, menu_bar=True)
    assert not w.dock_shown() and w.menu_bar_shown()
    w.set_presence(dock=True, menu_bar=False)
    assert w.dock_shown() and not w.menu_bar_shown()


def test_undo_from_the_window_brings_moved_results_back(w: "ui.Window", tmp_path: Path) -> None:
    a = touch(tmp_path / "src" / "a.jpg", b"aaa")
    b = touch(tmp_path / "src" / "b.jpg", b"bbb")
    transfer_matches([a, b], tmp_path / "dest", w.journal)
    assert w.undo_text() == "Undo Move of 2 Files"
    w.dropped = [ui.ScanResult(a, "image", 0.9, 1, 1)]

    from vaquero.engine import last_run, undo_run

    counts = undo_run(last_run(w.journal), w.journal)
    w._on_undo_finished(counts, False)

    assert [r.path for r in w.results] == [a]
    assert w.undo_text() == ""


def test_undo_text_for_a_copy(w: "ui.Window", tmp_path: Path) -> None:
    transfer_matches([touch(tmp_path / "src" / "a.jpg")], tmp_path / "dest", w.journal, mode=Transfer.COPY)
    assert w.undo_text() == "Undo Copy of 1 File"


def test_settings_window_keeps_one_of_dock_and_menu_bar(w: "ui.Window") -> None:
    from vaquero.settings import SettingsDialog

    dialog = SettingsDialog(w)
    dialog.dock.setChecked(False)
    assert dialog.menu_bar.isChecked()
    dialog.menu_bar.setChecked(False)
    assert dialog.dock.isChecked()
    assert w.dock_shown()
    assert not dialog.login.isEnabled()  # from source: no app bundle to register


def test_folder_states(tmp_path: Path) -> None:
    assert access.folder_state(str(tmp_path)) == access.FolderState.OK
    assert access.folder_state("") == access.FolderState.NOT_SET
    assert access.folder_state(str(tmp_path / "nope")) == access.FolderState.MISSING
    assert access.folder_state("/Volumes/NoSuchDriveXYZ/p") == access.FolderState.NOT_CONNECTED
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        assert access.folder_state(str(locked)) == access.FolderState.NO_PERMISSION
    finally:
        locked.chmod(0o755)


def test_where_the_app_should_not_stay() -> None:
    assert "temporary copy" in access.move_offer_reason(Path("/private/var/folders/x/T/AppTranslocation/A/d/Vaquero.app"))
    assert "Downloads" in access.move_offer_reason(Path.home() / "Downloads" / "Vaquero.app")
    assert access.move_offer_reason(Path("/Applications/Vaquero.app")) is None


def test_moving_into_applications_replaces_an_older_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    apps = tmp_path / "Applications"
    apps.mkdir()
    monkeypatch.setattr(access, "applications_folder", lambda: apps)
    new = tmp_path / "Downloads" / "Vaquero.app"
    (new / "Contents").mkdir(parents=True)
    with (new / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump({"CFBundleShortVersionString": "2.0.0"}, fh)
    (apps / "Vaquero.app" / "Contents").mkdir(parents=True)
    subprocess.run(["xattr", "-w", "com.apple.quarantine", "0081;0;Safari;", str(new)], check=True)

    moved = access.move_to_applications(new)

    assert moved == apps / "Vaquero.app"
    with (moved / "Contents" / "Info.plist").open("rb") as fh:
        assert plistlib.load(fh)["CFBundleShortVersionString"] == "2.0.0"
    attrs = subprocess.run(["xattr", str(moved)], capture_output=True, text=True).stdout
    assert "com.apple.quarantine" not in attrs


def test_log_links_open_reveal_and_point_near_what_is_gone(w: "ui.Window", tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    photo = touch(tmp_path / "a.jpg")
    opened: list[str] = []
    revealed: list[list[str]] = []
    monkeypatch.setattr(ui.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    monkeypatch.setattr(ui.subprocess, "run", lambda cmd, check=False: revealed.append(cmd))

    w._open_link(QUrl.fromLocalFile(str(photo)))
    w._open_link(QUrl.fromLocalFile(str(photo)), reveal=True)
    w._open_link(QUrl.fromLocalFile(str(tmp_path / "gone" / "b.jpg")))
    w._open_link(QUrl.fromLocalFile("/Volumes/NoSuchDriveXYZ/c.jpg"))

    assert opened == [str(photo)]
    assert revealed == [["open", "-R", str(photo)]]
    assert "NoSuchDriveXYZ, which is not connected" in w.status.text()


def test_menus_exist_with_their_shortcuts(w: "ui.Window") -> None:
    titles = [m.title() for m in w.menuBar().findChildren(ui.QMenu)]
    for title in ("File", "Edit", "Window", "Help"):
        assert title in titles
    assert w.scan_menu_action.shortcut().toString() == "Ctrl+R"
    assert w.cancel_menu_action.shortcut().toString() == "Ctrl+."


def test_the_quit_button_quits_even_with_the_menu_bar_icon(w: "ui.Window", monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(w.status_item.tray, "isVisible", lambda: True)
    quits: list[bool] = []
    monkeypatch.setattr(ui.QApplication, "quit", lambda: quits.append(True))
    w.show()
    w.quit_btn.click()
    assert quits == [True]


def test_right_click_on_a_log_link_offers_open_show_and_copy(w: "ui.Window", tmp_path: Path) -> None:
    from PySide6.QtCore import QPoint

    photo = touch(tmp_path / "a.jpg")
    w.log_view.setHtml(f'<a href="{QUrl.fromLocalFile(str(photo)).toString()}">a.jpg</a>')
    w.log_view.resize(400, 200)
    w.show()
    QApplication.processEvents()

    texts = [a.text() for a in w.log_view.link_menu(QPoint(8, 8)).actions() if not a.isSeparator()]

    assert texts[:3] == ["Open", "Show in Finder", "Copy Path"]
    plain = [a.text() for a in w.log_view.link_menu(QPoint(390, 190)).actions() if not a.isSeparator()]
    assert "Open" not in plain


def test_the_status_line_in_the_menu_opens_the_window(w: "ui.Window", monkeypatch: pytest.MonkeyPatch) -> None:
    shown: list[bool] = []
    monkeypatch.setattr(w, "show_window", lambda: shown.append(True))
    item = menubar.StatusItem(w, ui.asset)
    assert item.status_action.isEnabled()  # full contrast, not dimmed
    item.status_action.trigger()
    assert shown == [True]


def test_a_move_draws_one_progress_bar_while_lines_are_logged_below_it(w: "ui.Window") -> None:
    import time

    w.transfer_mode = Transfer.MOVE
    w.job_started = time.monotonic()
    w._on_transfer_progress(0, 3)
    for done in range(1, 4):
        w._append_log(f"line {done}", False)
        w._on_transfer_progress(done, 3)

    lines = w.log_view.toPlainText().splitlines()
    assert sum("of 3 files" in line for line in lines) == 1
    assert "3 of 3 files" in lines[-4]
    assert lines[-3:] == ["line 1", "line 2", "line 3"]


def test_the_result_counts_photo_and_video_matches(w: "ui.Window", tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from vaquero.engine import ScanResult

    w.scan_root = tmp_path
    results = [
        ScanResult(tmp_path / "a.jpg", "image", 0.7, 1, 3),
        ScanResult(tmp_path / "b.mov", "video", 0.7, 1, 3),
        ScanResult(tmp_path / "c.jpg", "image", 0.7, 1, 3),
        ScanResult(tmp_path / "d.jpg", "image", 0.05, 1, 0),
    ]
    with caplog.at_level(logging.INFO, logger=ui.log.name):
        w._on_finished(results, False, 3, "")

    assert "scan done: 3 matches (2 photos, 1 video) of 4 files" in caplog.messages


def test_matches_go_in_the_list_not_the_log(w: "ui.Window", tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    import logging

    from vaquero.engine import ScanResult

    w.scan_root = tmp_path
    results = [
        ScanResult(tmp_path / "a.jpg", "image", 0.40, 1, 3),
        ScanResult(tmp_path / "b.mov", "video", 0.70, 1, 28),
        ScanResult(tmp_path / "c.jpg", "image", 0.05, 1, 0),
    ]
    with caplog.at_level(logging.INFO, logger=ui.log.name):
        w._on_finished(results, False, 29, "")

    rows = [[w.match_list.item(r, c).text() for c in range(5)] for r in range(w.match_list.rowCount())]
    assert rows == [["match", "0.700", "28/29", "video", "b.mov"], ["review", "0.400", "3/29", "image", "a.jpg"]]
    assert not [m for m in caplog.messages if m.startswith(("match ", "review "))]
    w.match_list.sortByColumn(2, ui.Qt.SortOrder.AscendingOrder)
    assert [w.match_list.item(r, 2).text() for r in range(2)] == ["3/29", "28/29"]  # by count, not as text
    for col, first in ((0, "match"), (1, "0.400"), (3, "image"), (4, "a.jpg")):
        w.match_list.sortByColumn(col, ui.Qt.SortOrder.AscendingOrder)
        assert w.match_list.item(0, col).text() == first
    w.threshold.setValue(0.5)
    assert w.match_list.rowCount() == 1


def test_refilling_the_matches_list_does_not_measure_every_row_per_cell(
    w: "ui.Window", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The end of a scan, or a new threshold, refills the list: 530 matches once held the window for 25 s."""
    measured: list[int] = []
    size_hint = ui.MatchList.sizeHintForColumn
    monkeypatch.setattr(
        ui.MatchList, "sizeHintForColumn", lambda self, col: measured.append(col) or size_hint(self, col), raising=False
    )
    matches = [ui.ScanResult(tmp_path / f"{i}.jpg", "image", 0.4 + i / 1000, 1, 1) for i in range(60)]
    matches_list = ui.MatchList()
    matches_list.show()
    for r in matches:
        matches_list.add_match(r, 0.35, 1, tmp_path)
    QApplication.processEvents()
    measured.clear()
    matches_list.show_matches(matches, 0.35, 1, tmp_path)
    QApplication.processEvents()

    assert 0 < len(measured) < len(matches)
    assert [matches_list.item(row, 4).text() for row in (0, 59)] == ["59.jpg", "0.jpg"]
    header = matches_list.horizontalHeader()
    assert header.sectionResizeMode(0) == ui.QHeaderView.ResizeMode.ResizeToContents


def test_right_click_on_a_match_offers_open_show_and_copy(w: "ui.Window", tmp_path: Path) -> None:
    from vaquero.engine import ScanResult

    w.scan_root = tmp_path
    w._on_finished([ScanResult(touch(tmp_path / "a.jpg"), "image", 0.7, 1, 3)], False, 3, "")
    opened: list[str] = []
    w.match_list.open_requested.disconnect()
    w.match_list.open_requested.connect(lambda url: opened.append(url.toLocalFile()))

    menu = w.match_list.row_menu(0)
    assert [a.text() for a in menu.actions()] == ["Open", "Show in Finder", "Copy Path"]
    menu.actions()[0].trigger()
    assert opened == [str(tmp_path / "a.jpg")]


def wait_until(done, seconds: float = 30) -> None:
    import time

    deadline = time.monotonic() + seconds
    while not done() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.02)


def _clip(path: Path) -> Path:
    import cv2
    import numpy as np

    path.parent.mkdir(parents=True, exist_ok=True)
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 12, (64, 64))
    for i in range(36):
        out.write(np.full((64, 64, 3), 220 if 12 <= i < 24 else 20, np.uint8))
    out.release()
    return path


def _round_up(w: "ui.Window", tmp_path: Path, trim_on: bool) -> tuple[Path, Path]:
    from vaquero.engine import ScanResult

    src, dest = tmp_path / "src", tmp_path / "dest"
    dest.mkdir()
    video, photo = _clip(src / "clip.mp4"), touch(src / "a.jpg")
    w.scan_matcher, w.scan_person = object(), "Anna"  # type: ignore[assignment]
    w.results = [ScanResult(video, "video", 0.7, 1, 3), ScanResult(photo, "image", 0.7, 1, 3)]
    w.transfer_copy.setChecked(True)
    w.trim_videos.setChecked(trim_on)
    w._execute(tmp_path / "refs", src, dest)
    wait_until(lambda: not w.busy and "DONE" in w.status.text())
    return src, dest


def test_round_up_trims_the_videos_it_placed(
    w: "ui.Window", tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging


    monkeypatch.setattr(trim, "_looks", bright_is_the_person)
    with caplog.at_level(logging.INFO, logger=ui.log.name):
        src, dest = _round_up(w, tmp_path, trim_on=True)

    assert (dest / "clip.mp4").is_file() and (dest / "clip.Anna.mp4").is_file()
    assert not (src / "clip.Anna.mp4").exists()  # trimmed beside the placed copy, not the original
    assert any(m.startswith("trim done: 1 trimmed, 0 without Anna, 0 failed") for m in caplog.messages)
    assert "copied 2" in w.status.text() and "trimmed 1 of 1 video" in w.status.text()


def test_round_up_trims_nothing_with_trim_off(w: "ui.Window", tmp_path: Path) -> None:
    _, dest = _round_up(w, tmp_path, trim_on=False)

    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg", "clip.mp4"]
    assert "trimmed" not in w.status.text()


def _dialogs(w: "ui.Window") -> list[str]:
    return [f"{b.text()}: {b.informativeText()}" for b in w.findChildren(ui.QMessageBox) if b.isVisible()]


def test_a_round_up_that_never_started_says_why_and_no_done_line(
    w: "ui.Window", caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    from vaquero.engine import TransferCounts

    w.transfer_mode = Transfer.COPY
    with caplog.at_level(logging.INFO, logger=ui.log.name):
        w._on_transfer_finished(TransferCounts(0, 0), False, "/Out has 1.0 GB free and the files need 9.0 GB")

    assert "NOT STARTED" in w.status.text() and "/Out has 1.0 GB free" in w.status.text()
    assert "copied 0" not in w.status.text() and "DONE" not in w.status.text()
    assert "copy done" not in caplog.text
    assert _dialogs(w) == ["Round up not started: /Out has 1.0 GB free and the files need 9.0 GB."]
    assert w.menu_status.startswith("Round up not started: /Out has 1.0 GB free")  # the reason, not "Copied 0 files"


def test_a_round_up_stopped_part_way_says_why_and_what_it_did(w: "ui.Window") -> None:
    from vaquero.engine import TransferCounts

    w.transfer_mode = Transfer.COPY
    w._on_transfer_finished(TransferCounts(3, 1), False, "/Out is no longer available")

    assert "STOPPED" in w.status.text() and "copied 3" in w.status.text()
    (dialog,) = _dialogs(w)
    assert dialog.startswith("Round up stopped: /Out is no longer available.\n\nCopied 3")


def test_a_folder_problem_says_which_job_did_not_start(w: "ui.Window", tmp_path: Path) -> None:
    refs, src = tmp_path / "refs", tmp_path / "src"
    refs.mkdir()
    w.refs.setText(str(refs))
    w.source.setText(str(src))  # missing
    w.dest.setText(str(tmp_path / "out"))
    w._preflight("Scan", lambda *folders: pytest.fail("started with a missing folder"))
    wait_until(lambda: w.pending_check is None)

    assert "NOT STARTED" in w.status.text() and "Folder to scan: not a folder" in w.status.text()
    assert _dialogs(w) == ["Scan not started: Folder to scan: not a folder."]


def test_round_up_with_no_matches_says_why(w: "ui.Window", tmp_path: Path) -> None:
    from vaquero.engine import ScanResult

    w.execute()
    assert "Scan first" in w.status.text()
    w.results = [ScanResult(tmp_path / "a.jpg", "image", 0.1, 1, 1)]
    w.execute()
    assert "No matches at threshold" in w.status.text()


def test_a_job_the_user_started_that_fails_shows_a_dialog(w: "ui.Window") -> None:
    w.task = "the face model download"
    w._on_failed("the server answered 503")

    assert _dialogs(w) == ["Face model download failed: the server answered 503"]


def test_a_dialog_shows_a_path_with_markup_as_text(w: "ui.Window") -> None:
    w.task = "a scan"
    w._on_failed("<b>/Volumes/x</b> is gone")

    (box,) = [b for b in w.findChildren(ui.QMessageBox) if b.isVisible()]
    assert box.textFormat() == ui.Qt.TextFormat.PlainText and box.informativeText() == "<b>/Volumes/x</b> is gone"


def test_a_quiet_check_that_fails_shows_no_dialog(w: "ui.Window") -> None:
    w.task = None
    w._on_failed("offline")

    assert _dialogs(w) == []


def test_trim_stops_before_a_video_with_no_room_for_its_trim(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setattr(ui, "space_reserve", lambda folder: 1 << 60)
    job = ui.TrimWorker(object(), [_clip(tmp_path / "a.mp4")], "Anna", 0.35, trim.TrimOptions())  # type: ignore[arg-type]
    got: list[object] = []
    job.finished.connect(lambda counts, cancelled: got.append(counts))
    job.run()

    (counts,) = got
    assert counts.trimmed == 0 and "kept to spare" in counts.stopped
    assert not (tmp_path / "a.Anna.mp4").exists()


def test_a_video_that_cannot_be_trimmed_does_not_stop_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setattr(trim, "_looks", bright_is_the_person)
    good = _clip(tmp_path / "good.mp4")
    job = ui.TrimWorker(object(), [tmp_path / "gone.mp4", good], "Anna", 0.35, trim.TrimOptions())  # type: ignore[arg-type]
    got: list[object] = []
    job.finished.connect(lambda counts, cancelled: got.append((counts, cancelled)))
    job.run()

    assert got == [(ui.TrimCounts(trimmed=1, empty=0, failed=1, total=2), False)]
    assert (tmp_path / "good.Anna.mp4").is_file()


def test_round_up_trims_only_videos_it_placed_and_not_twice(
    w: "ui.Window", tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vaquero.engine import Outcome

    monkeypatch.setattr(trim, "_looks", bright_is_the_person)
    src, dest = _round_up(w, tmp_path, trim_on=True)
    assert (dest / "clip.Anna.mp4").is_file()

    wait_until(lambda: w.job is None)
    w.status.setText("")
    w._execute(tmp_path / "refs", src, dest)  # the same matches again: already there
    wait_until(lambda: w.job is None and "already there" in w.status.text())
    assert "already there" in w.status.text()
    assert sorted(p.name for p in dest.iterdir()) == ["a.jpg", "clip.Anna.mp4", "clip.mp4"]

    job = ui.TransferWorker([], dest, w.journal, ui.Conflict.KEEP_BOTH, Transfer.MOVE)
    placed = _clip(dest / "other.mp4")
    job.outcomes = {src / "other.mp4": Outcome("failed: already there, the original could not be removed", str(placed))}
    assert not w._trim_placed(job)


def test_a_cancelled_round_up_trims_nothing(w: "ui.Window", tmp_path: Path) -> None:
    from vaquero.engine import Outcome, TransferCounts

    w.scan_matcher, w.scan_person, w.trim_after = object(), "Anna", True  # type: ignore[assignment]
    w.transfer_mode = Transfer.COPY
    job = ui.TransferWorker([], tmp_path, w.journal, ui.Conflict.KEEP_BOTH, Transfer.COPY)
    job.outcomes = {tmp_path / "src" / "clip.mp4": Outcome("copied", str(_clip(tmp_path / "clip.mp4")))}
    job.ended = True  # as its finished signal leaves it
    w.job = job
    w._on_transfer_finished(TransferCounts(1, 0), True, "")

    assert not w.busy and "CANCELLED" in w.status.text()


def test_a_failed_trim_pass_keeps_the_round_up_summary(w: "ui.Window") -> None:

    w.job = ui.TrimWorker(object(), [], "Anna", 0.35, trim.TrimOptions())  # type: ignore[arg-type]
    w.round_up_summary = "copied 2, 0 failed"
    w._on_failed("boom")

    assert "copied 2, 0 failed; trim boom" in w.status.text()
