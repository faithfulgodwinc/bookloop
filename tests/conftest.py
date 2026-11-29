"""Test fixtures: every test gets a fresh copy of the seeded demo database."""
import io
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import config, db, ml, services  # noqa: E402


@pytest.fixture(scope="session")
def template_db(tmp_path_factory) -> Path:
    path = tmp_path_factory.mktemp("tpl") / "bookloop.db"
    orig = config.DB_PATH
    config.DB_PATH = path
    try:
        db.init_db(force=True, mode="demo")
    finally:
        config.DB_PATH = orig
    return path


@pytest.fixture()
def fresh_db(template_db, tmp_path, monkeypatch):
    path = tmp_path / "bookloop.db"
    shutil.copy(template_db, path)
    monkeypatch.setattr(config, "DB_PATH", path)
    monkeypatch.setattr(config, "UPLOADS_DIR", tmp_path / "uploads")
    services.invalidate_caches()
    services._last_maintenance["t"] = 0.0
    yield path
    services.invalidate_caches()


@pytest.fixture()
def png_bytes():
    from PIL import Image

    def make(color=(20, 120, 60), size=(300, 400)):
        buf = io.BytesIO()
        Image.new("RGB", size, color).save(buf, "PNG")
        return buf.getvalue()
    return make


@pytest.fixture()
def no_models(monkeypatch):
    monkeypatch.setattr(ml, "load_model", lambda name: None)


def user(uid):
    return services.get_user(uid)


BEST = {"q_cover": "Intact", "q_spine": "Yes", "q_missing_pages": "None", "q_writing": "None",
        "q_water": "None", "q_readable": "Yes"}
WORST = {"q_cover": "Missing", "q_spine": "Split",
         "q_missing_pages": "More than 5 or a full chapter", "q_writing": "Heavy pen",
         "q_water": "Warped or mouldy", "q_readable": "No"}
