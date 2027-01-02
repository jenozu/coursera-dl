"""JSON settings with environment override (roadmap 2.4).

File: ``data/settings.json``. ``COURSERA_DOWNLOAD_DIR`` overrides ``download_dir``.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from coursera_app.errors import SettingsError

DEFAULT_PATH = Path("data") / "settings.json"
ENV_DOWNLOAD_DIR = "COURSERA_DOWNLOAD_DIR"
KNOWN_TYPES = {"video", "subtitle", "pdf", "reading", "notebook", "other"}


@dataclass
class Settings:
    download_dir: str = "downloads"
    default_types: list[str] = field(default_factory=lambda: ["video", "subtitle", "pdf"])
    concurrency: int = 1
    crawl_timeout_minutes: int = 15  # reading one course's structure


def _valid_timeout(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 240


def load_settings(path: Path | None = None, env: Mapping[str, str] | None = None) -> Settings:
    """Defaults, then ``settings.json`` (unknown keys ignored), then the environment override.

    A missing or unreadable file gives defaults rather than a crash.
    """
    path = Path(path or DEFAULT_PATH)
    env = os.environ if env is None else env
    settings = Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if isinstance(data, dict):
        if isinstance(data.get("download_dir"), str) and data["download_dir"].strip():
            settings.download_dir = data["download_dir"].strip()
        types = data.get("default_types")
        if isinstance(types, list) and all(isinstance(t, str) for t in types):
            settings.default_types = [t for t in types if t in KNOWN_TYPES]
        if isinstance(data.get("concurrency"), int) and data["concurrency"] >= 1:
            settings.concurrency = data["concurrency"]
        if _valid_timeout(data.get("crawl_timeout_minutes")):
            settings.crawl_timeout_minutes = data["crawl_timeout_minutes"]
    override = (env.get(ENV_DOWNLOAD_DIR) or "").strip()
    if override:
        settings.download_dir = override
    return settings


def _check_writable(directory: str) -> None:
    if not directory or not directory.strip():
        raise SettingsError("The download folder is empty.")
    try:
        os.makedirs(directory, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".write_test_", dir=directory)
        os.close(fd)
        os.remove(probe)
    except OSError as exc:
        raise SettingsError(f"The download folder cannot be used: {directory}") from exc


def save_settings(settings: Settings, path: Path | None = None) -> None:
    """Check download_dir exists or can be created and is writable, then write atomically."""
    path = Path(path or DEFAULT_PATH)
    _check_writable(settings.download_dir)
    if not isinstance(settings.concurrency, int) or settings.concurrency < 1:
        raise SettingsError("Concurrency must be a whole number of at least 1.")
    unknown = set(settings.default_types) - KNOWN_TYPES
    if unknown:
        raise SettingsError(f"Unknown content types: {', '.join(sorted(unknown))}")
    if not _valid_timeout(settings.crawl_timeout_minutes):
        raise SettingsError("The course reading limit must be 1 to 240 minutes.")
    try:
        _write(settings, path)
    except OSError as exc:
        raise SettingsError(
            "The settings could not be saved.", hint="Check that the data folder is writable."
        ) from exc


def _write(settings: Settings, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".settings_", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(asdict(settings), fh, indent=2)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise
