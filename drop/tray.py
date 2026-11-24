"""System tray icon and the small QR-code window (Windows; best effort elsewhere)."""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

log = logging.getLogger("drop.tray")
ICON_PNG = Path(__file__).parent / "static" / "icon-192.png"


def open_path(p) -> None:
    p = str(p)
    if sys.platform == "win32":
        os.startfile(p)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", p])
    else:
        subprocess.Popen(["xdg-open", p])


def reveal_path(p) -> None:
    """Open the file manager with this file selected (or open the folder itself)."""
    p = str(p)
    if sys.platform == "win32":
        if os.path.isdir(p):
            os.startfile(p)  # noqa: S606
        else:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", p])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(p) if os.path.isfile(p) else p])


def copy_text(text: str) -> None:
    if sys.platform == "win32":
        subprocess.run(["clip"], input=text.encode("utf-16-le"), check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        try:
            import tkinter
            r = tkinter.Tk()
            r.withdraw()
            r.clipboard_clear()
            r.clipboard_append(text)
            r.update()
            r.destroy()
        except Exception:
            log.warning("clipboard not available")


def show_qr_window(urls: list[str]) -> None:
    """A small always-on-top window with the QR code and link. Runs in its own thread."""
    def run():
        import tkinter as tk
        import segno

        root = tk.Tk()
        root.title("Drop — connect a device")
        root.configure(bg="#ffffff")
        root.resizable(False, False)
        root.attributes("-topmost", True)
        state = {"i": 0}
        img_label = tk.Label(root, bg="#ffffff")
        img_label.pack(padx=24, pady=(20, 8))
        link = tk.StringVar()
        tk.Label(root, text="Scan with your phone camera, or open:", bg="#ffffff", fg="#5d6470",
                 font=("Segoe UI", 10)).pack()
        tk.Entry(root, textvariable=link, width=40, justify="center", relief="flat", bg="#f1f3f6",
                 font=("Segoe UI", 11), readonlybackground="#f1f3f6", state="readonly").pack(padx=24, pady=6, ipady=6)
        row = tk.Frame(root, bg="#ffffff")
        row.pack(pady=(4, 18))

        def render():
            url = urls[state["i"]]
            link.set(url)
            data = segno.make(url, error="m").png_data_uri(scale=7, border=2)
            photo = tk.PhotoImage(data=data.split(",", 1)[1])
            img_label.configure(image=photo)
            img_label.image = photo

        def nxt():
            state["i"] = (state["i"] + 1) % len(urls)
            render()

        tk.Button(row, text="Copy link", command=lambda: copy_text(urls[state["i"]]), relief="flat",
                  bg="#4f5bd5", fg="white", padx=14, pady=6, font=("Segoe UI", 10, "bold")).pack(side="left", padx=4)
        if len(urls) > 1:
            tk.Button(row, text="Other network address", command=nxt, relief="flat", padx=14, pady=6,
                      font=("Segoe UI", 10)).pack(side="left", padx=4)
        render()
        root.mainloop()

    threading.Thread(target=run, daemon=True, name="qr-window").start()


class Tray:
    def __init__(self, *, get_urls, local_url, storage_dir, autostart_get, autostart_set, on_quit):
        import pystray
        from PIL import Image

        self.get_urls = get_urls
        self.local_url = local_url
        self.storage_dir = storage_dir
        self.autostart_get = autostart_get
        self.autostart_set = autostart_set
        self.on_quit = on_quit
        image = Image.open(ICON_PNG) if ICON_PNG.exists() else Image.new("RGBA", (64, 64), (79, 91, 213, 255))
        M = pystray.MenuItem
        menu = pystray.Menu(
            M("Open Drop", lambda: webbrowser.open(self.local_url()), default=True),
            M("Show QR code", lambda: show_qr_window(self.get_urls())),
            M("Open storage folder", lambda: open_path(self.storage_dir())),
            M("Copy link", lambda: copy_text(self.get_urls()[0])),
            pystray.Menu.SEPARATOR,
            M("Start with Windows", self._toggle_autostart, checked=lambda item: self.autostart_get(),
              visible=sys.platform == "win32"),
            M("Quit", self._quit),
        )
        self.icon = pystray.Icon("Drop", image, "Drop", menu)

    def _toggle_autostart(self):
        try:
            self.autostart_set(not self.autostart_get())
        except Exception:
            log.exception("autostart toggle failed")
        self.icon.update_menu()

    def _quit(self):
        self.on_quit()
        self.icon.stop()

    def notify(self, text: str):
        try:
            self.icon.notify(text, "Drop")
        except Exception:
            log.debug("notification failed", exc_info=True)

    def set_title(self, title: str):
        self.icon.title = title

    def run(self):
        self.icon.run()

    def stop(self):
        try:
            self.icon.stop()
        except Exception:
            pass
