import shutil
from pathlib import Path

import pytest

from vaquero import leftovers, macos, scenes


@pytest.fixture(autouse=True)
def fake_trash(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Overwrites and undo send files to the Trash; tests use a folder of their own instead of the user's Trash."""
    trash = tmp_path_factory.mktemp("Trash")

    def to_trash(path: str) -> str:
        target = trash / f"{len(list(trash.iterdir()))}-{Path(path).name}"
        shutil.move(path, target)
        return str(target)

    monkeypatch.setattr(macos, "trash", to_trash)
    return trash


@pytest.fixture(autouse=True)
def trim_record(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Trims note where they work in a record of the test's own, not the user's."""
    record = tmp_path_factory.mktemp("Support") / "trimming.json"
    monkeypatch.setattr(leftovers, "RECORD", record)
    return record


@pytest.fixture(autouse=True, scope="session")
def scene_model_cache(tmp_path_factory: pytest.TempPathFactory) -> None:
    """The scene change model is compiled into a folder of the tests' own, once a run."""
    scenes.COREML_CACHE = tmp_path_factory.mktemp("coreml")
