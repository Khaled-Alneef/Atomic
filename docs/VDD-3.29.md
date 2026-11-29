# Atomic — Version Description Document

**Version 3.29** · 29 November 2026

---

## 1. Identification

| | |
|---|---|
| System name | Atomic |
| Version | 3.29 |
| Release date | 2026-11-29 |
| Repository | https://github.com/Khaled-Alneef/Atomic |
| Target platform | Windows 10 / 11, 64-bit |
| Delivered as | `Atomic.zip` — one **GitHub release asset** holding the ~11 MB **bridge installer** as its only `Atomic.exe`, and the app's folder packed as `app.zip` |
| At the tag | `Atomic.exe` / `Atomic.zip` — the bridge, for installs predating 2.0 |
| Asset size | 135,859,330 bytes |
| Asset SHA-256 | `3d654adac2137bc5bf428b8f00985eb26e85c3e34692dc6ee860bfb197e0a77b` |
| App exe SHA-256 | `33545dba21e9953bd81c6446803e6ca60542373531c3f48cca0b36a45da2a569` (`app\Atomic.exe`, 8,501,071 bytes) |
| Bridge SHA-256 | `2bd75086458aa5ae8e93bf940a71a894df7cfff03cdec6970aa96f1c54c1940f` (11,204,813 bytes) — the bridge extracted from the asset, so the tag and the asset carry the same one |
| Preceded by | 3.28 — `docs/VDD-3.28.md` |

---

## 2. System overview

Unchanged from 3.28.

---

## 3. Inventory of materials released

As 3.28 §3. No module added or removed.

**Changes since the last release** (`git log released/3.28..released/3.29`):

| Commit | Summary |
|---|---|
| 9affe79 | Streaming opens faster, holds its peers, and says truthfully what is loaded |
| fd4ca6a | The banner's cover is asked for at its drawn size, so a 3asq cover is sharp |
| 8314ada | F11 switches in one clean step, without the classic caption or a shifted bar |
| afd94a6 | Drawn icons are painted at every device ratio, not the primary screen's |
| 424d63c | Atomic 3.29 |

---

## 4. What this version provides

**F11 is one clean step, both ways, and faster.** Going into or out of
full screen used to flash Windows' old classic title bar over the app's
own bar for a frame, draw the bar 9px off, show the page over the bar's
place, or nudge the old picture for a frame. Now the screen goes from the
old picture to the finished new one with nothing between, landing in about
150 ms going in and 185 ms coming out.

**Drawn icons are sharp on every screen.** The search glass, the clear
"×", the maximise/restore mark and the bin/plus glyph icons were drawn
once at the primary monitor's scale and stretched on any other — the
owner's "blurred" search icon on his 125% laptop panel beside a 100%
primary.

**3asq covers on the Home and Discover banners are sharp.** The banner
handed the browser the full upload (Kingdom's is 1440x2048) for a
168x226 box; it now asks for the cover at its drawn size, as every grid
card already did.

**Streaming** (9affe79): streams open faster and hold their peers, and the
loaded band and Loaded Time read the file's own index instead of a
proportion. Its commit message carries the measurements.

---

## 5. Design notes

**Where the classic caption came from.** The main window is frameless but
keeps `WS_CAPTION | WS_THICKFRAME` so Aero Snap works, and
`window_chrome.keep_snap_styles` put them back on every window-state change
— the change *into* full screen included, so Windows painted its caption on
the full-screen window. `ensure_snap_styles` now leaves a full-screen
window alone, and when it restores the bits it does so with `WS_VISIBLE`
cleared through `SetWindowLong` (never `ShowWindow`), so user32 paints
nothing — the same trick as Chromium's `ScopedRedrawLock`.

**Why a still over the window.** Every ordering inside the window left a
frame where one part had moved and another had not: Edge's page windows
move the instant they are told and Qt paints a beat later, and Windows
moves a maximised window 9 device px past every edge before Qt has a
picture for that rect. `window_chrome.ScreenCurtain` BitBlts the monitor
into a bitmap, shows it in a plain system `Static` window — owned by the
main window and topmost, never a Qt child (`web_pages._covered` reads any
visible Qt child as an overlay and put the pages down for one) — while the
window rearranges underneath with Qt painting once at the end
(`_paint_once_under` / `_painted_once`), and lifts it 16 ms after. Three
traps on the way, each measured: a Qt window with
`WindowTransparentForInput` is layered and drew nothing; a freshly shown
Qt window is not painted until the event loop exposes it; and Qt's
`show()` resets an owner set by hand, which left the still under the
window.

**Icons at every ratio.** `widgets.drawn_icon` paints one pixmap per device
ratio (Windows' steps to 300% plus every connected screen) sized with
`ceil` — Qt asks for size x ratio rounded up, and the old `int()` sizing
made a 17px pixmap at 125% that came back re-tagged 1.18 and stretched
even on a matching screen.

---

## 6. Configuration and user data

Unchanged from 3.28.

## 7. External interfaces

Unchanged from 3.28.

## 8. Installation and removal

Unchanged from 3.28 §8.

---

## 9. Known limitations

Carried forward from 3.28 §9, and:

- **F11's still costs ~40 ms before anything moves** — about 25 ms of it is
  the GPU handing over the monitor's pixels. The switch lands later than
  the first glitchy frame used to (≈20 ms), and in one step.
- **The maximise square is as soft as before on a 125% screen**: its 1.2px
  stroke straddles device pixels however it is drawn (measured 73.6% ->
  73.1% in-between pixels). A thicker stroke would be a look change.
- **Once in five exits, a 256px block of the Home banner was unpainted for
  a frame ~580 ms after F11** — Edge re-rasterising the page after the
  resize, after the still had lifted.
- **The freeze watcher costs ~3 ms per 100 ms sample** of the interpreter
  (median 3.2 ms over 200 samples) — measured while splitting F11's time,
  left alone because it guards against the 3.28 crash.

---

## 10. Verification performed

All on the other monitor (1920x1080 at 125%, the laptop panel), a copy of
his data, through `rig.py`, filmed at the panel's rate with a separate
sampler.

**F11, isolated:** a bare window built like the main one, four presses —
0 caption frames without `keep_snap_styles`, the caption with it, 0 with
the full-screen guard.

**F11, frozen build, 5 presses each way:** classic caption 8 -> 0 frames
(against the original code), bar shifted 11 -> 0, page over the bar 7 ->
0, the 9px nudge 3 -> 0; every frame either the old picture or the new
one; the windowed bar pixel-identical to before after every exit; no
blank page on entry (0 of 5); F11 from a non-maximised window clean and
back to the same rectangle. Landing medians 254/237 ms -> 150/185 ms.

**Icons:** photographed at device pixels on the 125% panel before and
after; the glass's in-between pixels 47.7% -> 40.4%, inked pixels 130 ->
114 at the same peak. Isolated: every ratio returns the pixmap drawn for
it (14px at 1.25 -> 18x18 at 1.25).

**Banner:** Kingdom (WAN) and One Piece photographed on Home before and
after at device pixels; the server's resample of the same file checked
clean in isolation.

**Release build:** Defender clean on the app exe, the bridge and the
asset; the archive read back for 3.29 in both version places and
`ScreenCurtain` / `drawn_icon` present.

**Not exercised:** his 100% primary monitor (rule 14 keeps tests off it;
100% draws the same pixmaps as before); the player's and the reader's own
full screen, which do not go through `main.toggle_fullscreen`; a reading
title on the Discover banner (the rotation showed only series).
