# Drop: manual test checklist

Automated tests cover the server logic and check the page's files, element ids and icons (`python -m pytest`; GitHub runs them on every push). This checklist covers what needs real devices and real networks.
Mark each line ✅ / ❌ and note the device, OS, browser and network.

**Setup:** host = Windows PC running `Drop.exe`. Guests: Windows laptop (Chrome/Edge), Android phone A, Android phone B. All on the same 5 GHz Wi-Fi unless stated.

## 0. Install and first run
- [ ] `build_exe.bat` on a clean PC with Python 3.11+ produces `dist\Drop.exe`; on a PC *without* Python it shows the python.org message.
- [ ] First launch: tray icon appears, browser opens the Drop page, the firewall banner is shown on the host only.
- [ ] Windows Firewall prompt appears; choose **Private → Allow**.
- [ ] Launch `Drop.exe` again while it runs → no second tray icon; the existing page opens.
- [ ] Tray menu: Open Drop, Show QR code (window shows QR and link; Copy link works), Open storage folder, Copy link, Quit (server stops, phone shows "Reconnecting…").
- [ ] `%APPDATA%\Drop\drop.log` exists and grows; it rotates at ~1 MB.

## 1. Connecting
- [ ] Phone A scans the QR → page opens without a password, URL becomes clean (no `?k=`).
- [ ] Phone A opened *without* the key (`http://IP:PORT/`) on a fresh browser → "This Drop is private" page.
- [ ] 10 wrong keys from one device → "Too many tries" for ~1 minute, then works again.
- [ ] Set a password on the host → guests see the password screen; wrong password rejected; correct one lets them in.
- [ ] Devices list shows every connected device with phone/desktop icon and green dot; changing a device name updates everywhere.
- [ ] Host with 2 adapters (e.g. Wi-Fi + Ethernet/VPN): Connect panel lists both IPs; switching changes the QR.
- [ ] Add to Home screen on Android → icon, opens standalone (no address bar).

## 2. PC ↔ laptop
- [ ] Laptop → host: drag 20 mixed files onto the page; transfer panel shows per-file progress, MB/s, time left and the batch total; it closes by itself ~4 s after the last file is done.
- [ ] Host → laptop: download a 4 GB+ file; size and name correct (including non-English names like `Отчёт.pdf`, `日本.txt`).
- [ ] Pause / resume / cancel a large upload. Cancelled files don't appear in Received.
- [ ] Unplug Wi-Fi on the laptop for 20 s mid-upload of a 2 GB file → plug back → it resumes from where it stopped (not 0 %).
- [ ] Send the same file twice → `name (1).ext`, original untouched.
- [ ] Ctrl+V a screenshot (Win+Shift+S) on the laptop page → arrives as `Pasted ….png`.

## 3. PC ↔ Android
- [ ] Phone → host: **+ Send → Files**, pick 10 photos + 1 video → arrive with thumbnails on every device.
- [ ] Phone → host: an APK and a 1 GB video.
- [ ] Host → phone: download a file; video **previews** and seeking works (Range requests).
- [ ] Phone screen off during an upload for 1 minute → on again → upload continues or resumes; connection pill returns to "Connected".
- [ ] Toast + sound on the host ("Phone A sent 3 files") and a Windows notification.
- [ ] Phone: tap into a note → keyboard opens, bottom tabs and + Send hide. Close the keyboard with the **Back** button/gesture (without tapping elsewhere) → the tabs come back.
- [ ] Phone: bottom tabs (Notes / Files / Settings) are visible on first load in Chrome and Samsung Internet, with the address bar shown and hidden.
- [ ] Phone: note toolbar shows labels (Copy, Paste, Clear, Save, Send, History, More); Settings → Device name → **Save** works.

## 4. Android ↔ Android via host
- [ ] Phone A sends a folder; phone B sees it appear live and downloads one file and the whole folder as zip.
- [ ] Phone B deletes a file → it disappears on A; **Undo** on B within 30 s restores it everywhere.
- [ ] Phone A: **+ Send → Send to: phone B** → 3 photos. Only phone B gets "A sent you 3 files" with **Download**; tapping it downloads all three as a zip (one photo: the photo itself). The laptop sees the files in Files but gets no pop-up.
- [ ] Same with a folder → phone B's **Download** gives one zip of the folder.
- [ ] Phone B's transfer panel shows the download's progress and speed; the download itself is as fast as before (compare with Settings → Speed test).
- [ ] Each file in Files says "from <phone name>".
- [ ] 🔗 **Send a link** from the laptop to phone B → pop-up with **Open** on B only; it's listed under "Links sent to this device".

## 4b. Devices
- [ ] Host: Settings → Devices lists the laptop and both phones (online dot, browser, address).
- [ ] **Remove** phone B → its page closes at once and shows the private page; scanning the QR again brings it back as a new device.
- [ ] Turn on **Ask me before a new device can join**, open the link on a new browser → it shows "Waiting for the host"; the PC pops up **Allow a new device?** → **Allow** → the new browser opens Drop by itself. **Don't allow** → it gets the private page.
- [ ] The name link (`http://<pc>.local:port/`) from the Connect panel opens Drop on the laptop and on the phones (if a phone can't, the number link still works).

## 5. Folder send
- [ ] Laptop: **Folder** button with a folder containing 3 levels of sub-folders and 500+ small files → structure kept exactly under `Received\`.
- [ ] Laptop: drag a folder onto the page → same result.
- [ ] Phone (Chrome Android): **+ Send → Folder** works (or is hidden if the browser can't pick folders).
- [ ] Folder with tricky names (`CON.txt`, `a:b.txt`, trailing dots, emoji) → saved with safe names, no errors.

## 6. Shared folder
- [ ] Host sets a shared folder with Browse… → guests get the Shared tab (hidden for guests when off).
- [ ] Browse into sub-folders with breadcrumbs; sort by name/size/date; search in the folder.
- [ ] Download a 10 GB folder as zip → download starts within a second, the zip opens in Windows Explorer and 7-Zip, file sizes match.
- [ ] Guests see no rename/delete/upload anywhere in Shared.

## 7. Live typing on two devices at once
- [ ] Laptop and phone open the same note. Type on the laptop → appears on the phone in under ~150 ms ("… is typing" shown).
- [ ] Both type at the same time in **different** places (top and bottom) → both edits survive; neither cursor jumps.
- [ ] Both type at the **same** spot → last writer wins, nobody's cursor jumps, at most the last keystroke is lost.
- [ ] Create, rename, reorder (drag on desktop, ⋯ → Move on phone) and delete notes → everyone sees the change.
- [ ] Copy (on the phone over http too), Paste, Clear → Undo, Save .txt, Send as file, History → restore → Undo; delete one version; Clear all (note text unchanged).
- [ ] History → tap a version → green/red changes shown → **Restore this version** / **Back**.
- [ ] 🔍 / Ctrl+Shift+F finds text in every note; tapping a result opens that note with the match selected.
- [ ] ⋯ → **Pin note** → it moves first with a pin icon on every device; **Unpin** works.
- [ ] ⋯ → **Checklist view**: tick an item on the phone → the laptop's text shows `- [x]` at once; add an item; **Remove ticked** → Undo; **Edit as text**.
- [ ] Word / character count and "Saving… / Saved ✓" are correct.

## 8. Restart persistence
- [ ] Type in a note and quit Drop within 1 second → restart → text is there.
- [ ] Kill `Drop.exe` in Task Manager while typing → restart → at most the last second lost; no `.tmp` files left in `Notes`.
- [ ] Settings, notes order, received files, shared folder survive a restart.
- [ ] Change storage folder → choose "Yes, move them" → files and notes appear from the new folder; "No" starts empty.
- [ ] Change the port → "Restart Drop" → page reconnects on the new port.
- [ ] Regenerate access key → all guests are disconnected and see the locked page; new QR works.

## 9. Theme switching
- [ ] Auto follows the OS/phone dark mode, live.
- [ ] Light ↔ Dark is instant, no white flash on reload in dark mode.
- [ ] Text contrast is readable in both themes (toolbar, hints, disabled fields).

## 10. Phone layout
- [ ] Portrait 360–430 px: bottom tabs (Notes · Files · Shared · Settings), + Send button, no sideways scrolling anywhere.
- [ ] Landscape: still usable, nothing cut off.
- [ ] Typing in a note: keyboard doesn't cover the text being typed; the tab bar hides while typing.
- [ ] All buttons are easy to hit with a thumb (≥ 44 px).
- [ ] Tablet (768–1023 px): icon rail + notes and files side by side. Desktop ≥ 1024 px: sidebar with devices and QR; drag the splitter between notes and files.
- [ ] Keyboard only on desktop: Tab through everything with visible focus rings; Ctrl+K search, Ctrl+S save note, Esc closes dialogs.

## 11. Start with Windows
- [ ] Turn on (tray or Settings) → sign out and in → Drop starts **silently** in the tray (no browser window).
- [ ] Turn off → not started at next login. Registry: `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\Drop` added/removed.
- [ ] Moving `Drop.exe` after enabling: toggle off/on again to update the path.

## 12. Speed and privacy
- [ ] Settings → Speed test shows download/upload MB/s close to the Wi-Fi's real capability.
- [ ] Large transfer on 5 GHz: Drop.exe CPU stays low and memory stays under ~100 MB.
- [ ] With the internet unplugged (router only), everything above still works.
- [ ] Browser DevTools → Network on a guest: no request goes anywhere except the host.
