"""Notes: in-memory store with debounced atomic autosave and per-note history."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from .security import clean_name, unique_path

log = logging.getLogger("drop.notes")

META = ".drop-notes.json"
SAVE_DELAY = 1.0
SNAPSHOT_EVERY = 60.0
KEEP_SNAPSHOTS = 50


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(3)}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


@dataclass
class Note:
    id: str
    name: str
    file: str
    text: str = ""
    rev: int = 0
    saved_rev: int = 0
    last_snapshot: float = 0.0
    pinned: bool = False


class NoteStore:
    def __init__(self, notes_dir: Path, history_dir: Path, on_saved=None):
        self.on_saved = on_saved  # callback(note_id, rev)
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self.load(notes_dir, history_dir)

    # -- persistence -------------------------------------------------------
    def load(self, notes_dir: Path, history_dir: Path) -> None:
        self.dir = Path(notes_dir)
        self.hist = Path(history_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.hist.mkdir(parents=True, exist_ok=True)
        self.notes: dict[str, Note] = {}
        self.order: list[str] = []
        meta = []
        try:
            meta = json.loads((self.dir / META).read_text(encoding="utf-8")).get("order", [])
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("notes meta unreadable (%s); rebuilding from files", e)
        known = set()
        for m in meta:
            try:
                nid, name, fname = str(m["id"]), str(m["name"]), clean_name(m["file"])
            except Exception:
                continue
            p = self.dir / fname
            text = p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""
            self.notes[nid] = Note(nid, name, fname, text, pinned=bool(m.get("pinned")))
            self.order.append(nid)
            known.add(fname.lower())
        # pick up .txt files added by hand
        for p in sorted(self.dir.glob("*.txt")):
            if p.name.lower() in known:
                continue
            nid = secrets.token_hex(4)
            self.notes[nid] = Note(nid, p.stem, p.name, p.read_text(encoding="utf-8", errors="replace"))
            self.order.append(nid)
        if not self.order:
            self.create("Clipboard")
        self._pinned_first()
        self._save_meta()

    def _pinned_first(self):
        self.order.sort(key=lambda i: not self.notes[i].pinned)  # stable: keeps the order inside each group

    def _save_meta(self):
        data = {"order": [{"id": n.id, "name": n.name, "file": n.file, **({"pinned": True} if n.pinned else {})}
                          for n in (self.notes[i] for i in self.order)]}
        atomic_write(self.dir / META, json.dumps(data, indent=1))

    def _write(self, note: Note):
        atomic_write(self.dir / note.file, note.text)
        note.saved_rev = note.rev
        now = time.time()
        if now - note.last_snapshot >= SNAPSHOT_EVERY and note.text:
            self._snapshot(note)

    def _snapshot(self, note: Note, text: str | None = None) -> str:
        d = self.hist / note.id
        d.mkdir(parents=True, exist_ok=True)
        sid = f"{time.time_ns() // 1000}"
        atomic_write(d / f"{sid}.txt", note.text if text is None else text)
        note.last_snapshot = time.time()
        snaps = sorted(d.glob("*.txt"))
        for old in snaps[:-KEEP_SNAPSHOTS]:
            try:
                old.unlink()
            except OSError:
                pass
        return sid

    def _schedule_save(self, nid: str):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.save_now(nid)
            return
        t = self._timers.pop(nid, None)
        if t:
            t.cancel()
        self._timers[nid] = loop.call_later(SAVE_DELAY, self.save_now, nid)

    def save_now(self, nid: str):
        self._timers.pop(nid, None)
        note = self.notes.get(nid)
        if not note or note.saved_rev == note.rev:
            return
        try:
            self._write(note)
        except OSError:
            log.exception("could not save note %s", note.name)
            return
        if self.on_saved:
            try:
                self.on_saved(nid, note.rev)
            except Exception:
                log.exception("on_saved failed")

    def flush_all(self):
        for t in self._timers.values():
            t.cancel()
        self._timers.clear()
        for nid in list(self.notes):
            note = self.notes[nid]
            if note.saved_rev != note.rev:
                try:
                    self._write(note)
                except OSError:
                    log.exception("flush failed for %s", note.name)

    # -- API ---------------------------------------------------------------
    def meta(self):
        return [{"id": n.id, "name": n.name, "pinned": n.pinned} for n in (self.notes[i] for i in self.order)]

    def full_state(self):
        return {
            "order": self.meta(),
            "texts": {n.id: {"text": n.text, "rev": n.rev, "saved": n.saved_rev == n.rev} for n in self.notes.values()},
        }

    def get(self, nid: str) -> Note | None:
        return self.notes.get(nid)

    def _filename(self, name: str, exclude: Note | None = None) -> str:
        base = clean_name(name, "Note") + ".txt"
        if exclude and exclude.file.lower() == base.lower():
            return exclude.file
        return unique_path(self.dir, base).name

    def create(self, name: str, text: str = "") -> Note:
        name = (name or "Note").strip()[:60] or "Note"
        nid = secrets.token_hex(4)
        note = Note(nid, name, self._filename(name), text)
        self.notes[nid] = note
        self.order.append(nid)
        atomic_write(self.dir / note.file, text)
        self._save_meta()
        return note

    def rename(self, nid: str, name: str) -> Note:
        note = self.notes[nid]
        name = (name or "").strip()[:60]
        if not name:
            raise ValueError("name is required")
        new_file = self._filename(name, exclude=note)
        if new_file != note.file:
            self.save_now(nid)
            src = self.dir / note.file
            if src.exists():
                os.replace(src, self.dir / new_file)
            note.file = new_file
        note.name = name
        self._save_meta()
        return note

    def delete(self, nid: str):
        note = self.notes.pop(nid)
        self.order.remove(nid)
        t = self._timers.pop(nid, None)
        if t:
            t.cancel()
        try:
            (self.dir / note.file).unlink()
        except FileNotFoundError:
            pass
        shutil.rmtree(self.hist / nid, ignore_errors=True)
        if not self.order:
            self.create("Clipboard")
        self._save_meta()

    def reorder(self, ids: list[str]):
        if sorted(ids) != sorted(self.order):
            raise ValueError("order must list every note exactly once")
        self.order = list(ids)
        self._pinned_first()
        self._save_meta()

    def set_pinned(self, nid: str, pinned: bool):
        """Pinned notes stay at the front of the tabs."""
        note = self.notes[nid]
        note.pinned = bool(pinned)
        if note.pinned:  # newly pinned goes to the end of the pinned group
            self.order.remove(nid)
            n_pinned = sum(1 for i in self.order if self.notes[i].pinned)
            self.order.insert(n_pinned, nid)
        self._pinned_first()
        self._save_meta()

    def set_text(self, nid: str, text: str) -> int | None:
        note = self.notes.get(nid)
        if note is None:
            return None
        if text != note.text:
            note.text = text
            note.rev += 1
            self._schedule_save(nid)
        return note.rev

    def history(self, nid: str):
        d = self.hist / nid
        out = []
        if d.exists():
            for p in sorted(d.glob("*.txt"), reverse=True):
                try:
                    with open(p, encoding="utf-8", errors="replace") as f:
                        preview = f.read(200)
                    out.append({"id": p.stem, "time": int(p.stem) / 1e6, "size": p.stat().st_size,
                                "preview": preview})
                except (OSError, ValueError):
                    continue
        return out

    def snapshot(self, nid: str) -> str:
        return self._snapshot(self.notes[nid])

    def snapshot_text(self, nid: str, sid: str) -> str:
        if nid not in self.notes:
            raise KeyError(nid)
        if not sid.isdigit():
            raise ValueError("bad snapshot id")
        return (self.hist / nid / f"{sid}.txt").read_text(encoding="utf-8", errors="replace")

    def delete_snapshot(self, nid: str, sid: str) -> None:
        """Delete one history snapshot. Raises FileNotFoundError if it doesn't exist."""
        if nid not in self.notes:
            raise KeyError(nid)
        if not sid.isdigit():
            raise ValueError("bad snapshot id")
        (self.hist / nid / f"{sid}.txt").unlink()

    def clear_history(self, nid: str) -> int:
        """Delete every snapshot of a note; returns how many were removed. The note itself is kept."""
        if nid not in self.notes:
            raise KeyError(nid)
        d = self.hist / nid
        n = 0
        if d.exists():
            for p in d.glob("*.txt"):
                try:
                    p.unlink()
                    n += 1
                except OSError:
                    log.warning("could not delete snapshot %s", p)
        # the next edit starts a fresh history instead of waiting for the one-minute gap
        self.notes[nid].last_snapshot = 0.0
        return n

    def restore(self, nid: str, sid: str):
        """Restore a snapshot; the current text is snapshotted first so it can be undone."""
        note = self.notes[nid]
        if not sid.isdigit():
            raise ValueError("bad snapshot id")
        p = self.hist / nid / f"{sid}.txt"
        text = p.read_text(encoding="utf-8")
        undo = self._snapshot(note)
        self.set_text(nid, text)
        return note.rev, undo
