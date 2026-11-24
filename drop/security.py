"""Path sanitizing, secret comparison and login rate limiting."""
from __future__ import annotations

import hashlib
import hmac
import re
import time
from pathlib import Path, PurePosixPath

_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_DRIVE = re.compile(r"^[A-Za-z]:")


class UnsafePath(ValueError):
    pass


def is_reserved(name: str) -> bool:
    stem = name.split(".")[0].strip().upper()
    return stem in _RESERVED


def clean_name(name: str, fallback: str = "file") -> str:
    """Make a single, safe file or folder name. Never returns '', '.' or '..'."""
    name = _BAD_CHARS.sub("_", str(name))
    name = name.strip().rstrip(". ")
    if name in ("", ".", ".."):
        name = fallback
    if is_reserved(name):
        name = "_" + name
    # keep names within common filesystem limits (255 bytes in UTF-8)
    while len(name.encode("utf-8")) > 240:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) < 16 and stem:
            name = stem[:-1] + "." + ext
        else:
            name = name[:-1]
    return name


def clean_relpath(path: str) -> list[str]:
    """Split an uploaded relative path into safe parts. Rejects traversal and absolute paths."""
    if path is None:
        return []
    raw = str(path).replace("\\", "/")
    if raw.startswith("/") or _DRIVE.match(raw) or "\x00" in raw:
        raise UnsafePath("absolute paths are not allowed")
    parts = []
    for part in raw.split("/"):
        if part in ("", "."):
            continue
        if part.strip() == ".." or part.strip(". ") == "" and ".." in part:
            raise UnsafePath("'..' is not allowed")
        parts.append(clean_name(part))
    return parts


def check_relpath(path: str) -> list[str]:
    """Validate a relative path that refers to an existing item (no renaming)."""
    if not path:
        return []
    raw = str(path).replace("\\", "/")
    if raw.startswith("/") or _DRIVE.match(raw) or "\x00" in raw:
        raise UnsafePath("absolute paths are not allowed")
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    for p in parts:
        if p.strip() == ".." or ":" in p:
            raise UnsafePath("invalid path")
    return parts


def safe_resolve(root: Path, rel: str | list[str]) -> Path:
    """Join rel under root and make sure the real path stays inside root."""
    parts = rel if isinstance(rel, list) else check_relpath(rel)
    root_r = Path(root).resolve()
    target = root_r.joinpath(*parts) if parts else root_r
    real = target.resolve()
    if real != root_r and not real.is_relative_to(root_r):
        raise UnsafePath("path escapes the allowed folder")
    return real


def rel_of(root: Path, p: Path) -> str:
    r = Path(p).resolve().relative_to(Path(root).resolve())
    return PurePosixPath(*r.parts).as_posix() if r.parts else ""


def unique_path(folder: Path, name: str) -> Path:
    """name.ext → name (1).ext, name (2).ext … never overwrite."""
    p = folder / name
    if not p.exists():
        return p
    stem, ext = (name.rsplit(".", 1) + [""])[:2] if "." in name.lstrip(".") else (name, "")
    ext = "." + ext if ext else ""
    i = 1
    while True:
        p = folder / f"{stem} ({i}){ext}"
        if not p.exists():
            return p
        i += 1


def secret_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


def token(secret: str, purpose: str, extra: str = "") -> str:
    return hmac.new(secret.encode(), f"{purpose}|{extra}".encode(), hashlib.sha256).hexdigest()


class RateLimiter:
    """Lock an IP out for `lockout` seconds after `max_fails` wrong attempts."""

    def __init__(self, max_fails: int = 10, lockout: float = 60.0, clock=time.monotonic):
        self.max_fails = max_fails
        self.lockout = lockout
        self.clock = clock
        self._fails: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def locked(self, ip: str) -> float:
        """Seconds remaining in lockout (0 if not locked)."""
        until = self._until.get(ip, 0)
        now = self.clock()
        if until and now >= until:
            self._until.pop(ip, None)
            self._fails.pop(ip, None)
            return 0
        return max(0.0, until - now)

    def fail(self, ip: str) -> None:
        n = self._fails.get(ip, 0) + 1
        self._fails[ip] = n
        if n >= self.max_fails:
            self._until[ip] = self.clock() + self.lockout

    def success(self, ip: str) -> None:
        self._fails.pop(ip, None)
