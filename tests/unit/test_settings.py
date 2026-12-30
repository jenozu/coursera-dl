import json

import pytest

from coursera_app.errors import SettingsError
from coursera_app.settings import Settings, load_settings, save_settings

pytestmark = pytest.mark.unit


def test_defaults(tmp_path):
    """No file, no env: download_dir == 'downloads'."""
    s = load_settings(tmp_path / "missing.json", env={})
    assert s == Settings()
    assert s.download_dir == "downloads"


def test_file_values_used(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"download_dir": "D:/courses", "default_types": ["pdf"], "x": 1}))
    s = load_settings(p, env={})
    assert s.download_dir == "D:/courses" and s.default_types == ["pdf"]


def test_env_overrides_file(tmp_path):
    """COURSERA_DOWNLOAD_DIR beats settings.json."""
    p = tmp_path / "settings.json"
    p.write_text(json.dumps({"download_dir": "from-file"}))
    assert load_settings(p, env={"COURSERA_DOWNLOAD_DIR": "from-env"}).download_dir == "from-env"


def test_corrupt_file_gives_defaults(tmp_path):
    p = tmp_path / "settings.json"
    p.write_text("{nope")
    assert load_settings(p, env={}) == Settings()


def test_rejects_unwritable_download_dir(tmp_path):
    """save_settings raises for a path that cannot be created or written."""
    blocker = tmp_path / "a-file"
    blocker.write_text("x")
    with pytest.raises(SettingsError):
        save_settings(Settings(download_dir=str(blocker / "sub")), tmp_path / "settings.json")
    assert not (tmp_path / "settings.json").exists()


@pytest.mark.parametrize(
    "bad", [Settings(download_dir=" "), Settings(concurrency=0), Settings(default_types=["exe"])]
)
def test_rejects_invalid_values(tmp_path, bad):
    if bad.download_dir.strip():
        bad.download_dir = str(tmp_path / "dl")
    with pytest.raises(SettingsError):
        save_settings(bad, tmp_path / "settings.json")


def test_save_roundtrip_creates_dir(tmp_path):
    target = tmp_path / "nested" / "downloads"
    p = tmp_path / "data" / "settings.json"
    save_settings(Settings(download_dir=str(target), default_types=["video"]), p)
    assert target.is_dir()
    assert load_settings(p, env={}).default_types == ["video"]
    assert not [f for f in p.parent.iterdir() if f.name.startswith(".settings_")]
