"""Entry point: single instance → server thread → tray (or console mode)."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler

from . import __version__, autostart, netinfo
from .config import Settings, config_dir

log = logging.getLogger("drop")


def say(*a):
    if sys.stdout:  # windowed exe has no console
        try:
            print(*a, flush=True)
        except Exception:
            pass


def setup_logging():
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    handlers = [RotatingFileHandler(d / "drop.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class InstanceLock:
    """An OS file lock; released automatically if the process dies."""

    def __init__(self):
        self.path = config_dir() / "drop.lock"
        self.f = None

    def acquire(self, wait: float = 0) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.time() + wait
        while True:
            f = open(self.path, "a+")
            try:
                if sys.platform == "win32":
                    import msvcrt
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.f = f
                return True
            except OSError:
                f.close()
                if time.time() >= deadline:
                    return False
                time.sleep(0.3)


def stop_server(loop, ev) -> bool:
    """Ask the server thread to stop. Safe to call any number of times, from any thread,
    including after the server has already stopped and closed its event loop."""
    if loop is None or ev is None or loop.is_closed():
        return False
    try:
        loop.call_soon_threadsafe(ev.set)
        return True
    except RuntimeError:  # loop closed between the check and the call
        return False


def instance_file():
    return config_dir() / "instance.json"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="drop", description="Drop: private local file transfer + live notepad")
    ap.add_argument("--minimized", action="store_true", help="start silently in the tray")
    ap.add_argument("--no-tray", action="store_true", help="run without a tray icon (console mode)")
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser")
    ap.add_argument("--restarted", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    setup_logging()
    lock = InstanceLock()
    if not lock.acquire(wait=15 if args.restarted else 0):
        # another Drop is running: just open its page
        try:
            info = json.loads(instance_file().read_text(encoding="utf-8"))
            webbrowser.open(f"http://127.0.0.1:{info['port']}/")
        except Exception:
            say("Drop is already running.")
        return

    settings = Settings()
    log.info("Drop %s starting; config in %s", __version__, config_dir())
    # keep the registry entry in sync with the saved setting
    if autostart.supported():
        try:
            want = settings["start_with_windows"]
            # re-write when on, so the entry follows Drop.exe if it was moved
            if want or autostart.is_enabled():
                autostart.set_enabled(want)
        except OSError:
            log.warning("could not sync Windows startup entry")

    from .server import serve

    state = {"app": None, "port": None, "restart": False, "loop": None, "stop": None}
    started = threading.Event()
    tray = None

    def urls():
        port = state["port"]
        return [netinfo.make_url(ip, port, settings["access_key"]) for ip in netinfo.lan_ips()]

    def local_url():
        return f"http://127.0.0.1:{state['port']}/"

    def ready(app, port):
        state["app"], state["port"] = app, port
        instance_file().write_text(json.dumps({"port": port, "pid": os.getpid()}), encoding="utf-8")
        started.set()

    def request_stop():
        stop_server(state["loop"], state["stop"])

    def restart():
        state["restart"] = True
        request_stop()
        if tray:
            tray.stop()

    def quit_app():
        request_stop()
        if tray:
            tray.stop()

    def notify(text):
        if tray:
            tray.notify(text)

    def on_settings_changed(changes):
        if tray and "start_with_windows" in changes:
            tray.icon.update_menu()

    server_error = []

    def run_server():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        state["loop"] = loop
        state["stop"] = asyncio.Event()
        try:
            loop.run_until_complete(serve(settings, ready=ready, stop_event=state["stop"], restart=restart,
                                          notify=notify, on_settings_changed=on_settings_changed,
                                          quit=quit_app))
        except Exception as e:
            log.exception("server crashed")
            server_error.append(e)
            started.set()
        finally:
            loop.close()

    t = threading.Thread(target=run_server, name="drop-server", daemon=True)
    t.start()
    started.wait()
    if server_error:
        say(f"Drop could not start: {server_error[0]}")
        return

    say(f"Drop {__version__} is running. Open on this PC: {local_url()}")
    for u in urls():
        say(f"  Other devices: {u}")
    if settings.first_run and not args.no_browser and not args.minimized:
        webbrowser.open(local_url())

    use_tray = not args.no_tray
    if use_tray:
        try:
            from .tray import Tray
            tray = Tray(
                get_urls=urls, local_url=local_url,
                storage_dir=lambda: state["app"]["rt"]["paths"]["root"],
                autostart_get=lambda: autostart.is_enabled(),
                autostart_set=lambda on: (autostart.set_enabled(on), settings.update({"start_with_windows": on})),
                on_quit=request_stop,
            )
        except Exception:
            log.warning("tray icon not available; running in console mode", exc_info=True)
            tray = None

    try:
        if tray:
            tray.run()  # blocks until Quit
            request_stop()
        else:
            say("Press Ctrl+C to stop.")
            while t.is_alive():
                t.join(0.5)
    except KeyboardInterrupt:
        request_stop()
    t.join(10)

    if state["restart"]:
        lock.f.close()
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--restarted", "--no-browser"]
        else:
            cmd = [sys.executable, "-m", "drop", "--restarted", "--no-browser"] + (["--no-tray"] if args.no_tray else [])
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(cmd, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         creationflags=flags if sys.platform == "win32" else 0, close_fds=True)
    log.info("Drop stopped")


if __name__ == "__main__":
    main()
