# Drop

**Move files, folders and text between your own devices: Windows PC, laptop, Android phones. Nothing leaves your network.**

Drop runs on one Windows PC (the **host**). Every other device (phone, laptop, another PC) is a **guest**: it opens a link or scans a QR code in its normal web browser. Guests don't install anything.

- **Send files and whole folders**, any type and any size (videos, zips, APKs, ISOs…), as fast as your Wi-Fi allows.
- **Live notepad**: type on one device and the text appears on all the others instantly. Notes are saved automatically.
- **Private**: no internet, no cloud, no accounts, no tracking. It works with the internet unplugged.
- Guests can share with each other through the host (for example phone → phone while the PC runs Drop).

All devices must be on the **same Wi-Fi, home network or phone hotspot**.

> **New here? Read [WALKTHROUGH.md](WALKTHROUGH.md)**: a complete tour of every feature, where files are saved, and a step-by-step fix for phones that can't connect.

---

## 1. Get Drop

### Option A: build `Drop.exe` (recommended)
1. Install **Python 3.11 or newer** from <https://www.python.org/downloads/>. During setup, tick **"Add python.exe to PATH"**.
2. Double-click **`build_exe.bat`** in this folder. The first build takes 2–3 minutes.
3. When it finishes, your app is at **`dist\Drop.exe`**. Copy it anywhere you like (Desktop, `C:\Apps`, …). It is one file and needs nothing else.

### Option B: run from source (for tinkering)
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python run.py
```
`python -m drop` works too. Add `--no-tray` to run in a console window without the tray icon. This also works on macOS and Linux (the Windows-only parts switch themselves off).

---

## 2. First run

1. Double-click **Drop.exe**. A drop icon appears in the system tray (near the clock; it may be hidden under the **^** arrow).
2. The first time, the Drop page opens in your browser.
3. **Windows Firewall** will probably ask whether Drop may use the network. Tick **Private networks** and click **Allow**. Without this, phones can't connect.
   *If you clicked "Cancel" by mistake:* open **Windows Security → Firewall & network protection → Allow an app through firewall**, find **Drop**, and tick **Private**.
4. Your home Wi-Fi should be set as a **Private** network in Windows (Settings → Network & internet → Wi-Fi → your network → Network profile type: **Private**).

### The tray menu (right-click the tray icon)
| Item | What it does |
|---|---|
| **Open Drop** | Opens the Drop page on this PC (double-clicking the icon does the same) |
| **Show QR code** | A small window with the QR code and link, for connecting a phone |
| **Open storage folder** | Opens the folder where received files and notes are saved |
| **Copy link** | Copies the link for other devices |
| **Start with Windows ✓** | Start Drop silently in the tray when you log in |
| **Quit** | Stops Drop |

Starting Drop a second time doesn't start a second copy; it just opens the page of the one already running.

### Quitting Drop
Closing the browser tab does **not** stop Drop; it keeps running in the tray. To stop it, use any of these:
- Right-click the Drop **tray icon → Quit**.
- On the host PC: **Settings → Running & quitting Drop → Quit Drop** (guests never see this button).
- If the tray icon is gone: **Task Manager → Drop → End task**.

Quitting is safe: notes are saved first, and other devices show "Reconnecting…" until you start Drop.exe again.

### Start with Windows: what happens
Turn it on with the tray menu (**Start with Windows ✓**) or in **Settings → Start with Windows** on the host. Drop then adds itself to your Windows startup list (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, entry **Drop**, running `Drop.exe --minimized`).
At every login:
1. Drop starts **silently**: no browser window, just the tray icon.
2. The server is ready a second or two later. Phones that were connected before simply reconnect when you open Drop on them.
3. If Wi-Fi connects a little after Drop starts (common at login), Drop notices the new network address by itself; the QR code and link update without a restart.
4. If you move `Drop.exe` to another folder, start it once from the new place and the startup entry follows it.

You can also see or switch it off in **Task Manager → Startup apps → Drop**. To test it: turn it on, sign out of Windows and sign back in. The tray icon should appear without a browser window.

---

## 3. Connect a phone or another computer

1. On the PC, open Drop and look at **Connect a device** (bottom-left on a big screen, the QR icon at the top right, or **Show QR code** in the tray).
2. On the phone, open the **camera** and point it at the QR code, then tap the link that appears.
   No camera? Type the link shown under the QR code into the phone's browser. It looks like `http://192.168.1.20:8000/?k=Ab3dEf7h`.
3. The phone is now connected and stays connected: next time just open `http://192.168.1.20:8000/` (the key is remembered).

**An address that doesn't change:** the Connect panel also shows a **name link** like `http://my-pc.local:8000/`. It keeps working when the router gives the PC a new number, on Windows, Mac, iPhone and most Android phones. If a phone can't open it, use the number link.

**Ask before a new device joins** (optional): **Settings → Devices** on the host. When it's on, a new phone waits on a "Waiting for the host" page until you click **Allow** on the PC. The same card lists every device that ever connected, with **Remove** to sign one out at once.

**Several network addresses?** If your PC has more than one network adapter (Wi-Fi + cable, VPN, virtual machines), the Connect panel shows a list of addresses. Pick the one that starts like your router (usually `192.168.x.x`).

### Add Drop to your Android home screen
In Chrome on the phone: open Drop → **⋮** menu → **Add to Home screen** → **Add**. Drop then opens like an app, with its own icon and window.

---

## 4. The screen

**Notes** and **Files** are separate pages. On a computer, the **side-by-side** button at the top right (or **Ctrl+\\**) shows both next to each other; drag the bar between them to resize. On a phone you switch with the tabs at the bottom.

## 4b. Sending files and folders

Every file sent goes to the host's **Received** folder and appears on **all** devices immediately. The list shows who sent each file ("· from Rahim's Phone").

- **Phone:** tap the big **+ Send** button, then choose **Files** or **Folder**.
- **Computer:** click **Send files** or **Folder**, or simply **drag files and folders onto the page**, or press **Ctrl+V** to send a copied file or screenshot.
- **Send to one device:** the send sheet (and the Files header on a computer) has a **Send to** menu: *Everyone* or one device that's online. The files still land in Received, and the chosen device gets a pop-up with a **Download** button, so it doesn't have to go looking for them.
- Folders keep their full structure (sub-folders included).
- Same name twice? Nothing is overwritten. The new one becomes `name (1).ext`.
- There is no size limit except free disk space on the host (Drop checks first and tells you if it won't fit).

The **transfer panel** shows each file's progress, speed (MB/s) and time left, plus a total. You can **pause**, **resume** and **cancel**. If Wi-Fi drops or the phone screen turns off, the transfer retries by itself and **continues where it stopped**. It doesn't start over. When everything is sent, the panel closes by itself after a few seconds (files that failed stay listed so you can retry them).

### Phone to phone
Both phones connect to the PC running Drop (scan its QR code, same Wi-Fi). Then on phone A: **+ Send** → **Send to: Phone B** → **Files**. Phone B gets "Phone A sent you 3 files" with a **Download** button. The file goes phone A → PC → phone B, at full Wi-Fi speed both ways. Details and tips: [WALKTHROUGH.md](WALKTHROUGH.md#phone-to-phone).

### Send a link
The 🔗 button at the top sends a web address to one device or all of them. It pops up there with an **Open** button. The last 10 links a device received are listed in the same window.

### Getting files
- Tap a file to **preview** it (pictures, video, music, PDF, text) or **download** it. Downloads show in the transfer panel with their speed and progress (the browser saves the file as usual).
- Download a whole **folder as a zip** (⋯ menu → Download as zip). The zip is created on the fly, so even huge folders start downloading immediately.
- Tick several items → **Download zip** or **Delete**.
- **Rename** and **Delete** are in the ⋯ menu. A delete can be **undone** from the message that appears (for 30 seconds).
- **Search** (Ctrl+K) and **sort** (name, newest, oldest, largest, smallest) at the top of the list.

## 5. Notes (live notepad)

- Tabs at the top: one note per tab ("Clipboard", "Links", "Work"…). **+** adds a note. Double-click a tab (or ⋯ → Rename) to rename it. Drag tabs to reorder them (or ⋯ → Move left/right on phones). Delete is in the ⋯ menu.
- What you type shows up on the other devices in a fraction of a second. If someone else is typing you'll see "*Rahim's Phone is typing…*". Two people can type at the same time; your cursor never jumps.
- Notes save automatically to `Drop\Notes\<name>.txt` and survive restarts and power cuts. **Saved ✓** means it's on disk.
- **Copy** · **Paste** · **Clear** (can be undone) · **Save .txt** (downloads the note to *this* device; Ctrl+S) · **Send as file** (puts it in Received for everyone) · **History**.
- **History** keeps up to 50 snapshots per note (at most one a minute while editing). Tap one to **see what changed** (green lines come back, red lines go away) and **Restore** it; the restore can be undone too. The 🗑 button next to a version deletes just that one, and **Clear all** deletes the whole history of the note (the note itself is kept).
- **Search all notes:** the 🔍 next to the tabs (or **Ctrl+Shift+F**). Tap a result to jump to it.
- ⋯ menu → **Pin note** keeps it first in the tabs. **Checklist view** shows the note as tick boxes: each line is an item, ticking one writes `- [x]` into the text so it syncs like any edit. **Remove ticked** clears done items; **Edit as text** goes back.
- ⋯ menu: monospace font and text size (saved per device).

> On phones, the browser doesn't let web pages read the clipboard over a local (http) connection. Use **long-press → Paste** in the note instead. **Copy** works everywhere.

## 6. Shared folder (PC → everyone, read-only)

In **Settings → Shared folder** on the host, choose a folder (for example your Movies). Guests get a **Shared** tab where they can browse it, search, sort, preview and download files or whole folders as a zip. Guests **cannot** change, delete or upload anything there. Leave the field empty to turn sharing off.

## 7. Settings

**Every device** can set its own (stored only in that browser): **device name** (what others see), **theme** (Auto / Light / Dark), **notification sound**, monospace notes and note text size.

**Host settings** can only be changed **on the host PC itself**, or from another device after typing the host **password** (if one is set):

| Setting | What it does | Default |
|---|---|---|
| Host name | The PC's name shown to others | computer name |
| Storage folder | Where received files and notes go. When you change it, Drop asks whether to **move** existing files | `C:\Users\<you>\Drop` |
| Shared folder | Folder guests can browse (read-only) | off |
| Start with Windows | Start silently in the tray at login | off |
| Windows notification | Popup when a guest sends files | on |
| Port | Network port. Changing it needs **Restart Drop** (a button appears). If the port is busy, Drop uses the next free one | 8000 |
| Parallel uploads | Files sent at the same time | 3 |
| Auto-delete after (days) | Delete received files older than this. 0 = keep forever | 0 |
| Access key | Secret part of the link/QR. **Regenerate** disconnects every other device; they must scan the new QR | random |
| Password | Optional extra prompt for guests; also unlocks host settings from other devices | off |
| Devices | Every device that connected, with **Remove**; **Ask me before a new device can join** | ask: off |

**Speed test** (Settings): sends 100 MB each way between this device and the host and shows your real network speed.

Settings live in `%APPDATA%\Drop\settings.json`; the log is `%APPDATA%\Drop\drop.log`.

## 8. How fast?

Drop streams everything with large buffers and no compression, so the network is the limit, not the app. Rough real-world speeds:

| Connection | Typical speed |
|---|---|
| Wi-Fi 2.4 GHz (Wi-Fi 4) | 3 – 10 MB/s |
| Wi-Fi 5 GHz (Wi-Fi 5 / ac) | 20 – 60 MB/s |
| Wi-Fi 6 / 6E (ax) | 40 – 110 MB/s |
| PC on LAN cable, phone on 5 GHz Wi-Fi | 30 – 80 MB/s |
| PC ↔ laptop both on gigabit cable | ~110 MB/s |
| Phone hotspot | 5 – 30 MB/s |

The new features don't slow transfers down: uploads still go in big pieces, and downloads still use Windows' fast file sending; the progress bar is reported on the side, a few times a second.

**Tips:** use **5 GHz** Wi-Fi (not 2.4), plug the **PC into the router with a cable**, stay near the router, and close other big downloads. Use the speed test to see what your network really does.

## 9. Limits and safety

- The **host PC must be on** and Drop running. Guests talk to each other *through* the host.
- Traffic is **plain HTTP inside your network**. Anyone on the same Wi-Fi who has the link could open Drop, and in theory someone on the same network could watch the traffic. Use Drop at home, at work or on your own hotspot. **Don't use it on public Wi-Fi** (cafés, hotels, airports).
- Protection that is built in: a secret access key in every link, an optional password, lock-out after 10 wrong tries (1 minute), strict checks on every file name and path (nobody can reach files outside Drop's folders), and a read-only shared folder.

## 10. Troubleshooting

**Phone can't connect / page doesn't load**
0. **Android 16/17:** allow the browser to use your home network: **Settings → Apps → Chrome → Permissions → Local network → Allow** (on some phones it's called *Nearby devices*). Without it Chrome shows "site can't be reached" even though Wi-Fi is fine.
1. Are both devices on the **same Wi-Fi**? (Not the guest network, not mobile data. Turn mobile data off to be sure.)
2. **Firewall**: allow Drop on **Private** networks (see *First run*). Check that your Wi-Fi is set to **Private** in Windows.
3. **Router "AP isolation" / "client isolation"**: some routers (and most guest networks) block devices from seeing each other. Turn it off in the router settings, or use the main network.
4. **VPN** on the phone or PC? Turn it off and try again.
5. **Wrong address**: if the PC has several network adapters, pick another address in the Connect panel.

**"Port in use"**: Drop automatically uses the next free port and shows the right link. To choose one yourself, change **Port** in Settings and click **Restart Drop**.

**Sees the "This Drop is private" page**: the link is missing the key (`?k=…`), or the key was regenerated. Scan the current QR code again.

**Clipboard "Paste" button doesn't work on a phone**: long-press inside the note → Paste (browser security rule on local http pages).

**Where are my files?** Tray → **Open storage folder**. Received files are in `Received`, notes in `Notes`.

---

## For developers

```
run.py               entry point (python run.py / python -m drop)
drop/main.py         single instance, server thread, tray, restart
drop/server.py       aiohttp app, auth middleware, notes/settings APIs, gzip static files
drop/devices.py      device list (cookie per browser), approval, remove
drop/ws.py           WebSocket hub: presence, live notes, toasts, send-to-one-device, links
drop/files.py        chunked/resumable uploads, streamed downloads (Range) with progress, streamed ZIP_STORED zips, shared folder, delete with 30-second undo
drop/notes.py        notes store, debounced atomic autosave, history
drop/security.py     filename/path sanitising, constant-time compare, rate limiter
drop/config.py       settings defaults + validation
drop/tray.py         pystray tray icon + Tk QR window
drop/autostart.py    HKCU\...\Run entry
drop/netinfo.py      LAN IP detection, <pc>.local name
drop/static/         the web app (vanilla HTML/CSS/JS). Plain scripts loaded in order, sharing one scope:
                     core.js (helpers, connection) → notes.js → files.js → uploads.js (transfers,
                     send-to, links) → settings.js (settings, devices) → main.js (start-up)
tests/               pytest suite (test_page.py checks the page's files, ids and icons without a browser)
.github/workflows/   runs the tests on Windows for every push
tools/make_icons.py  regenerates assets/drop.ico and the PNG icons
```

Run the tests: `.venv\Scripts\python -m pytest` (add `DROP_SKIP_SLOW=1` to skip the multi-GB tests).
Dev environment variables: `DROP_CONFIG_DIR` (settings folder), `DROP_BIND=127.0.0.1` (listen locally only), `DROP_TRUST_LOOPBACK=0` (treat this PC as a guest, for UI testing).
