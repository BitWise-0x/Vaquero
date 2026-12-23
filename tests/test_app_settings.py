import errno
import os
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from vaquero import app as ui

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _ini(path: Path) -> QSettings:
    return QSettings(str(path), QSettings.Format.IniFormat)


def test_legacy_settings_copy_into_an_empty_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _ini(tmp_path / "old.ini")
    old.setValue("refs", "/Users/you/Pictures/People/Alex")
    old.setValue("threshold", 0.4)
    old.sync()
    monkeypatch.setattr(ui, "QSettings", lambda *_: _ini(tmp_path / "old.ini"))
    new = _ini(tmp_path / "new.ini")

    ui.migrate_settings(new)

    assert new.value("refs") == "/Users/you/Pictures/People/Alex"
    assert float(new.value("threshold")) == 0.4
    assert _ini(tmp_path / "new.ini").value("refs") == "/Users/you/Pictures/People/Alex"


def test_a_store_already_in_use_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old = _ini(tmp_path / "old.ini")
    old.setValue("refs", "old")
    old.sync()
    monkeypatch.setattr(ui, "QSettings", lambda *_: _ini(tmp_path / "old.ini"))
    new = _ini(tmp_path / "new.ini")
    new.setValue("refs", "current")

    ui.migrate_settings(new)

    assert new.value("refs") == "current"


def test_only_privacy_blocks_count_as_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """EPERM is macOS privacy control, fixed in System Settings; EACCES is file permissions, which Settings cannot
    fix, so it must not open the access walkthrough."""
    open_dir, locked, private = tmp_path / "open", tmp_path / "locked", tmp_path / "private"
    for d in (open_dir, locked, private):
        d.mkdir()
    locked.chmod(0)
    real_scandir = os.scandir

    def scandir(path: object) -> object:
        if Path(str(path)) == private:
            raise PermissionError(errno.EPERM, "Operation not permitted", str(path))
        return real_scandir(path)

    monkeypatch.setattr(ui.os, "scandir", scandir)
    try:
        assert ui.blocked_folders([open_dir, locked, private, tmp_path / "missing"]) == [private]
    finally:
        locked.chmod(0o755)


def test_header_icon_sweeps_until_stopped() -> None:
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    moving = ui.ScanIcon(64)
    assert moving.timer.isActive()
    moving.grab()  # paints a frame of the sweep
    moving.stop()
    assert not moving.timer.isActive()


def test_trim_options_default_to_hevc_standard_half_a_second(tmp_path: Path) -> None:
    from vaquero.settings import trim_options
    from vaquero.trim import Format, Search, TrimOptions

    assert trim_options(_ini(tmp_path / "s.ini")) == TrimOptions(Format.HEVC, Search.STANDARD, 0.5, None)


def test_trim_options_read_what_settings_stored(tmp_path: Path) -> None:
    from vaquero.settings import TRIM_FORMAT_KEY, TRIM_MARGIN_KEY, TRIM_SEARCH_KEY, trim_options
    from vaquero.trim import Format, Search

    s = _ini(tmp_path / "s.ini")
    s.setValue(TRIM_FORMAT_KEY, "h264")
    s.setValue(TRIM_SEARCH_KEY, "thorough")
    s.setValue(TRIM_MARGIN_KEY, 0.0)
    s.sync()

    got = trim_options(_ini(tmp_path / "s.ini"))

    assert (got.format, got.search, got.margin, got.folder) == (Format.H264, Search.THOROUGH, 0.0, None)


def test_trim_options_ignore_values_they_do_not_know(tmp_path: Path) -> None:
    from vaquero.settings import TRIM_FORMAT_KEY, TRIM_MARGIN_KEY, TRIM_SEARCH_KEY, TRIM_WHOLE_KEY, trim_options
    from vaquero.trim import TrimOptions

    s = _ini(tmp_path / "s.ini")
    s.setValue(TRIM_FORMAT_KEY, "prores")
    s.setValue(TRIM_SEARCH_KEY, "1")
    s.setValue(TRIM_MARGIN_KEY, 7)
    s.setValue(TRIM_WHOLE_KEY, 7)

    assert trim_options(s) == TrimOptions()


def test_the_trim_settings_save_what_is_picked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QApplication

    from vaquero.settings import SettingsDialog, trim_options
    from vaquero.trim import Format, Search

    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    window = ui.Window()
    try:
        dialog = SettingsDialog(window)
        dialog.trim_format.setCurrentIndex(dialog.trim_format.findData("h264"))
        dialog.trim_search.setCurrentIndex(dialog.trim_search.findData("fast"))
        dialog.trim_margin.setCurrentIndex(dialog.trim_margin.findData(1.0))

        got = trim_options(window.settings)

        assert (got.format, got.search, got.margin) == (Format.H264, Search.FAST, 1.0)
        assert SettingsDialog(window).trim_search.currentData() == "fast"  # reopened, it shows the saved choice

        assert (got.whole_shot, got.between) == (10.0, True) and dialog.trim_between.isEnabled()
        dialog.trim_whole.setCurrentIndex(dialog.trim_whole.findData(0.0))
        got = trim_options(window.settings)
        assert got.whole_shot == 0.0 and not dialog.trim_between.isEnabled() and dialog.trim_margin.isEnabled()
        assert SettingsDialog(window).trim_whole.currentData() == 0.0  # Off is kept, not read as unset
        dialog.trim_whole.setCurrentIndex(dialog.trim_whole.findData(20.0))
        dialog.trim_between.setChecked(False)
        got = trim_options(window.settings)
        assert got.whole_shot == 20.0 and not got.between
        assert dialog.trim_between.isEnabled() and not dialog.trim_margin.isEnabled()
        assert SettingsDialog(window).trim_whole.currentData() == 20.0
    finally:
        window.status_item.timer.stop()


def test_settings_fit_the_screen_and_scrolling_over_a_menu_does_not_change_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    from vaquero.settings import SettingsDialog

    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    app = QApplication.instance() or QApplication([])
    window = ui.Window()
    try:
        dialog = SettingsDialog(window)
        assert dialog.height() < window.screen().availableGeometry().height()
        before = dialog.trim_whole.currentIndex()
        for turn in (-120, 120):
            app.sendEvent(dialog.trim_whole, QWheelEvent(
                QPointF(5, 5), QPointF(5, 5), QPoint(), QPoint(0, turn), Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
            ))
            assert dialog.trim_whole.currentIndex() == before
    finally:
        window.status_item.timer.stop()


def test_the_trim_info_button_opens_the_trim_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QApplication, QGroupBox, QToolButton

    from vaquero import settings
    from vaquero.settings import SettingsDialog

    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    opened: list[str] = []
    monkeypatch.setattr(settings.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()))
    QApplication.instance() or QApplication([])
    window = ui.Window()
    try:
        trim_box = next(b for b in SettingsDialog(window).findChildren(QGroupBox) if b.title() == "Trim")
        (more,) = [b for b in trim_box.findChildren(QToolButton) if b.text() == "!"]
        more.click()

        assert opened == ["https://vaquero.bitwise0x.com/docs/trim/"]
        assert '<a href="{trim_url}">' in ui.HELP_HTML  # show_help fills in the same TRIM_URL
    finally:
        window.status_item.timer.stop()


def test_every_wrapped_line_in_settings_shows_in_full(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QApplication, QLabel

    from vaquero.settings import SettingsDialog

    ini = str(tmp_path / "vaquero.ini")
    monkeypatch.setattr(ui, "QSettings", lambda *_: QSettings(ini, QSettings.Format.IniFormat))
    QApplication.instance() or QApplication([])
    window = ui.Window()
    try:
        dialog = SettingsDialog(window)
        dialog.show()
        QApplication.processEvents()
        wrapped = [label for label in dialog.findChildren(QLabel) if label.wordWrap() and label.isVisible()]
        cut = [label.text() for label in wrapped if label.height() < label.heightForWidth(label.width())]
        dialog.close()

        assert len(wrapped) >= 4  # the Trim intro and its three hints at least
        assert cut == []
    finally:
        window.status_item.timer.stop()
