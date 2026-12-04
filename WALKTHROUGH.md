# Drop: complete walkthrough

This guide explains everything Drop does and how it works, from "what is the host?" to what to do when a phone won't connect. It's written for everyday use, with a short technical section at the end.

---

## 1. The big picture

```
                 ┌──────────────── your home network (router 192.168.0.1) ────────────────┐
                 │                                                                         │
   Office laptop ─┤ Wi-Fi          ┌───────────────────────────────┐          Wi-Fi ├─ Phone
  192.168.0.175   ├───────────────►│  HOST PC  192.168.0.239       │◄────────────────┤ 192.168.0.108
                 │                 │  Drop.exe  (port 8000)        │                 │
                 │                 │  G:\DROP\Received  \Notes     │                 │
                 │                 └───────────────────────────────┘                 │
                 └─────────────────────────────────────────────────────────────────────┘
                                      ▲ nothing goes out to the internet
```

- **Host**: the one PC that runs **Drop.exe**. It stores everything: received files, notes and settings.
- **Guests**: every other device (phone, laptop, another PC). They only need a web browser and open a link. Nothing gets installed on them.
- Guests never talk to each other directly. Phone → Host → Laptop. That's how "Android to Android" works: both talk to the host.
- All devices must be on the **same network**: the same router, Wi-Fi or hotspot.

### Local address vs "what's my IP"
| | Example | What it is | Used by Drop? |
|---|---|---|---|
| **Local address** | `192.168.0.239` | The PC's address *inside* your home. Every device has its own. | **Yes**, this is in the link. |
| **Public address** | `119.15.155.157` | Your router's address *on the internet*. All your devices share it, which is why "what's my IP" shows the same number everywhere. | **No**, never. |

---

## 2. Starting, quitting and starting with Windows

### Start
Double-click **Drop.exe**. A drop icon appears in the **system tray** near the clock (maybe hidden under the **^** arrow). The first time, the Drop page opens in your browser, and Windows Firewall asks for permission: allow it.

Drop keeps running in the background **even if you close the browser tab**. To open the page again, use the tray icon → **Open Drop**.

### Tray menu (right-click the icon)
| Item | Does |
|---|---|
| Open Drop | Opens the page on this PC |
| Show QR code | A small window with the QR code + link for phones |
| Open storage folder | Opens `G:\DROP` (or wherever you set it) |
| Copy link | Copies the link for other devices |
| Start with Windows ✓ | Starts Drop silently at login |
| Quit | Stops Drop |

### Quit
- Tray icon → **Quit**, or
- **Settings → Running & quitting Drop → Quit Drop** (only shown on the host PC; guests can't shut your PC down), or
- If the icon is gone: **Task Manager → Drop → End task**. (Two "Drop" entries in Task Manager are normal: a small launcher plus the app.)

Quitting is safe: notes are saved first. Other devices show "Reconnecting…" until Drop runs again.

### Start with Windows
When it's on, Drop adds itself to the Windows startup list (`HKCU\…\Run`, entry **Drop**, with `--minimized`). At every login:
1. Drop starts silently: tray icon only, no browser window.
2. If Wi-Fi connects a few seconds later, Drop notices the new address by itself and the QR code updates.
3. If you move Drop.exe, start it once from the new place and the startup entry follows it.

You can also switch it off in **Task Manager → Startup apps**.

---

## 3. Connecting a device

### The link
```
http://192.168.0.239:8000/?k=qfivulP0
        └── PC address ─┘└port┘ └─ access key
```
- The **access key** is the "password in the link". It never changes unless you click **Regenerate**.
- The **port** stays 8000 unless another program is using it.
- The **PC address** can change if your router hands out a new one. Fix that with a *DHCP reservation* in your router (see section 11).

### Ways in
1. **Scan the QR code** with the phone camera (sidebar, top-right QR button, or tray → Show QR code) and tap **Open**. Camera apps hide the `http://` part when they show the link. That's normal.
2. **Open the link** on the other device. If typing it, include `http://`.
3. **Type the key** on the locked page: open `http://192.168.0.239:8000` and type the key (`qfivulP0`) into the box. Pasting the whole link into the box works too.

After the first time, the device remembers access. Next time, just open `http://192.168.0.239:8000`.

### "This Drop is private": what the page tells you
| Message | Meaning | Fix |
|---|---|---|
| *This address has no access key in it.* | The link lost its `?k=…` part | Scan the QR or type the key |
| *That access key is wrong or out of date.* | A typo (e.g. `l` vs `I`, `0` vs `O`), or the key was regenerated | Scan the current QR, or copy the link instead of typing it |
| *This device's saved access is out of date.* | The host made a new key | Scan the new QR |
| *Too many tries* | 10 wrong keys in a row | Wait 1 minute |

---

## 4. The screen

- **Sidebar** (computer) / **bottom tabs** (phone): Notes · Files · Shared · Settings.
- **Connected** pill (top right): green = live; amber = reconnecting (normal after the phone screen was off; it fixes itself).
- **Side-by-side button** (computer, top right, or **Ctrl+\\**): shows Notes and Files next to each other.

### Devices list: why you saw "Ashesh" and "Ashesh_PC"
Each **browser** is one device in the list. Each browser remembers its own name, which is changed in **Settings → This device → Device name**.

Your log showed both names connecting from `127.0.0.1`, which means **both were browsers on the host PC itself**:
- **Ashesh_PC**: the browser where you set that name.
- **Ashesh**: a *different* browser or window on the same PC (another browser such as Edge vs Chrome, another profile, or a private window). It never had a name set, so it got the default, which is the PC's name.

Now each entry shows where it is: **"This PC (the host)"** or the device's address (e.g. `192.168.0.175`). Several tabs of the same browser are counted once ("· 2 tabs"). To get rid of the extra one, close that browser window or give it a name.

---

## 5. Notes (live notepad)

- Several notes as **tabs**. **+** adds one. Double-click a tab to rename it. Drag tabs to reorder them (⋯ menu → Move left/right on phones). Delete is in the ⋯ menu.
- Typing appears on every other device within a fraction of a second. You'll see "**Rahim's Phone is typing…**". Two people can type at once: edits in different places are merged, and your cursor never jumps.
- **Auto-save**: each note is a real text file at `G:\DROP\Notes\<name>.txt`, saved about 1 second after you stop typing. "**Saved ✓**" means it's on disk. It survives restarts and power cuts.
- **History**: up to 50 versions per note (at most one per minute). Click one to restore it; the restore itself can be undone. Delete a single version with its 🗑 button, or remove them all with **Clear all** (the note's text stays).
- Buttons: **Copy**, **Paste** (on phones use long-press → Paste; browsers block clipboard reading on local pages), **Clear** (undo available), **History**, **Send as file** (puts a .txt in Files for everyone).
- **Save .txt**:
  - On the **host PC**: the note is *already* a file in `G:\DROP\Notes`, so this opens File Explorer at it (no copy in Downloads).
  - On a **guest**: downloads a copy to that device (see section 7 for where it goes).

---

## 6. Files

### Sending
- Phone: **+ Send → Files / Folder**. Computer: **Send files / Folder**, **drag and drop** anywhere on the page, or **Ctrl+V** a copied file or screenshot.
- Everything goes to the host: `G:\DROP\Received\…`, and appears on every device instantly.
- Folders keep their full structure. Same name twice → `name (1).ext`; nothing is ever overwritten.
- Big files go in 8 MB pieces. If Wi-Fi drops, the upload waits, retries, and **continues where it stopped**. Pause, resume and cancel per file.

### Getting files
- Tap a file: preview (images, video, audio, PDF, text), or the download button.
- Folder → ⋯ → **Download as zip** (made on the fly, starts immediately, any size).
- Tick several items → **Download zip** or **Delete** (Delete can be undone for 30 seconds).
- Search (**Ctrl+K**) and sort at the top.

### On the host PC
The files are already on this PC, so the download button becomes **Show in folder**: it opens File Explorer with the file selected. The ⋯ menu still has **Download a copy** if you really want one.

---

## 7. Where downloads are saved (and why you can't pick a folder from the page)

| You are on | A received file lives in | "Download" puts a copy in |
|---|---|---|
| **Host PC** | `G:\DROP\Received` (your storage folder) | Nowhere: **Show in folder** opens it where it already is |
| **Laptop / phone (guest)** | `G:\DROP\Received` on the **host** | That browser's **download folder** on the guest (usually *Downloads*) |

**Why the storage folder doesn't apply to guests:** `G:\DROP` is a folder on the *host PC*. A guest's downloads are saved by the guest's own browser, on the guest's own disk.

**Why Drop can't let a guest choose a folder:** browsers only let a web page write into a folder you pick when the page uses **https**. Drop runs on plain http inside your network, so browsers block it. That's a browser safety rule, not a Drop setting. The good news: you choose the folder **once in the browser** and every Drop download goes there:

| Browser | Where |
|---|---|
| Chrome (PC) | ⋮ → Settings → Downloads → **Location → Change**, or turn on **Ask where to save each file** |
| Edge (PC) | ⋯ → Settings → Downloads → **Location → Change**, or **Ask me what to do with each download** |
| Firefox | ☰ → Settings → General → Files and Applications → **Save files to** |
| Chrome (Android) | ⋮ → Settings → Downloads → **Ask where to download files** / **Download location** |
| Samsung Internet | ☰ → Settings → Sites and downloads → **Save downloaded files to** |

Drop shows the right steps for the browser you're using in **Settings → Where downloads are saved**.

---

## 8. Shared folder: what it's for

**Files** is a shared *inbox*: anyone can drop things in, rename and delete them.
**Shared** is a read-only *library* from the host PC:

- On the host, pick any folder (e.g. `D:\Movies`, `D:\Music`, `D:\Phone backup\APKs`) in **Settings → Shared folder**, or in the Shared tab with **Choose a folder to share…**.
- Every guest can then **browse** it like File Explorer (breadcrumbs, search, sort), **preview** and **download** files, and download **whole folders as zip**.
- **Nobody can change anything**: no upload, rename or delete. Files are not copied anywhere; they're read straight from that folder when someone downloads them.
- Typical uses: watching a movie from the PC on your phone, grabbing an installer onto the laptop, giving a family member access to photos without letting them delete anything.
- Leave the field empty to turn it off. Guests then see "No shared folder yet".

---

## 9. Settings, card by card

| Card | Who | What |
|---|---|---|
| **This device** | everyone | Name shown to others, theme (Auto/Light/Dark), notification sound, monospace notes, text size. Saved only in this browser. |
| **Connect another device** | everyone | QR code, link + Copy, address picker if the PC has several network connections |
| **Host settings** | host (or guests who know the password) | Storage folder, shared folder, start with Windows, notifications, port, parallel uploads, auto-delete, access key (Regenerate), password |
| **Where downloads are saved** | everyone | Explains section 7 for your browser |
| **Phone can't connect?** | everyone | The fixes from section 12, starting with the Android 16/17 "Local network" permission. A short reminder also sits under every QR code. |
| **Connection log** | host only | The last visits from other devices, with their address and result. See section 12. |
| **Running & quitting Drop** | everyone (Quit button only on the host) | Section 2 |
| **Speed test** | everyone | 100 MB each way between this device and the host |
| **About** | everyone | Version, storage path, port |

Host settings explained:
- **Storage folder**: where Received files and Notes live. Changing it asks whether to move the existing files.
- **Port**: needs **Restart Drop** (a button appears).
- **Parallel uploads**: how many files upload at the same time (3 is a good default).
- **Auto-delete after N days**: 0 = keep forever.
- **Access key → Regenerate**: everyone else is disconnected and must scan the new QR. Use it if the link got shared with someone it shouldn't.
- **Password**: an extra prompt for guests. Guests who know it can also unlock Host settings from their device.

---

## 10. Safety

- Nothing leaves your network: no cloud, no account, no tracking, no internet needed.
- Every link carries a secret key. The browser keeps proof of it in a protected cookie (never the key itself).
- 10 wrong keys or passwords → that device is blocked for 1 minute.
- File names and paths are checked strictly, so nobody can reach files outside Drop's folders. The Shared folder is read-only.
- Traffic is **plain http inside your network**. Use Drop at home, at the office, or on your own hotspot; **not on public Wi-Fi**.

---

## 11. Keeping the link the same

The key and port don't change. The **PC address** (`192.168.0.239`) is handed out by your router and can change after a router restart. To lock it:
1. Open the router page (usually `http://192.168.0.1`) and log in.
2. Find **DHCP → Address Reservation** (TP-Link calls it *Address Reservation*).
3. Add the PC (MAC `FC-34-97-68-95-E3`, the "PC" row in your router list) with `192.168.0.239`.

---

## 12. Troubleshooting

### A phone says "site can't be reached"
This message comes from the phone's browser and means **the phone never reached the PC**. Drop didn't refuse it. Your PC is already set up correctly (firewall allows Drop on Private and Public, and the PC can reach the phones), so the cause is on the phone or Wi-Fi side.

**Step 1: watch the Connection log.** On the PC, open **Settings → Connection log**, then try on the phone.
- **A line appears** (e.g. *Refused: no key…*): the network is fine; follow what the line says.
- **Nothing appears**: the phone's request never arrived. Go to step 2.

**Step 2: check the phone, in this order.**
0. **Android 16/17: allow "Local network" for the browser. Check this first.** New Android versions block apps from talking to devices on your home network until you allow it, and the browser then just says *site can't be reached*. On the phone: **Settings → Apps → Chrome (or your browser) → Permissions → Local network** (on some phones *Nearby devices*) → **Allow**. Then reload the Drop link. *(This was the cause on a Galaxy S26 with Android 17 and Chrome 157: Wi-Fi was fine, and the phone could reach Drop, but Chrome's local-network permission was off.)*
1. **Mobile data off.** Many phones (Samsung especially, "Switch to mobile data") quietly use mobile data when Wi-Fi "has no internet" or is weak. Requests to `192.168.0.239` then go out to the internet and fail.
2. **Samsung "Secure Wi-Fi" / any VPN off.** Settings → Connections → Wi-Fi → ⋮ → Advanced (or Settings → Security → Secure Wi-Fi). A VPN sends everything away from your home network. The same goes for ad-blocker or firewall apps.
3. **Same network.** Phone → Wi-Fi → your network → IP address must start with `192.168.0.`. Not a guest network.
4. **http, not https.** The address must start with `http://`. If the browser turns it into `https://`, type `http://` again. In Chrome turn off ⋮ → Settings → Privacy → **Always use secure connections**. In Samsung Internet, try Chrome instead.
5. **Wi-Fi extender (your Archer C20).** In your router list, the 2.4 GHz phones show addresses starting `12-27-F5`, the same as the **Archer C20**, which most likely means they connect *through* it (as an extender). If 1–4 didn't help, connect the phone to the **main router's Wi-Fi** (the 5 GHz network the working office laptop uses) and try again. If that works, open the Archer C20's settings and turn off **AP/client isolation** (it may be under Wireless → Advanced or Guest Network).
6. Still stuck? Note the error code under the message (e.g. `ERR_CONNECTION_TIMED_OUT`, `ERR_ADDRESS_UNREACHABLE`). It tells exactly which step fails.

Quick test on the phone: open `http://192.168.0.239:8000/favicon.svg`. A blue drop icon = network OK.

### A laptop/phone says "This Drop is private"
Read the line on the page (section 3) or the Connection log, then type the key into the box on that page.

### Other problems
| Problem | Fix |
|---|---|
| Phone shows "Reconnecting…" after the screen was off | Normal; it reconnects by itself within seconds |
| Port in use | Drop automatically uses the next port; the QR/link show the right one |
| Firewall question was declined | Windows Security → Firewall → Allow an app → tick **Drop** for Private (and Public) |
| Several network addresses in the Connect panel | Pick the one starting with `192.168.0.` |
| Where's the log? | `%APPDATA%\Drop\drop.log` |

---

## 13. Using Drop between different networks (ideas, not built yet)

Today all devices must share one network. Options for later:
1. **Phone hotspot** (works today): turn on the hotspot on one device and connect the others to it.
2. **Tailscale / ZeroTier** (best fit): a free private, encrypted network between your own devices, anywhere. Drop would only need to show the VPN address. Needs the app on each device.
3. **Tunnel with a public https link** (Cloudflare Tunnel, ngrok): no app on guests, but files pass through the tunnel company and a password must be required.
4. Port forwarding on the router: not recommended (puts Drop on the open internet).
5. Direct browser-to-browser (WebRTC): most work; a big rewrite.

---

## 14. Where everything lives

| What | Where |
|---|---|
| Received files | `G:\DROP\Received\` |
| Notes (plain .txt) | `G:\DROP\Notes\` |
| Note history | `G:\DROP\Notes\.history\` (hidden) |
| Unfinished uploads, trash for undo | `G:\DROP\.tmp\`, `G:\DROP\.trash\` (hidden, cleaned automatically) |
| Settings | `%APPDATA%\Drop\settings.json` |
| Log | `%APPDATA%\Drop\drop.log` |
| The app | `Drop.exe` (one file; copy it anywhere) |

---

## 15. How it works (technical)

- **Server:** Python + aiohttp, one process. It serves the web page, a JSON API and one WebSocket per open page. It listens on `0.0.0.0:8000` with large socket buffers and TCP_NODELAY.
- **Page:** plain HTML/CSS/JavaScript, about 40 KB gzipped, no frameworks, nothing loaded from the internet.
- **Live notes:** each keystroke burst is sent over the WebSocket (debounced ~70 ms). The server keeps the latest text (last write wins) and broadcasts it. Each browser merges a remote change with its own unsent edits and shifts the cursor so it doesn't jump. Saving is a temp file + atomic rename, about 1 s after the last change.
- **Uploads:** files over 2 MB are sent in 8 MB chunks to `.tmp/<id>.part`. The server only accepts a chunk at the exact current offset, so a broken connection resumes from what's really on disk. Small files are batched into one request. On completion, the file is renamed into `Received/` (never overwriting).
- **Downloads:** streamed with `Range` support (video seeking, resume). Files over 2 GB are sent in pieces because of a Windows limit. Folder zips are built on the fly while downloading, uncompressed (ZIP_STORED / zip64), so memory stays tiny.
- **Access:** `?k=KEY` → the server sets an HttpOnly, SameSite=Strict cookie holding an HMAC of the key, then the page moves to the clean URL itself (a plain redirect would lose the cookie when the link was opened from another app). The host PC (127.0.0.1 or its own address) is trusted without a key.
- **Tests:** 141 automated tests (`.venv\Scripts\python -m pytest`), including 2 GB streaming tests that check memory stays low.
