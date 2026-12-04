"""Settings: defaults, validation, load/save, and well-known paths."""
from __future__ import annotations

import json
import logging
import os
import platform
import secrets
import socket
import string
import sys
import threading
from pathlib import Path
from typing import Any

log = logging.getLogger("drop.config")

KEY_ALPHABET = string.ascii_letters + string.digits


def config_dir() -> Path:
    """%APPDATA%\\Drop on Windows, ~/.config/drop elsewhere. DROP_CONFIG_DIR overrides."""
    override = os.environ.get("DROP_CONFIG_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "Drop"
    return Path.home() / ".config" / "drop"


def new_access_key(length: int = 8) -> str:
    return "".join(secrets.choice(KEY_ALPHABET) for _ in range(length))


def default_device_name() -> str:
    name = platform.node() or socket.gethostname() or "Drop host"
    return name[:40]


def _defaults() -> dict[str, Any]:
    return {
        "storage_dir": str(Path.home() / "Drop"),
        "shared_dir": "",
        "start_with_windows": False,
        "port": 8000,
        "device_name": default_device_name(),
        "access_key": new_access_key(),
        "password": "",
        "auto_delete_days": 0,
        "max_parallel_uploads": 3,
        "notifications": True,
        "approve_new_devices": False,
    }


def _v_dir(v, allow_empty=False):
    if not isinstance(v, str):
        raise ValueError("must be text")
    v = v.strip()
    if not v:
        if allow_empty:
            return ""
        raise ValueError("folder is required")
    p = Path(os.path.expandvars(os.path.expanduser(v)))
    if not p.is_absolute():
        raise ValueError("must be an absolute folder path")
    return str(p)


def _v_bool(v):
    if isinstance(v, bool):
        return v
    raise ValueError("must be true or false")


def _v_int(lo, hi):
    def f(v):
        if isinstance(v, bool):
            raise ValueError("must be a number")
        if isinstance(v, str) and v.strip().lstrip("-").isdigit():
            v = int(v.strip())
        if not isinstance(v, int) or not (lo <= v <= hi):
            raise ValueError(f"must be a whole number from {lo} to {hi}")
        return v
    return f


def _v_name(v):
    if not isinstance(v, str):
        raise ValueError("must be text")
    v = "".join(ch for ch in v if ch.isprintable()).strip()
    if not v:
        raise ValueError("name is required")
    return v[:40]


def _v_key(v):
    if not isinstance(v, str) or not (6 <= len(v) <= 64) or any(c not in KEY_ALPHABET for c in v):
        raise ValueError("must be 6-64 letters or digits")
    return v


def _v_password(v):
    if not isinstance(v, str) or len(v) > 128:
        raise ValueError("must be text up to 128 characters")
    return v


VALIDATORS = {
    "storage_dir": _v_dir,
    "shared_dir": lambda v: _v_dir(v, allow_empty=True),
    "start_with_windows": _v_bool,
    "port": _v_int(1024, 65535),
    "device_name": _v_name,
    "access_key": _v_key,
    "password": _v_password,
    "auto_delete_days": _v_int(0, 3650),
    "max_parallel_uploads": _v_int(1, 8),
    "notifications": _v_bool,
    "approve_new_devices": _v_bool,
}

HOST_ONLY_KEYS = set(VALIDATORS)  # every server setting is a host setting
RESTART_KEYS = {"port"}


def validate(key: str, value: Any) -> Any:
    if key not in VALIDATORS:
        raise KeyError(key)
    return VALIDATORS[key](value)


class Settings:
    """Thread-safe settings stored as JSON. Invalid values fall back to defaults."""

    def __init__(self, path: Path | None = None):
        self.path = path or (config_dir() / "settings.json")
        self._lock = threading.RLock()
        self.first_run = False
        self.data: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        defaults = _defaults()
        raw: dict[str, Any] = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    raise ValueError("settings root is not an object")
            except Exception as e:  # corrupt file → defaults, keep a backup
                log.warning("settings file is corrupt (%s); using defaults", e)
                try:
                    self.path.replace(self.path.with_suffix(".corrupt.json"))
                except OSError:
                    pass
                raw = {}
        else:
            self.first_run = True
        data = {}
        for k, dv in defaults.items():
            if k in raw:
                try:
                    data[k] = validate(k, raw[k])
                    continue
                except (ValueError, TypeError) as e:
                    log.warning("setting %s invalid (%s); using default", k, e)
            data[k] = dv
        with self._lock:
            self.data = data
        self.save()

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def __getitem__(self, k):
        with self._lock:
            return self.data[k]

    def get(self, k, default=None):
        with self._lock:
            return self.data.get(k, default)

    def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        """Validate all changes first, then apply atomically. Returns cleaned values."""
        cleaned = {}
        errors = {}
        for k, v in changes.items():
            try:
                cleaned[k] = validate(k, v)
            except KeyError:
                errors[k] = "unknown setting"
            except (ValueError, TypeError) as e:
                errors[k] = str(e)
        if errors:
            raise SettingsError(errors)
        with self._lock:
            self.data.update(cleaned)
            self.save()
        return cleaned

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.data)


class SettingsError(Exception):
    def __init__(self, errors: dict[str, str]):
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


def storage_paths(storage_dir: str | Path) -> dict[str, Path]:
    root = Path(storage_dir)
    paths = {
        "root": root,
        "received": root / "Received",
        "notes": root / "Notes",
        "history": root / "Notes" / ".history",
        "tmp": root / ".tmp",
        "trash": root / ".trash",
    }
    for p in paths.values():
        p.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":  # hide internal folders in Explorer
        try:
            import ctypes
            for key in ("tmp", "trash", "history"):
                ctypes.windll.kernel32.SetFileAttributesW(str(paths[key]), 0x02)
        except Exception:
            pass
    return paths
