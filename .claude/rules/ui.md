# UI rules

Read this before non-trivial UI work (`ui-engineer`).

## Where things live

    src/main.py              window, sidebar, navigation, page transitions, full screen
    src/windows/             one module per page - home, tracker (Anime/Reading/Series),
                             games, link_grid (shared by apps + websites);
                             plus three full-window overlays opened over the
                             page stack, not in it: player, reader, details
                             (the title page a card's body opens - facts +
                             episode/chapter list; the round cover button
                             resumes, and that split is settled)
    src/helpers/theme.py     palette constants + the whole app stylesheet
    src/helpers/widgets.py   GlassPage, Card, toasts, scroll_area, hover-cursor registry
    src/helpers/storage.py   JSON persistence
    src/helpers/nav_config.py sidebar order and section visibility

## Non-optional conventions

- **Colours from `theme`, never a literal.** `BG`, `SURFACE`, `ACCENT`,
  `TEXT`, `BORDER`, `CARD_*` etc. live at the top of theme.py; six are
  fixed by the app's colour spec, the rest derived. A hardcoded
  `#7c6ff2` is a bug even when it matches today.
- **Pages rebuild from scratch on every visit and sort change** - never
  keep state in a widget that must survive; it lives in the saved JSON
  or it doesn't exist.
- **Save with `storage.update_entry(file, id, fields)` for one entry,
  never a whole list back from a page.** Several pages share a file,
  each holding its own copy loaded at build time - writing the whole
  list restores a snapshot that may be minutes stale. Shipped defect:
  reordering a game erased freshly imported games.
- **New clickable thing → `widgets.Card`** (hover highlight, hand
  cursor, click signals already handled). A plain widget needing the
  hand cursor gets `use_hover_cursor(widget)`. Never call `setCursor`
  and leave it set - see cursor trap below.
- **Messages → `show_toast`/`finish_toast`, not QMessageBox.** Dialogs
  only for something the user must decide or not miss. For work that
  takes a moment, a sticky toast (`duration_ms=None`) updated via
  `finish_toast` so the box re-reads instead of blinking. Title case:
  "Updating...", "Updated Successfully", "There is No New Update", "No
  New Games Found".

## Traps already paid for

- **Over the video, native or nothing.** mpv renders into a native child
  window (`player.VideoSurface`), and on Windows a native child paints
  above every non-native sibling whatever `raise_()` was told. The
  loading logo was a plain child of the player page and had therefore
  **never once been visible** - drawn every frame, underneath the video
  surface. Anything that must appear over the video is either
  `_make_native`'d itself or a child of something that is; that is what
  `player.StartupBackdrop` is, and why the logo lives inside it.
- **A Leave is not proof the pointer went away.** It is also what the
  pointer arriving on a raised sibling looks like. The reader's floating
  chapter controls are children of the page over the strip's viewport,
  so reaching for one fired the viewport's Leave and hid the button
  under the cursor - "the lower bar never appears". Ask where the
  pointer actually is (`QApplication.widgetAt(QCursor.pos())`, which
  hit-tests the widget tree and so has no scale factor in it) before
  acting on a Leave. The same fix is in `tracker._CardHoverRelay`.
- **Never position with `mapToGlobal()`.** On two monitors at different
  scale factors it returns coordinates divided by the *other* screen's
  factor - toasts landed 200px off. `window.geometry()` is already
  global; use it.
- **Scale pixmaps by `devicePixelRatio` and tag the result**, or images
  blur on any non-100% display (see the sidebar logo in main.py).
- **QListWidget draws items with the widget's font, not the QSS
  `::item` font-family.** Set the font on the widget too or the rule is
  silently ignored.
- **Cursors:** a widget holds the hand cursor only while the pointer is
  genuinely inside it (Enter/Leave); Qt loses track after a modal
  dialog closes - that's why `native_cursor.py` and the main.py
  watchdog exist. Don't "fix" a cursor problem by setting one
  permanently.
- **Window state changes** (maximized ↔ full screen) go through
  `theme.without_window_animation`.

## House style

Comments explain *why*, often recording what failed and what was
measured - match that density and voice. A comment restating the code
is noise; "this is not mapToGlobal because..." is the point.

## Every visible change is checked on a screenshot, from his side of the glass

**His rule, 2 September 2026**: *"make it a rule to test any UI
modifications on screenshots from the user POV!"*

It was written after three changes in one session that were verified in
a browser and shipped broken in the app - the pictures on Games and Apps,
the sidebar fold, the website logos. Every one of them would have been
caught by one screenshot of the running window.

So, for anything he can see:

1. **Run the real app** and photograph the real window - `QScreen.
   grabWindow(0)` cropped to the window's own geometry. A WebView2 page
   is a native child window and Qt excludes it from `widget.grab()`, so
   a Qt-side grab shows a hole where the page is; only a screen capture
   is what he sees.
2. **Photograph the state he described**, not a neighbouring one: the
   page he named, at the size he runs, mid-animation if the complaint is
   about an animation.
3. **Look at the picture before saying it works.** A route that answers
   200 and a DOM that says `complete === true` are not the claim being
   made; the claim is about pixels.
4. A page rendered in another browser is a *step*, never the evidence.
   The app runs WebView2 inside a Qt window at his DPI - none of which
   Chrome-in-a-pane reproduces.
5. **Say which screenshots were taken.** "Verified on Games, Apps and
   Websites at 1400x900" is a finding; silence about it is a claim.

Never test against real user data while doing it - point `APPDATA` at a
copy first (`.claude/rules/testing.md`), which is enough here because
`storage.DATA_DIR` and `web/backend.DATA_DIR` both read it.

## How deep to dig

Routine visible fix (colour, layout tweak, known cause) → go straight to
the change. Save tracing/profiling/multi-pass digging for a genuinely
unknown cause or a critical bug (broken functionality, data-loss risk) -
guessing there is worse than taking the time. If unsure which case
applies, say so.

## The search suggestion panel is patched twice, and the second one wins

`helpers/global_search_visual_patch` rebuilds the panel, and
`helpers/global_search_list_polish_patch` then **replaces** several of
its methods outright - `__init__`, `set_query`, `_on_discover_ready`,
`closeEvent`, `mousePressEvent`. It installs after, so a change made in
the visual patch's `on_discover_ready` never runs.

Caught on a screenshot, 3 September 2026: cast rows added to the panel
drew through the polish patch's generic title path instead, wearing
"Watch - Person" as their meta and carrying a payload that would have
sent a click to a details page for a person. The fix is one
implementation both call - `visual.add_face_row` - not a copy in each.
This is `.claude/rules/testing.md`'s "a wrapper that replaced the
patched function outright, so the fix had never run", and the way to
catch it is to photograph the thing rather than read the diff.

## A rect read inside a `content-visibility` card is not free

Measured 3 September 2026, chasing "the cards transition while
fold/unfold the sidebar on Manhwa and Movies still not the same as
series and anime".

`.gc` carries `content-visibility: auto`, so Chromium skips the layout
of every card off screen. Asking for a rectangle **inside** one - the
`<img>`, say - forces that skipped subtree to be laid out. `sweepLazy`
did exactly that, for every pending picture, and it runs on every
scroll and at the end of every fold (`endFold` dispatches a resize).

On a scrolled Movies or Manhwa page that is 850 pending pictures.
Measured against 900 cards with layout dirty:

    reading the card's rect     median 0.6ms   worst 1.0ms
    reading the image's rect    median 0.8ms   worst 890.8ms

**The 890ms is a one-off and the control is what proved it** - two more
passes of the same pair measured 0.7-1.8ms for both, because Chromium
had by then realised the 900 subtrees. It is still a real freeze, and it
lands the first time a freshly-scrolled page is folded or scrolled,
which is precisely where he saw it. Series has five pending pictures and
never pays it at all.

So: read the rectangle of the **contained** element, never of something
inside it. The card is what `content-visibility` is on, its own rect
costs nothing, and the picture is centred in it - which is all a
"is this near the viewport" test needs.

The same reasoning removed the fold's own scan: `hostFold` read a rect
for every card in the grid, twice, to find the ~45 that move. A grid is
row-major so `top` never decreases, and the visible band is found by
bisection - ten reads instead of nine hundred. His log measured what it
had cost: prep 0.8ms at 31 cards against 3.6ms at 917, with the same 45
cards moving on both.

## The Qt reader's targets are image pixels, not logical ones

Measured 4 September 2026, after "the manga still has no size and
quality as before in Qt" - the second report in a row about the same
thing, and the first fix had matched Qt's *numbers* while getting their
*units* wrong.

`windows/reader.py`'s chain: `_on_page_width` picks a target
(MEDIUM_TARGET_WIDTH manga 1100 / manhwa 762 / manhua 762,
STRIP_TARGET_WIDTH 762, or the scan's own width capped to the window),
`_decode_page_job` scales the page to that many **pixels**, and
`_tagged` hands the pixmap to Qt with the screen's device ratio on it.
So a 1100-pixel page occupies 1100/1.25 = **880 logical pixels** on his
panel and is blitted one image pixel to one screen pixel.

Reading those numbers as CSS pixels makes every page 1.25x too wide
*and* upscaled by the compositor on top - bigger and softer, which were
his two words. Dividing by the device ratio is what makes it Qt:

    Kingdom 883   1326px scan -> 1326 image px -> 1061 CSS (1:1)
    Kingdom 885    829px scan -> 1100 image px ->  880 CSS
    Eternal Sup.   800px strip ->  762 image px ->  610 CSS (a downscale)
    any spread                 -> the column, as reader._show fits it

The other half is **who resamples**. Qt resampled once, in the decode,
with SmoothTransformation. A browser handed the scan at its own
resolution and a CSS width resamples on every paint with the compositor's
filter, which on line art is what softens the inking. So the reader asks
the proxy for the page at its drawn width in device pixels
(`?w=<px>&exact=1`, web/server._scaled) and draws the answer 1:1 - Qt's
pipeline, and measurably so: served pixel count equals device pixel count
on every page of the four chapters checked.

Two consequences worth knowing: the served image must not feed back into
the sizing (`_natW/_natH` pin each page's *own* size, or the next pass
reads its own last answer and the page walks), and `_scaled` needs an
`exact` mode - the card path's "already about the right size, leave it"
shortcut would skip precisely the resample this depends on.

## Two CSS traps this app has now paid for

**`background` shorthand on a styled checkbox.** A genre tick drawn with
`appearance: none` took its unchecked colours fine and refused the
checked ones - the element matched `:checked`, `--accent` resolved on it,
and the computed background stayed the ground colour *even when set
inline*. The shorthand resets `background-image` with it, and Chromium
keeps a checkbox's own rendering in that slot under `appearance: none`.
Longhand `background-color` works. Measured 4 September 2026.

**`accent-color` is not "make the checkbox match the theme".** It tints
the tick's fill when the box is on; the box itself stays the platform's
white square, which on this ground is the brightest thing on the page.
The owner asked for the theme colour and that property does not give it -
the control has to be taken out of the paint and drawn.

## The reader draws a page exactly as its site does (5 September 2026)

His ask: *"3asq manga page size and sharpness: make it like the source
site exactly on size and quality, also the other sites like TeamX and
others"*. Measured on each of his hosts, reader page plus stylesheets
plus one chapter's images, and the live 3asq page in a 1638px viewport
(1327 of 1638 for a 1327px scan): **every site draws a page at its own
width in CSS px, capped to the column** - Madara's `.reading-content img
{max-width:100%}`, olympustaff's natural `.manga-chapter-img`, Lava's
`.reader-area{max-width:800px} img{width:100%}` on 800px pages. app.js
`targetFor` is now exactly `min(naturalWidth, column)` and `sizePage`
draws each page at its own width; the medium floors (manga 1100, strips
762) that made the app differ are gone - an 829px 3asq chapter drew at
1100, a 1.33x enlargement the site never makes, and that enlargement
was the "sharpness". His 4 September ask to enlarge narrow scans is
superseded by this one and the code says so. `askForExact` still asks
the proxy for the device pixels once (LANCZOS + unsharp, measured 13.53
against the browser stretch's 10.18), so the app is the site's size and
at least its sharpness. The Qt fallback reader follows the same rule in
device pixels (`_on_page_width`). Remember his primary panel is
2560x1440 at 125% (2048x1152 logical - `QScreen.geometry()` is
logical), which is why his reader log says `column=1976` at `dpr=1.25`.

## A programmatic track pick must not open the tracks panel (5 September 2026)

`_pick_track` fell back to `_open_tracks_panel(rebuild=True)` whenever
`_sync_track_rows` answered False - which it also does for "no tracks
panel is open" - and `_new_panel(rebuild=True)` creates one. Every
automatic pick (`_apply_audio_default`, `_apply_remembered_track`,
`_auto_select_arabic_track`) therefore opened the Audio and Subtitle
Tracks panel, and a muxed pick from the Subtitles panel replaced that
panel with it. Reproduced offscreen with the real unbound methods on a
stub page (`tracks_panel_harness.py`); guarded on an open tracks panel,
all five cases leave the panels as they were and the open-panel control
still repaints in place.

## Two page sizes in one chapter were the cover shrinker, not the reader (5 September 2026)

His picture of Kingdom 883: one page a third narrower than the next.
Measured: 3asq serves every single page of 883 at 1326x1920 and 884 at
1306x1920 (and the same bytes to the app's request, a browser's, and
one with no Referer); his image cache held 269 chapter pages at
816-829x1200, 883's pages 3-10 among them, written in one burst two
minutes before pages 2 and 11 arrived at full size. The writer is
`helpers/images.shrink_existing`, the launch-time pass that re-encodes
any cache file over 300KB to the *cover* bounds (PORTRAIT_MAX_H 1200,
LANDSCAPE_MAX_W 2560 - the 2760x1917 spread was on disk at 2560x1778,
to the pixel). It had already destroyed the Qt reader's pages once (the
note above PAGES_DIR) and was moved off them; the web proxy's `web_`
files stayed in its path. The old chapter-wide width stretched shrunk
pages back up, softly, which hid it; drawing each page at its own file's
size showed it.

Three fixes: the pass skips `web_` files; the image route re-fetches a
cached page once when the reader asks for more pixels than the file
has (backend.fetch_image(refresh=True)) and replaces the shrunk file
with the host's original - seven such lines on the frozen build as 883
was read; and because a page already decoded from a shrunk file keeps
its pinned width until the chapter is reopened, a one-off launch pass
(backend.heal_shrunk_pages) deletes every `web_` file that carries the
shrinker's exact signature - portrait at 1200 tall or landscape at 2560
wide, over 200KB - and marks the cache so it never runs twice. Harnessed:
a planted 816px page came back 1306px on the first exact request and
was not re-asked; the pass left a 1326px `web_` page alone and shrank a
cover to 829px; the heal removed the two signature files and kept the
real page, a small cover and a Qt cover.

## Wheel, touchpad and the reader, measured from the screen (5 September 2026)

His asks: touchpad two-finger scrolling stutters on Watch and Read while
cards load (laptop), and "make the scrolling in the reader smooth exactly
like the scrolling in movies page". Measured with `.claude/skills/test/
scrollmeasure.py` (sampler.py at 240Hz over a band of the window, the
band's vertical shift per distinct frame) on the frozen build:

    Movies, 5 notches   130 frames, steps 1-27px (median 4), 0 dead
    reader, 5 notches   5 frames, 125px each - one jump per notch

The page's own line says the rest: `web page: what=glide, frames=33,
ms=133, gapMax=10` per notch on Movies, nothing in the reader, because
app.js's wheel glide returned early for the reader on a note that its
scrolling was "already smooth" - with Chromium's wheel animation off
(webview2_host._BROWSER_ARGS) the browser's own is one 100px jump. The
exclusion is gone; the reader logs the same 33-frame glide now (73
frames for 3 notches, sampled).

**The touchpad tell is cadence as well as size.** A precision touchpad
streams wheel events at 60-120Hz, and a flick's deltas pass NOTCH_MIN_PX
(50), so the size test alone handed every larger delta of a flick to the
130ms glide, re-aimed a few milliseconds apart on the main thread while
pictures decoded. An event under 40ms after a finger event is a finger
now (FINGER_GAP_MS); a stream of 40 events at 12ms measured 40 native
frames of 31px and no glide line. `sweepLazy` reports itself when it
costs over 8ms (`lazy sweep slow`), so his laptop can say what this
machine cannot reproduce.

Three rig traps paid for on the way, all now in rig.py: SendInput's
wheel goes to the keyboard-focus window and dies in the Qt host once
focus has left a page - post WM_MOUSEWHEEL to the window under the
pointer instead (`wheelto`); the reader's back chevron is under a bar
that hides, so a click there without a hover lands on the page and the
reader stays open (which is how a "throttled after the reader" theory
was born and then killed - measure which document received the event:
the page logs `route=`); and `Stop-Process -Name Atomic` leaves a
source-run `python.exe` alive with its window, so the rig drives the
old instance - stop by command line, and read `src/data/atomic.log`,
which is where a source run logs.

## A web view dies with its page, and before it (5 September 2026)

His report, with a log from another device: *"the pages becomes empty
for no reason no buttons no grid nothing at ALL"*. Nothing disposed a
`WebView2Page`'s WinForms form or its control when the Qt page was
deleted - and a page is rebuilt on every visit - so every visit left
Edge's document running behind the one on screen. His log proved it:
`wrapped C/C++ object of type WebView2Page has been deleted` raised
inside `_got_message`, a dead page's document still posting. Measured
here on his build, sixteen sidebar switches in 21s: Edge renderer
processes **7 -> 14**, their memory **476MB -> 1105MB**, six of those
errors, and **9 of 18 arrivals drew**. The orphans keep their pull
loops (`moreOnScroll`) and share the renderer with the live page, which
is what an empty page waiting on its fetch looks like on a machine with
less to share.

`webview2_host._open` holds every undisposed pair; `_WebPage.event` and
`WebReader.event` call `view.dispose()` on `DeferredDelete`, before the
native window goes, and the `destroyed` signal is the fallback. After:
renderers **6 -> 6**, 445MB, every arrival drew, `WebView2: disposed,
live=1` in the log. A navigation that does not arrive now logs its
`WebErrorStatus` and is retried `NAV_RETRIES` times, not forever and not
silently, and `web route slow:` in the log names any `/api/` answer over
a second.

Two rig traps paid for on the way: an exe copy run from a **new path**
raises the Windows firewall prompt, which takes the keyboard (the cold
"before" run's Ctrl+6 never arrived - run the old build from the repo
root path, which already has a rule, and never touch that dialog); and
`rig.find()` only accepts a process named `Atomic.exe`, so a copy called
anything else finds no window.

## A manga spread is drawn at the column's width (5 September 2026)

His ask: *"make the double pages in the Manga fit in width and make sure
it works in all resolutions monitors! (ONLY IN MANGA, and keep the
single pages as is)"*. Under the site's rule (`targetFor`, min of the
scan and the column) a spread wider than the column already filled it
and a narrower one did not: measured through the app's own pages route,
Kingdom (WAN) ch.886 opens on a 2760x1917 spread and ch.885 ends on a
1205x880 one beside 1327px singles, and the second drew at 60% of the
1991px column on his panel. app.js `sizePage` now gives a spread the
live column (`fillSpreads`, manga only, the same medium test `paged`
uses), zoom still multiplies, singles keep the site's rule, and the
reader logs `reader spread` with scan, column and drawn once per real
change. Measured on the frozen build, ch.885's spread: column 1991 ->
drawn 1991; a 1920x1080 window -> 1464 of 1464; 1366x768 -> 1022 of
1022; the singles' own line unchanged at 1327.

Rig trap paid for: the window comes back at whatever size it was closed
at, and its frame ignores SW_MAXIMIZE - set the maximised rect with
SetWindowPos *after* the app has applied its saved geometry (about four
seconds in), and check `rig.find()`'s rect before clicking.

## A spread ignores the zoom; manga singles are 85% (6 September 2026)

His morning report on the column rule above: *"the manga double page
still does not fill the width!!!!"*, beside *"decrease the Manga ONLY
SINGLE PAGES width by 15% keeping the good quality"*. The reader's zoom
is remembered between sessions (`atomic.reader.zoom`), and a spread was
drawn at column x zoom along with everything else - a reader zoomed out
by hand (which is what a smaller single page looks like when done by
hand) shrank the double page too. `sizePage` now draws a spread at the
live column whatever the zoom; the zoom multiplies single pages only.
A paged manga scan is drawn at `MANGA_SINGLE_SCALE` (0.85) of its own
width; spreads and strip-shaped pages are untouched, and the proxy's
one resample (askForExact) is the quality. Measured on the frozen
build, Kingdom (WAN) ch.885: `reader sized ... scan=1327x1920,
target=1128, drawn=1128`, and at 70% zoom `reader spread ...
scan=1205x880, column=1991, drawn=1991, zoom=70` - the single beside it
at 790, the spread edge to edge.

## The player steps forward only on a known season end (6 September 2026)

His report: *"why is Reacher showing me S01E09 while the E08 is the last
ep of the season"* - after the same press had stepped to S02E01 here.
`_fetch_meta_worker` asked the network for Cinemeta's episode list on
every open and never the disk file the details page had just written
(`meta-series-<id>.json`, stremio.fetch_meta_cached), so on a device
where Cinemeta was slow or refused `_meta_aired` stayed None and the
season's length was `DEFAULT_SEASON_EPISODES`'s guess of 12. The disk
answers first now, and `_change_episode` steps forward only past a
`_known_season_end` (the aired list, or `latest_available` naming this
season); while Cinemeta has not answered the press says "Checking the
season's episode list..." and asks again, and a title Cinemeta has no
list for keeps the guesses as before (`_meta_answered`). Harnessed on
the real unbound methods (`h_nextseason2.py`), and S01E08 -> S02E01
photographed again on the frozen build.

The manga reader has no side gutter now (`.reader.paged` padding 0,
`availableWidth` reads the computed padding): his zoomed-in single pages
had stopped at the same width as the spreads, 30px short of the window
each side. Measured: column 1991 -> 2051 on his panel (the scrollbar's
12px is what remains).

A title saved after it was watched starts at History's position
(`details._seed_progress_from_history`): the player and reader write
`history.touch(progress=...)` for unsaved titles too, and a save was
throwing it away - "it says S01E01 until something is watched".

## Every "next" is season-aware, from the map on disk (6 September 2026)

His two follow-ups on Reacher: *"Reacher still shows S01E09"* (the
resume), then *"the resume button takes me to the correct ep now, but
the cards in the main page and the history still show S01E09"*. Three
more places computed episode + 1 inside the season: `_starting_episode`
(ran in the constructor before the map was even requested, so a resume
after E08 asked for E09 and `_apply_meta_bounds` then clamped it back,
never forward - that clamp now rolls into season+1 when the map has
one), `_prefetch_next_episode` / `_maybe_prewarm_next` (one
`_next_target` now), and server's card labels (`_last_mark`, `_one_on`
-> `_season_step`, which reads `meta-series-<id>.json` through an
mtime-keyed cache). The player seeds `_meta_aired` from
`stremio.cached_meta` before anything is decided. Harnessed
(`h_resume.py`, `h_label.py`) and photographed: Reacher stored S01E08,
the Home card reads S02E01, the ring opens S02E01.

## Home's banner art was written by a page that no longer runs (6 September 2026)

His screenshot from the other device: Home opening straight on
"Watching", no banner. `backend.hero_for` drew only an entry carrying
`hero_backdrop`, and that field is written by `windows/home`'s
`_hero_backdrop_worker` - the Qt Home - while the Home on screen has
been the web page since 31 August. A fresh install therefore never gets
the field; this machine had it from the Qt days, which is why it never
reproduced here until the art was stripped from a copy (16 fields).
`hero_for` now falls back to the entry's cover the way a Discover row's
banner is built (`poster: True`, the cover as ground and cover, the IMDb
id carried so app.js `heroFor` asks `/api/featured` for TMDB's wide art
and logo). Photographed on the frozen build against the stripped copy at
2560 and 1920 wide: the banner is there, with the wide art in.

Second report from the same device after the cover fallback: still no
banner. A library brought over from another machine can carry
`cover_path` into that machine's cache and nothing else, so
`cover_url(entry)` is empty there while every card still draws (a card
asks `/api/cover` for its picture). `hero_for` now returns a banner for
any titled entry (`poster: True`, ground and cover empty), and app.js
`heroFor` asks `/api/cover` for the banner's cover the way a card does,
keeps it hidden until it has decoded, and lets the blurred ground take
it until `/api/featured` brings TMDB's wide art. Reproduced and
photographed on a copy with every art field stripped and no image cache
(the closest this machine can get to his other device): the banner is
there at 2560 and 1920 wide, with the wide art, logo and cover in.

**The logo had the same cause, found two months later** (3 November
2026: *"The Eternal Supreme has a logo but it is not appearing in the
home page banner!"*). Its entry read `hero_logo: null` beside a
`hero_backdrop` of 31 August, both written by the Qt Home, while the
logo had been in logo_cache since 27 September, fetched by the chapter
list. The backdrop kept the page off `/api/featured`, so nothing ever
asked. `backend.hero_for` now falls back to the file on disk
(`artwork.cached_logo`, Home built in 59ms) and a banner still without
one asks `/api/herologo` (`app.js` `wearLogo`). Photographed on the
frozen build: all six slides wear one logo each, and with the file
deleted from a copy the route fetched it 1.12s after the page drew. The
fields the Qt Home wrote are leftovers: read them as hints, not verdicts.

## A resolution group folds in place (6 September 2026)

His recording: *"the folding and unfolding of the resolution sources in
the ep list page is not smooth at all"*. A heading click called
`_fill_rows`, which threw every row in the panel away and built every
row again - Reacher's 1080P group is forty-one cards - and then the list
jumped to its new length. `details._GroupBody` holds a group's rows
now, built once on the first open, and the fold animates its
maximumHeight on `widgets.SmoothTween`, the sidebar's own tween at the
panel's refresh; the heading is restyled in place. Measured on the
frozen build, from the log line each fold writes:

    first version   opened built=37ms frames=0 over 260ms   (a jump)
                    closed frames=13 over 225ms             (Qt's 60Hz tick)
    now             opened built=17ms frames=56 over 224ms
                    closed frames=43 over 220ms, opened frames=44 over 220ms

The zero was the forty-one new cards being polished by the event loop
after `build()` returned, under the animation's clock; the first
animation now starts one event-loop turn later. A late batch of sources
still rebuilds the panel (`_on_sources`) and `_open_source_groups` is
what survives it. See CLAUDE.md rule 13 for the refresh rule landed the
same day (helpers/changes).

## The reader's bar moves the window; a landed slide lets go of its pictures (6 September 2026)

His ask: *"make the window draggable from the upper bar in the reader
mode while in not fullscreen"*. The reader covers the window's own bar
and its bar is inside Edge, where a press never reaches Qt. WebView2's
non-client region support (`IsNonClientRegionSupportEnabled`, set in
`webview2_host._ready`; SDK 1.0.3856 and runtime 152 both carry it)
treats an element styled `app-region: drag` as the host window's
caption, so Windows runs its own move loop - the same thing
`window_chrome.begin_window_drag` gets from `startSystemMove`. app.css
marks `.rbar` and excludes its controls; app.js marks the document `fs`
when it is exactly the screen's size, and `body.fs .rbar` is not a drag
region. Measured on the frozen build in a 1600x900 window: a press on
the bar's empty part dragged by (+300,+160) moved the window by exactly
(300,160); a press on the chapter dropdown moved it 0; in full screen
the same drag moved it 0.

The other finding from last night's switch measurement, Atomic's own
process 256MB -> 676MB over sixteen sidebar switches: a page grab at his
window and device ratio is 3222x1747 pixels, 22.5MB, two per switch,
and `PageSlide` kept both reachable through the closure cycle its
`on_done` makes with the `slide` variable in main._show_page, so the
pixel data waited on a generational collection. `_finish` now drops the
callback and both pictures the moment the slide lands.

## The glide moves the page by a distance, never to a position (6 September 2026)

His report on 1.10.270: *"the page started to move opposite side when I
scroll for the first ticks"*, then *"the issue of scrolling happens in
all pages!!!!"*. app.js's wheel glide wrote an absolute `scrollTop`
each frame from where the notch found the view, so anything that moved
the page inside its 130ms was undone by the next frame - and the
undoing is what the eye sees, a page going the wrong way for a tick.
Measured on the frozen build with a continuous wheel-down at four
notches a second over a Discover page still filling: **376px and 164px
jumps up**, exactly at the two batches, because the first fill threw
every strip away and rebuilt them (one frame of a page with no strips,
scroll clamped to it). On a slow device the same thing happens on every
catalogue page: the first live batch adds the filter ticks above the
grid during the user's first ticks, Chromium's scroll anchoring moves
the page to keep the grid in place, and the glide moved it back.

Two changes. `pullDiscover` swaps only the blocks whose titles changed,
in place (a strip's height does not depend on its cards), appends new
sections, and compensates `scrollTop` by the banner's height when the
banner arrives. And the glide applies the *increment* of its eased curve
to wherever the page is - a move from elsewhere is kept, the notch still
travels its distance, a notch mid-glide re-aims from the current view
plus what is still owed, one frame chain at a time (`glideOn`). The
glide line now carries `moved` and `movedMax`: how far something else
moved the page under it, so his log names the trigger on his machine.

## The frame's timestamp is older than the handler that scheduled it (6 September 2026)

His laptop log on 1.10.272, wheeling down on Movies, the position each
notch found: **1506, 1503, 1500, 1494, 1490, 1478**, then 2206 when the
burst ended - *"it is taking me up while I scroll down, so there is not
a big move in pixels but it feels disgusting"*. The relative glide's
clock starts in the wheel handler with `performance.now()`; the
animation-frame callback that follows carries the frame's *start*
timestamp, which lies before that (MDN's own note: compared against a
`performance.now()` taken just ahead of it, the frame time is in the
past). So the first frame after every notch computed a negative time,
the ease-out went negative, and the frame applied a step backwards -
which the old absolute glide overwrote a frame later and the relative
one kept, while a burst of notches restarted the curve before it could
recover. At 60Hz the lag reaches a whole frame; at 165Hz here the same
bursts measured monotonic, which is why this never reproduced on this
machine and the instrument (`wheel=` on the glide line) is what found
it. `t` is clamped at zero. What other apps on the engine do: VS Code
animates its own wheel scrolling in script as this does; plain Electron
apps take Chromium's compositor curve, which was measured here on 1
September as a 660ms dribble and turned off (webview2_host).

## A web view is revealed once, dark, with its document (6 September 2026)

His report: *"while I am scrolling in the 3asq readings there is a
black stutter"* - with the trigger, once asked: leave the chapter, enter
it again, scroll fast. Sampled at the screen's rate (`sampler.py`) on
Kingdom (WAN) 886, the frames of a re-entry, no wheel at all: the
details page, the reader widget's ground for 57ms, **a pure white frame
for 25ms**, the WinForms form's ground for 67ms, the details page
showing through again for 85ms, a 100ms fade to dark, a dark hold of
840ms, then the pages. Two greys told the layers apart - 14 is the
form's back colour, 19 the document's ground - and a trace on the Qt
side placed the white frame 200ms *before* the document had navigated:
`WebView2Page` creates its form parked at -32000 and `_navigated`
reveals it, but the reader's `follow()` resizes the widget first and
`_fit` sized the child at 0,0, dragging the empty control on screen
early. Two changes in webview2_host: a child with no document is sized
where it is parked (`SWP_NOMOVE`, a `_parked` flag so the reveal's fit
still moves it even at an unchanged size - the first version of that
left the reader off screen for good), and the control's
`DefaultBackgroundColor` is the app's ground, the colour WebView2 shows
before a first paint and for a frame on any resize. After: the details
page, one dark hold of about 400ms, the pages, and they arrive at 0.64s
after the click against 0.9s.

Under a fast wheel two more things showed as page-sized ground frames
mid-scroll: the reader's pictures were asked for only 800px ahead, less
than one screen (`LAZY_MARGIN_READER_PX`, four screens now), and the
exact-size copy replaced a visible page before it was decoded
(`askForExact` decodes the probe first). Ground frames per re-entry at
25 notches a second, source tree: 5, 2, 1 before; 1, 2, 0 with the
look-ahead; 0, 1, 0 with both. The bench is `drive_flash.py` beside
`rig.py`; it targets only the window its own launch created, so an
instance he has open is left alone.

What measured as *not* it, so it is not re-dug: the exact-size swap
alone (switched off: same three entry frames), the spread's box getting
its width a frame before its shape (real, a 1547px jolt of the strip on
entry, fixed in `sizePage` - but not the flicker), and any large scroll
step (the steps around every ground frame were 40-70px).

## Mouse buttons 4 and 5 reach the reader; Downloads is drawn again where it stood (7 September 2026)

His asks: *"make the 4th and 5th buttons in the mouse work in all pages
including reader and vid player"*, *"when I press cancel or pause or the
ep load finish in the download page, do not make it take me to the page
top when it reloads!!!"*, *"add cancel all and pause all buttons in
downloads page"*, and a Resolution option in the download dialogs.

**The reader.** app.js forwards the X buttons as `Alt+Left`/`Alt+Right`
(`auxclick`), and `WebReader._app_key` took only Escape and F, so the
reader was the one surface that dropped them. `go_back` closes the
chapter; `go_forward` sends the page `{key: "ArrowRight"}` through
`view.tell`, and `hostMessage` dispatches it as a keydown - the next
chapter by the key the reader already answers to. Frozen build, Kingdom
(WAN) 885 open: button 5 drew 886 (`reader sized ... scan=1325x1920`,
photographed with the chapter's title page), button 4 logged
`WebView2: disposed` and the details page was back.

**Downloads.** Every row button and Clear Finished went through
`go('downloads')`, which empties the page and builds it at scrollTop 0.
`redrawDownloads` reads the offset, rebuilds, and puts it back on the
next frame, and logs `web page: what=downloads redrawn, at=N, now=N` so
his log names what happened on his machine. Measured on the frozen
build with a padded 34-row queue scrolled to 1000: Resume on a row
below the fold `at=1000, now=1000`, Pause on the same row `at=1000,
now=1000`, and the title column of the screenshot after the Pause is
pixel-identical to the one before it (0 of 749,280 px differ). Pause
All / Resume All / Cancel All sit in the header and each is drawn only
when it has something to act on - with nothing running the header shows
Resume All, Cancel All and Clear Finished, and after Cancel All only
Clear Finished (photographed). Cancel All confirms first, on the Qt side
(`web_pages._queue_action`, `widgets.confirm`): 11 cancelled, 23 done
and 1 failed kept.

**The dialogs.** The episode dialog's Resolution row (Best Available,
4K, 1080p, 720p, 480p) is `queue_episode(quality=)`, the strings
`streams.matching_quality` already speaks; the chapter dialog's Page
width row (Original, 1600, 1200, 900) is `queue_chapters(max_width=)`,
applied once per page by `downloads._shrink_page` (LANCZOS, JPEG q90;
an image already narrow enough is written untouched). Both photographed
on the frozen build, and both picks read back off the queue file.

Three rig traps paid for: a card's cover **resumes playback** and its
title line opens the details - a double-click on the cover opened the
player; a junk queued row fails within 0.1s (`find_streams` answers
`0 rows | nothing answered`), so a Pause aimed at it lands on nothing -
a real job running ahead is what keeps a queued row's Pause up; and the
Download Episodes button sits lower on a title with a two-line summary
(y=1011 on Attack on Titan against 971 on Reacher, window-relative
physical px).

## Eight visible asks of 7 September 2026, and where each one lives

His list, in his order, with the picture each was checked against on
the frozen build (1.10.280, a copy of his data, 2578x1398):

- **Downloads say how much is here.** `server._size_text` puts
  "123 MB / 456 MB · 27%" after the worker's line; the pull and the
  swarm write `bytes_done`/`bytes_total` beside the fraction, a chapter
  job counts pages and says nothing. Photographed: "Downloading ·
  9.0 MB/s · 4 connections · 30 MB / 200 MB · 15%".
- **The statistics window is a grid.** `add_stat`'s label-beside-value
  blocks each sized themselves, so "Doing" sat at one edge and
  "Playing" adrift in the middle. `_open_stats_panel` builds a
  QGridLayout per group now - a name column of `STATS_NAME_WIDTH`, a
  value column, two facts a row - and Playback holds his six facts
  (Resolution, Video FPS, Display, Video, Audio, Loaded Time - the old
  Buffer). The decode, bitrate, drop, cadence and sync rows left the
  panel, not `_playback_stats`. Photographed with every value under
  the one above it.
- **The tracks panel is Audio.** The file's subtitle tracks were rows
  of the Subtitles panel already ("in this file"), so
  `_open_tracks_panel` holds audio only, `_sync_track_rows` ignores
  subtitle changes, and the bar button's tooltip and the pill's say
  Audio. Photographed: "Audio" with the Japanese and English rows.
- **Two drawn icons** (`helpers/drawn_icons`): the audio button is the
  waveform he sent (seven bars), and every globe is the sidebar's
  Websites globe - the player's settings button, the Qt reader's site
  button, and the web reader's (inline SVG of the same paths in
  app.js, `GLOBE_SVG`). The E9D9 and E774 glyph constants are gone.
  Drawn at 1x to 2x so the strokes stay crisp on his panel;
  photographed on the bar and on the reader's bar. Not touched: the
  Subtitles button's translate glyph, which has a globe in it but is
  a different picture.
- **The lower bar is composed per-pixel once a frame is live**, the
  way the top bar has been since 30 August: `player_top_bar_live_patch`
  takes the controls bar through the same `_compose`/`_set_layered`
  (`_bars`), a drag on the seek strip recomposes as it moves
  (`_Recompose.DRAG`, held-button moves only - a bare hover would be a
  composition per pointer event over a 2560px strip), and the relay is
  installed on the controls at the first layout (`_relay_controls`),
  since they are built after the top bar. **The veil and the
  composition are exclusive modes of one window**: the controls arrive
  in the veil's SetLayeredWindowAttributes mode, so `_set_layered`
  clears and sets the style bit once and drops the veil's record, and
  drops it again on the way out so the next load is veiled as before.
  Photographed playing and paused: seek strip, times and buttons at
  full strength, the video through every other pixel.
- **The volume flyout is his picture**: an outline speaker with three
  waves (one at a whisper), a bar whose reached part is white and whose
  rest is `theme.VOLUME_OSD_REST`, a white knob ringed
  `VOLUME_OSD_KNOB_RING`, on a 220px square. Rendered offscreen at 100,
  30 and 0, then photographed on the frozen build.

Rig traps paid for on the way: Ctrl+1 goes to the web page when it
holds the keyboard, so use the sidebar's own item; the Watching row
reorders after a playback, so photograph it before clicking a card;
the lower bar hides itself about two seconds into playback, so the
shot follows the pointer move by 0.15s or is taken paused.

## Nine more, the same evening (7 September 2026)

His second list after seeing 1.10.280, each against its picture on the
frozen build (1.10.281) unless said otherwise:

- **The seek strip's unplayed part is very light grey**
  (`theme.SEEK_REST`, the buffered band `SEEK_BUFFERED`), and the bar's
  volume groove takes the same rest with no frame behind it; the "100%"
  beside it is white. Photographed live.
- **The waveform is painted, not a QIcon.** A QIcon on the 40px button
  came out soft and clipped at the edges on his 125% panel ("blurred
  ... truncated"); `drawn_icons.IconButton` paints the picture in its
  own paintEvent on the QSS ground `_icon_button_style` gives every bar
  button, and the bars span the whole icon box. The speed button is
  the same factory with the app's face ("1x" at 14pt, no border).
- **The globe is his own picture.** The reference he sent is a globe
  drawn as a network - curved lines with dots at their joints - and it
  is in neither Segoe icon face: every glyph of both fonts was scored
  against its ink (an IoU over dilated masks), and the nearest were
  plain circles and E774. The image was recovered from the session's
  own transcript and its white ink kept as a 35x35 alpha mask
  (`drawn_icons.GLOBE_PNG_B64`), drawn tinted on the player's settings
  button, the Qt reader's site button, the web reader's (a CSS mask of
  the same bytes, app.js `GLOBE_MASK`) and the sidebar's Websites icon for
  one build - he asked for that one back the same evening ("retrieve
  the websites Icon in the main sidebar ONLY IT"), so rail_anim keeps
  its own animated globe. Photographed on the bar, the reader's bar and
  the sidebar.
- **The flyout's track is a fixed gradient**: white to the middle
  (100% of the 0-200 range), then `theme.VOLUME_OSD_GAIN` (yellow,
  orange, DANGER's red) to the end, the knob riding over it - "its idea
  is to show the levels of vol after the 100%". Rendered offscreen at
  100, 30 and 0; photographed at 100.
- **The steppers' entries read as fields**: `theme.INPUT_BG` on a
  bordered rounded box, the accent border on focus. Photographed in
  the Subtitles panel (Delay, Size, Vertical Position).
- **The lower bar is composed from the start**, loading included; only
  the top bar keeps the loading look until a frame is live
  (`refresh_live_bar`). Photographed 2.5s after the click, over the
  loading backdrop.
- **The right time is what is left** ("-17:33" beside "6:37"), dashes
  until a duration is known.
- **The reader's keys work before any click, and zoom by 10%.**
  Measured on the source tree with `GetGUIThreadInfo`: the keyboard
  stays on the Qt window while the reader opens - the WinForms
  `Focus()` declines and a `SetFocus` on the control's handle does not
  move it either (`webview2_host.focus_view` says "declined") - so the
  page heard nothing until a click. `WebReader.keyPressEvent` forwards
  every reader key the Qt side receives to the page by its
  KeyboardEvent name (`_PAGE_KEYS`, through `view.tell`, the path button
  5 already used), app.js scrolls the PageUp/PageDown/Home/End/Space
  ones by hand (a synthetic keydown scrolls nothing), and F goes
  straight to full screen. Ctrl+wheel zooms (`readerWheel`, logged as
  `reader wheel`), `ZOOM_STEP` is 0.1 for the keys, the bar's buttons
  and the wheel. Source tree: "=" at +4s forwarded and zoomed 100 -> 110
  with no click; a posted Ctrl+wheel 120 -> 130 -> 120.
  Frozen build, the same with the label photographed with the bar up:
  "=" at +4s with no click -> 110%, two posted Ctrl+wheels -> 130%
  (the log's `reader wheel` lines at 110 and 120 as they arrived),
  "-" -> 120%; the focus log read "keyboard declined (Focus=False)"
  throughout, so every one of those went through the Qt side.

Three rig traps paid for: the reading music's "visible press" lands
about 8-11s after a chapter opens and takes the keyboard to the browser
for two seconds - a key sent then tests nothing; `rig.key` cannot name
the OEM keys, so "=" is virtual key 0xBB and "-" 0xBD (`d.py keyvk`);
and a Ctrl+wheel is posted as WM_MOUSEWHEEL with MK_CONTROL to the
window under the pointer (`ctrlwheelto`), since SendInput's wheel goes
to the keyboard's window.

## Six more, the same night (7 September 2026)

- **Back from a search lands on Discover.** The results are a route
  inside Discover's own view, so history back stepped over them to the
  page before (Series, his report). `WebDiscoverPage.back_within`
  shows `#discover` and `main.go_back` asks the page first - `go_back`
  itself, not `navigate_back`: the page's Alt+Left (app.js auxclick for
  button 4, `web_pages._AS_QT`) reaches the history shortcut directly,
  which is why the first cut, one level up, drew Home on the frozen
  build.
- **"Hide them from the Home page too" hides.** The setting was read
  by the sidebar alone; `server._home` now drops the hidden pages'
  rows from Watching/Reading (`_home_key`: series:cat_anime,
  manga:cat_manga, ...) and the Games / Quick Apps / Websites blocks by
  their keys. Harnessed: anime rows and the Games block gone with the
  box ticked, back with it clear.
- **A title under Anime is not under Series too.** `_search` drops the
  Anime section's ids from Series when both are in, and app.js
  `mergeSections` removes those cards when Anime arrives late (AniList
  refusing puts it 5s behind). Harnessed on "attack on titan": Anime
  holds it, Series holds only the spin-offs.
- **The catalogue filter keeps walking** past a kind the server left
  running (`pullGenre` polls every `GENRE_PENDING_POLL_MS` while
  `pending`; the late rows carry the reached cursor - see
  integrations.md).
- **The waveform is thinner** (0.075 of the box, from 0.11) and the
  caption buttons' glyphs are 7pt, from 9 (`window_chrome._window_button`).
- **Countdowns tick.** The banner's schedule line and every schedule
  row carry the time (`next_at`, `at`); app.js `tickCountdowns`
  rewrites them every 30s with the server's own words
  (`formatCountdown`: "2d 5h 23m" / "any moment now"; the schedule
  rows' short form "3h 4m" / "now"), and a passed time is looked up
  again behind the Home draw (integrations.md).

Photographed on the frozen build (1.10.284, a copy of his data): Home
with Games and Quick Apps hidden and the caption glyphs at 7pt; a
Schedule click on "Swallowed Star" at "Looking this title up..." 2.5s
in and the Season 5 list by 9s; the Anime page's Romance tick reading
"2 of 61 · looking for more" at 3s and "29 of 88" with a full row at
25s; "attack on titan" answering in 1.5s with the late sections logged
at +2.8s and +6.0s and back landing on Discover; the schedule's
countdowns "4h 0m" -> "3h 59m" and "1d 0h" -> "23h 59m" across 66s with
no redraw between. Two things the first frozen pass found: a strip card
carried no key, so a late Anime section could not take Attack on Titan
out of Series (cardFor now sets `pid`/`ptitle` like gridCard), and the
server module had never imported its logger, so the schedule worker
raised after writing - see integrations.md for what it wrote.

## The player's first frame, and the bars that gave it away (12 September 2026)

His picture: the app's own sidebar and search bar, the page area blank,
and the player's seek strip drawn across the bottom of it - *"when I
play any episode this shows for < 1 sec then enters the vid player"*.
The 11 September report ("some freezed screen from inside the player
for ~1sec") is the same frame.

Measured on the build he was running, a copy of his data, the screen
sampled at 60Hz through a resume from a Home card: the press, **287ms
with nothing on screen changing at all**, then the page as a flat
ground with its two bars and no backdrop and no logo, and the real
loading frame only at **+502ms** - 215ms of half-built player. The
cause is ordering, not speed: `PlayerPage.__init__` ended with
`QTimer.singleShot(0, self._start)`, and `_start` is what puts the
loading frame up - one event-loop turn *after* `open_player` has shown
the page. The page is a native window (its video surface, backdrop and
bars are native, and Qt promotes every ancestor of a native child), so
between `show()` and its first paint its HWND carries no pixels of its
own and whatever was underneath shows through, while the bars - layered
native children - compose themselves at once. That is his picture
exactly.

**The frame is composed in two halves, and the halves are the point.**
`_prime_artwork()` reads the backdrop and logo in the constructor
(`artwork.cached`: three `stat()`s, 0.05ms, plus a 2.5-37ms decode; no
request, where `artwork.deliver` answers on a worker thread 200ms
later). `reveal_loading_frame()` then composes, paints and reveals -
called by `open_player` in the same call as `show()`.

The first cut did the whole thing in the constructor, with the page
still hidden, and he measured the cost from the other side: *"now there
is a delay when I click to start the ep it takes ~1.5 sec"*. **The
first `_show_loading` of a page costs ~450ms while the page is hidden
and 2-4ms once it is shown** - every open, not once per session. It is
not the artwork (the same 391ms with the picture set after the call)
and not Python (the statements inside `_layout_overlays` sum to 1ms
under cProfile); it is Qt realising the page's native children against
a parent that is not on screen. So composing happens *after* `show()`,
and what stops his picture coming back is that `top_bar` and `controls`
are hidden in the constructor and only woken at the end of
`reveal_loading_frame` - the exposed milliseconds can then show the
page he pressed on and nothing else.

Measured on the frozen build after, two opens: the press, ~340ms of the
page he pressed on, **one 16-18ms frame** with the page area blank and
no player chrome, the whole loading screen at **+353ms**, the bars at
+373ms. Photographed: the blank frame carries no bar, the next carries
backdrop, logo, title and seek strip.

**And the fix that had never run.** `player.open_player` is not what
the app calls: `helpers/player_watch_threshold_patch` replaced it with
a *copy* carrying one change (no watched tick on open), and the copy
had drifted - no `web_pages.overlay_opened(page)` (so the Home document
under the player was never put down) and no
`webview2_host.keyboard_to_qt(page)` (so the 11 September F11 fix had
never once run when the player opened over a web page). It is a flag
now, `player.MARK_WATCHED_ON_OPEN`, and there is one implementation.
F11 checked on the frozen build from inside the player: maximised
(-9,-9,2569,1389) -> full screen (0,0,2560,1440) -> back. This is
testing.md's "a wrapper that replaced the patched function outright";
when a fix in `open_player`, `_start` or any other patched entry point
seems to do nothing, print `player.open_player.__qualname__` before
reading the code.

## The redesign: monochrome, Netflix + 1367 (1 October 2026)

His ask: redesign the whole app's look and motion after netflix.com,
1367studio.com and a24.raviklaassens.com. His picks: dark (Netflix +
1367), **monochrome** accent, all surfaces in stages (web pages, then
the Qt shell, then the details page, then the player's bars), and four
effects - Netflix hover cards, 1367 reveals + pill header, page
cross-fades, Netflix's numbered Top 10. Stage 1 (palette + web pages)
landed first; the curves are app.css's `--ease-out` (1367, arrivals),
`--ease-drawer` (A24, things opening), `--ease-card` (Netflix, hover),
read off each site's computed styles, not guessed.

- **White is the accent.** A pressed or chosen thing is white with
  `--ink` (black) on it - theme.ON_ACCENT / ON_ACCENT_DEEP are black now.
  DANGER and SUCCESS keep their hues; they mean something.
- **A reveal never plays on a redraw.** Rule 13 redraws list pages on
  every change; app.js `go(route, {quiet: true})` is a redraw and
  `reveal()` does nothing during it. Grid cards rise whenever they are
  new; rows, shelf cards and list rows only when the route arrives.
- **Visible fast, settle slow.** Opacity over .45s, transform over .9s:
  measured, Discover's first content is 0.6s after the click warm and
  0.8-0.9s cold on both the old and the new build - the fade must not
  add to the page's own load (rule 7). Glides measured gapMax 4-8ms.
- **A colour baked into a file does not follow the theme.**
  game_art's letterboxed tiles carried the old navy panel; a launch pass
  (`repaint_posters`) refills it in place, and `backend.local_url` puts
  the file's mtime in the image token because the route's day-long
  max-age kept the old picture after a restart.
- **A test copy's games.json points into his real image cache.** Cover
  paths are absolute, so a copy shows his real files, not the copy's -
  repoint them into the copy before judging a cached image.

**Stage 2, the Qt shell (same day).** Page changes cross-fade
(widgets.PageFade) and the title bar draws its search group into a
capsule once a page scrolls (window_chrome.TitleBar.set_compact, fed by
app.js `{action:'scrolled'}` on crossing PILL_AT_PX only). What it cost
to get right, so it is not re-paid:

- **A web page cannot be grabbed, so the old slide moved blank ground.**
  PageFade reads the old page off the screen (QScreen.grabWindow(0),
  25-26ms) and paints it with the ground laid over at a rising alpha -
  2.0-3.3ms a frame, 64-78 frames.
- **A layered native child (WS_EX_LAYERED + SetLayeredWindowAttributes)
  is never drawn in this window**, styled before or after its first
  paint. The player's bars get away with it; a page-sized child did not.
- **Order is everything.** The picture goes up before the new page is
  built (building creates native windows and flashed ground for a
  frame), the new page stays hidden until the fade lands (shown
  underneath, its native host stacks above any fade), and the fade is
  repainted in the same call that hides the old page (Qt skips a widget
  obscured by a native window, so the uncovered area was empty for a
  frame). Sampled at the panel's rate: no ground frame in 8 + 6 switches.
- **Measure a fade by brightness per distinct frame (sampler.py on a
  band), never by a "lit pixel" threshold or by full-window grabs.** The
  threshold read a half-faded dark page as black, and a 40ms full-window
  grab tears (old page on top, new below); both sent the work down a
  wrong path for an hour.
- The fade is ease-in-out (`SmoothTween(curve=)`): on the default
  ease-out the old page was gone by 70-100ms of 280.

**Stage 3, the details page (same day).** Serif display title, mono
eyebrows, outline pills, Netflix's white Play and grey secondary, rows
with hairlines instead of boxes (a selector sheet on `_rows_host`), an
outlined DONE, and an entrance: `_Entrance` blits the backdrop and the
two halves (identity rises, panel slides in on A24's drawer) for 620ms.
The page is pictured **off screen** - shown with WA_DontShowOnScreen,
grabbed, hidden, then shown for real with the entrance on it. Grabbed
before any show the pictures were blank; grabbed after the real show,
the 58ms of grabbing was a frame of bare ground (3 of 3 runs, 0 of 3 in
a control with no entrance). The same day the old page slide's vertical
half and ANIM_DURATION_MS were removed at his word (rule 11);
PageSlide remains for the sidebar swap, which still uses it.

**Stage 4 and his round of fixes (same day).** The player's seek strip
is Netflix's in monochrome (theme.SEEK_REST mid grey, buffered light,
played white) and grows under the pointer; times are Cascadia Mono, the
episode title Bahnschrift. The display face everywhere is **Bahnschrift**
- "Sitka Display" resolved to nothing in Chromium (Times fallback) and
to a serif in Qt, and he read both as Times New Roman. Also from his
list: Discover keeps only medium Top 10s (no Latest Chapters / Reading,
"Other Readings"), deduplicated by title; cast pictures are rounded
squares; banners open nothing and their dashes are 22px hit boxes with
a 1367 "01 / 06" counter, no arc; select arrows are drawn 16px in; the
details page has an exit (`_Exit`) over a screen capture of the page it
covers, taken at open. **The full-screen bar's click mask also clips its
painting** - the capsule must be in the mask (`apply_fullscreen_mask`)
or it shows only inside the field's and the buttons' own rects.
Rig trap paid for: Home keeps its scroll across F11, and a click aimed
at a Watching card landed on the Games row and launched Battle.net on
his machine - scroll Home to the top and check the target before a
click on Home.

**Cards lean toward the pointer (same day, his ask).** app.js `tiltStep`:
one pointermove listener on the page, one rAF update, the *card's* rect
only (never the picture's - content-visibility), writing --rx/--ry on the
hovered picture; app.css composes them with the Netflix growth (--s) in
one transform. 9 degrees at 760px perspective moves a picture's near edge
3-7px, inside the card's 8px padding, so paint containment never clips
it. Measured with a lean live under the pointer: glides 4-8ms, as before.


## A page over a web view has to take the keyboard itself (5 November 2026)

His report: *"the search for the ep or ch in the ep and ch list pages does not
write!!!!!"*. A press on a web page's card leaves the Win32 focus on its
`Chrome_WidgetWin_1`, and `overlay_opened` parks that window off screen with the
focus still in it. Read off the frozen build with `GetGUIThreadInfo` from
outside: after a click on the field the focus was still that hidden window, a
key sent there vanished, and the same key sent to the Qt window typed and
filtered. So a field draws its caret and types nothing, and a caret is no proof.
`open_details` takes the keyboard (`webview2_host.keyboard_to_qt`, which also
brings Escape and R back) and `_close_now` returns it (`keyboard_holder` /
`keyboard_back`), read back on the Home view after Escape. Every
`widgets.search_field` also takes it on a press. **To test focus without having
it**, send the key to `hwndFocus`, where a real key would land, not to the top
window: the rig's `type` posts to the top window and passes either way.

## A chapter is read when its end is reached (5 November 2026)

His word: *"what happened to making the chapter readed only if the end reached
in readings???????"*. The 18 October work gave the reader a `done` flag for
Continue and left the mark where it was, on open. `app.js` `checkEnd` writes the
mark now, once, when the end row is on screen and the last page has settled
(decoded, or failed and hidden); with no scroll yet, every page must have
settled, which leaves only a chapter that truly fits a screen. It runs on scroll
rather than in the 400ms save, because leaving inside that pause cancels the
save. `/api/opened` keeps the title moving up History and Home on open.
Measured on the frozen build, Black Clover 392, 20 pages: no mark on open, at
page 0 or at page 16; `c392` once the end row came up. The Qt reader, which runs
only on a machine with no WebView2, still marks on open. Marks written by the
old rule stay as they are: nothing says which were really finished.

## The notifications bell (7 November 2026)

His ask: a bell left of the search field listing new episodes and chapters
of what he saved, a count bottom-right like Downloads', a Settings >
Notifications tab (episodes/chapters, new versions; the bell shows while
either is on - a third "show the button" switch was his to remove), each
row with its title's cover and the count waiting after its number ("(2
Unread Chapters)", counted from Home's `_progress_text`), and a ring - the bell swings on its crown with swooshes trailing it
(`window_chrome.BellButton`, 900ms, inside rule 7; BELL_ICON 24 and a
1.85 stroke, a tiny bit over the section icons, at his word). The data is
`helpers/notifications` (disk only; the first sight of a title is its
baseline, an episode older than RECENT_DAYS is never news); the window is
`helpers/notification_panel`. Two things paid for on the frozen build:

- **A Qt Popup takes the foreground when it shows**, and with it the
  keyboard from the page underneath - the rig's guard stopped the app on
  the first press. `WA_ShowWithoutActivating` keeps it; Qt still closes a
  Popup on an outside press through its own grab.
- **`SmoothTween.running` is a property.** `running()` raised in the bell's
  enterEvent and mousePressEvent, so the press never became a click - and
  the offscreen check had only set the swing by hand. Drive the real event
  path (QTest.mouseClick) before the build.

`rig.click` now accepts a popup whose owning process is the one it launched
(the panel is its own top-level window).
- **`storage.load("")` is the data directory**, and storage quarantines
  what it cannot open by renaming it: an update item (no file) asked
  `notifications.entry_for` for its entry, and a test copy's whole data
  folder became `Atomic.corrupt`. `entry_for` takes only the two saved
  lists now. Never hand storage a name built from data.
- **Each saved title has its own switch** (his ask, the same night): a
  44px bell beside Save on the episode/chapter page (`details._NotifyToggle`,
  the bar's `paint_bell`, crossed out when off), shown only while saved,
  writing `notify` onto the entry. A muted title's baseline keeps moving
  in `notifications.scan`, so switching it back on brings no backlog, and
  its items leave the list and the count at once (`muted_ids`). The off
  ink is white at 60%, not TEXT_MUTED - the ground is translucent over the
  title's art, and a mid grey vanished on a light one.


## A self-running Qt object never calls a lambda (14 November 2026)

His report: *"the app just crashed when I used the Eng Embedded!!!!!"*, then
*"this crash sometimes also happens when changing the source while inside the
video player, or the subtitles"*. Windows' record of it, three times since 4
November: an access violation in python313 at +0x6955b, which is
COPY_FREE_VARS - the first instruction of a closure, loading its cells - and
the crash record's UI thread reading `<invalid frame>`. Native code called a
Python function that had been freed. On 14 November the same fault arrived
inside `DispatchMessageW` as a .NET AccessViolationException, because
WinForms' DoEvents pump was the loop that happened to deliver it.

The function was `_tile_motion`'s `lambda value: on_step(float(value))`, wired
to each panel row's hover `QVariantAnimation`. A pick, a source change or a
subtitle change rebuilds the panel: the old rows are hidden (a Leave, so the
animation starts running back), unparented and deleteLater'd. Until that
delete runs the C++ row and its animation are alive, but the row's Python side
is garbage - and **PyQt lets the cyclic collector clear a connected lambda
with it**, on whatever thread the collector happens to run. The animation's
next frame calls the freed lambda. Reproduced offscreen under `-X dev`
(scratch `h_animfree.py`): six rebuilt rows' animations ticked after one
`gc.collect()` faulted with his exact record, 3 of 3; with no collection 6 of
6 ticked; with the slot a bound method, 3 of 3 survived.

So: **anything that fires on its own - a QTimer, a QVariantAnimation, a
QPropertyAnimation - owned by a widget that can be thrown away is wired to a
method, never a lambda or a `partial`.** PyQt holds a bound method by weak
reference, so a dead owner means the tick calls nothing. Signals only input
can fire (a button's `clicked`) cannot reach a hidden, deleteLater'd widget
and are not the risk. The player page's own three timers
(player_top_bar_live_patch: the bar's 150ms refresh, Space's hold and guard)
were moved to methods the same day; a scan of every `QTimer` /
`*Animation` constructed in a function and connected to a lambda or partial
found nothing else but the main window's DPI timer, which lives as long as
the app.

**The other side of the same weak reference: cleanup on `destroyed` can
silently never run** (15 November 2026). His picture: four dark corners left
on the video after picking a source in Resolution & Source. A panel's smooth
corners (`_SmoothCorners`) are sibling windows, so nothing Qt does to the
panel takes them with it, and the only thing that ever removed them was
`destroyed -> self._drop`. Once `_close_panel` drops the page's reference,
the panel's wrapper and its corners object form a cycle nothing points at; a
collection before the deleteLater lands frees the bound method, and the
signal fires into nothing. Harnessed (scratch `h_corners.py`, a real panel):
0 of 4 pieces left without a collection, **4 of 4 on screen with one**, and 0
of 4 through `_close_panel`, which now calls `corners.release()` while
everything is alive. So **a thing that must disappear with a widget is taken
down by whoever retires the widget**, not by a Python slot on its
`destroyed`. Two other `destroyed.connect(self._...)` sites exist
(`widgets.py` overlay `_finish`, `web_reader._card_closed`) and were not
examined that day.

## A web view inside a Qt page gets a parent of its own (9 December 2026)

The details page's lower sheet (`details._MoreSheet`, his ask: "when I scroll
down on any read or watch, it shows its collection ... and related and
suggestions ... just like Youtube!") is a `WebView2Page` that slides up over
the page. Made a child of the page itself, **Qt gave every sibling a native
window** - the identity column, the panel, the pull - and with them the page,
the page stack and the sidebar. Measured from outside on the window tree: the
Movies page's container then stood above the details page in the z-order and
covered the open sheet, where the build before has no native window for any
of them. `WA_DontCreateNativeAncestors` stops the ancestors, not the siblings.
So the view lives in `_holder`, an empty, mouse-transparent widget over the
page, and the tree is the old one plus the sheet's own window. Two more from
the same pass: the holder must be `#Bare` and transparent (a plain QWidget
takes the app's ground from the stylesheet and painted a flat (5,5,5) over the
whole page), and the sheet is hidden before anything opens over the page or
the page is pictured for its exit - a native window paints over every Qt
sibling and cannot be grabbed.

Measured on the source tree: open 94 frames over 564ms, close 74 over 444ms
(a frame every ~6ms on this 165Hz panel). A title opened from the sheet comes
back to the sheet open where he left it.

Rig traps paid for: a posted wheel reaches Qt only under the real pointer, so
the sheet was opened by its pull; with one of his windows over the test
monitor, `ChildWindowFromPointEx` lands on windows a real click would not (it
ignores window regions and WM_NCHITTEST) - hit-test like Windows does, or post
to the target's own window (scratch `cov.py`).

**The sheet is the page going on, not a panel (same day, his second look).**
*"make it transparent, and do not make it comes from bottom to top, make it
like Netflix design!"* A web view cannot be see-through over Qt, so the sheet
stands on the page's own picture: `_MoreSheet._ground` renders the page with
`DrawWindowBackground` alone (prepare_entrance's picture), saves it, and the
document takes it as its ground (`html.sheetdoc`, `--sheetground`). Opening,
a veil (`_SheetShade`: a picture of the page, then that ground at a rising
opacity) cross-fades the page to its bare backdrop; the view, already showing
the same pixels, takes its place in one step; the document's own veil
darkens and the rows rise, staggered. Closing runs it back.

**The veil's clock, measured.** On a SmoothTween it ran 16 frames over 246ms
with its paint at 0.5ms a frame - a 15.6ms timer tick, the same quantising
his log shows for PageFade (22 frames over ~280ms). Stepped on widgets' vblank
ticker (`details._VBlankTween`): 58-59 frames over ~242ms open, 72-73 over
~302ms closed, 0.45ms of paint a frame, three runs each. Translucent over the
live page it was no faster: the paint was never the cost.

**A card with no picture wears the app's mark**: the faint mark is the
picture's own CSS ground, and a failed card picture is given a transparent
pixel (app.js BLANK_PIXEL) - only stripping its source left Chromium's
broken-image glyph in the corner.

**Third round: one page scrolled, run in the document (same day).** *"make
it smooth scrolling like I am really going down not the page is coming up
(add an animation of the original page going up and the new page coming
from down)"*. Qt cannot move a Qt page and a native web view as one surface,
so the whole scroll is the document's: the host pictures the page as it
stands (`page.grab()` -> `under`), the document lays it at `#sheetunder` and
answers `ready` once it is decoded (36-55ms measured), the view takes the
page's place showing those pixels, and the picture goes up a screen while
`#page` comes up one - one curve, one duration, transforms only. Measured
from the document's own frames: 137-174 frames over 723ms in, 136 over 562ms
out. On the way back the host takes the view away only on `gone`, when the
picture is home. The veil and its vblank tween of the round before are gone.
The two kinds of suggestion are tabs (`sheettabs` - not `tabs`, which go()
reads as Saved/History's own tab row and drew a second bar), of the
catalogue's grid cards. A wheel over the episode/chapter panel stays the
list's (`DetailsPage.wheelEvent` keeps it) - not exercised live: a posted
wheel reaches Qt only under the real pointer.

**A page's own wheel has to be claimed from the app-wide relay.** His report
the same evening: "the scroll wheel is still moving the ep list wheel wherever
the cursor is". `widgets._EdgeWheelRelay` (installed on the application)
forwards any notch over something that scrolls nothing to the nearest scroll
area - on the details page, always the episode list - so
`DetailsPage.wheelEvent` never ran. A page now answers
`wheel_claims(widget)`; True and the relay leaves the event to Qt. Reproduced
offscreen (scratch `h_wheel.py`, the offscreen platform's own cursor): a notch
over the left column moved the list 60px before, 0px after; the panel header
still 60px. A harness cannot show the page receiving it: Qt propagates only a
*spontaneous* wheel from child to parent, and a synthesized one stops at the
first widget by design.

**With the sheet up, the wheel reaches Qt, not the web view.** His report:
"it does not take me up to the original page when I scroll up". The focus
stays with the window, so the notch arrives at Qt; Qt's hit-test sees through
the sheet's mouse-transparent holder to the episode list, and the wheel relay
scrolled that hidden list. In the document the same notch was right all along
(headless Edge, a real wheel through CDP: `sheet: down` at the top - scratch
`cdp_wheel.mjs`). Now `wheel_claims` claims everything while the sheet is up
and `_MoreSheet.forward_wheel` hands the notch to the document as its own
(`{wheel}` -> a dispatched WheelEvent the glide takes, never read as a
finger). Frozen build, notches posted to the window: three down glided the
cards 0 -> 151px, up came back to the top and then out (`dir=out`).

**At 125% the glide stops a few pixels short of 0** - his log, the second
report the same evening: the wheel did reach the sheet's document (its
`sheet wheel` diag lines), and every notch up "at the top" read top=1..4, so
`scrollTop <= 0` never held and the way back never fired. The rig's monitor is
100%, where the glide lands on 0 - every test there passed. The top is now
within SHEET_TOP_SLACK_PX (8). Checked at 1.25 in headless Edge against the
frozen build's server (scratch `cdp_wheel3.mjs`): from 1, 3 and 4px a notch up
sends `sheet: down`; from 12px it glides first. **Read his log before
re-testing on the rig** - his scale is part of the bug more often than not.

**The first scroll waited on a document that was not listening yet** (his "the
first time ... it takes a few seconds"). The sheet's view was made 900ms
after the page opened, so a scroll before then made it on the spot and sent
its hand-off to a document that started listening 54-77ms later - lost, and
the 900ms safety timer showed the view with no picture (941ms measured here,
979ms in his log). Now the document says `loaded`, messages before it wait
in `_MoreSheet._tell`'s queue, and the view is made 150ms after the page
opens (8-10ms on the UI thread). Pull pressed 0.6s in: picture in place after
49-52ms (source and frozen), 31ms when pressed later. The suggestions' ground
is the title's own backdrop blurred (16px) under a light veil, fading in with
the cards; the sharp ground stays under it for the swap.

**A blank card is the mark on a slab, with a picture of nothing** (his last
two asks of 9 December 2026: "remove the borders" and "the thing that has no
cover image make it show like the search page! not an empty cover"). Two
causes: the `.blank` rule's `background` shorthand reset the image, so a card
with *no* cover showed an empty slab while one whose cover *failed* showed the
mark; and a src-less <img> keeps Chromium's placeholder frame whatever the CSS
border says. The rule sets `background-color` only now, and `lazyArt` gives a
blank card BLANK_PIXEL as its source. Checked from the frozen build's server
in headless Edge: "kingdom hearts" 13 cards, 0 without a source; a manhwa's
suggestions 20 cards, 0 without a source, the six SWAT rows the cover chain
cannot fill (their own cover URL answers a page) showing the mark.

**A collection is saved in collections.json, not series.json** (his ask the
same day: "where is the Save To My List button in the collection page").
Every entry in series.json is something the player or the tracker can open,
and a collection is neither, so `film_collections.saved` holds the list and
Saved's Watch tab draws it as collection cards grouped like the rest
(`saved_status`: Plan to Watch, Watching, Completed from its films). The
button is Discover's banner button's three faces. A Saved collection card's
cover continues the next film, like every Saved card's cover - a rig click
there started the player, which is why the rig now launches with
`ATOMIC_NO_AUDIO`.
Home's Continue Collections takes a saved collection with nothing watched
too (his next word: "it is not showing at Home page!"), with no progress line,
ordered with the rest by the later of its last opened film and its save.

**A stylesheet on a container names its target.** The details panel's
`QFrame { border; radius }` reached every QFrame inside it, and a QScrollArea
is one: the episode list wore a second rounded border, and the list's opaque
square ground (scroll_area `ground`) painted over its arcs, leaving two
hairlines that stop short of each other at the bottom-left (his picture, 9
December 2026). `QFrame#DetailsPanel` now; the list moved up-left by the
border's 1px and nothing else changed (header 0 px, list 2,460 px once
shifted). `downloads_page.py` and `player.py:3418` carry the same bare
selector and were not examined.

**A collection's film is on Home's banner** (the same evening: "if I play a
movie from a collection make it also appear in the home page banner like
other watchings"): the film he stopped in, or the next once it is watched
(`film_collections.current_films`), as a transient Movie entry placed by the
History row of the film he touched last (`_placed_as`), and Continue plays it
(`hero.film`). Left to the saved entry when the film is also saved.

## Saved is numbered lists in his own order (10 December 2026)

His ask: Saved "like the collection page as a list and numbered ...
draggable to re-sort and always when added to list make it on the bottom",
with inner tabs Movies / Series / Anime / Collections and Manga / Manhwa /
Manhua / Novels centred on the Watch | Read line (`server.SAVED_SUBTABS`;
"Other" appears only when a reading entry has that type, so nothing falls
off the page). The order **is the file's**: `save_to_library` appends, a drop
is `storage.move_entry` (`/api/saved_move`), a collection's is its key's
place in collections.json `saved` (`film_collections.move_saved`). Status is a
word on the row now, not a group; the Filter's status ticks and Select still
work on the rows. The drag moves the row live and renumbers in place - no
redraw. Driven in headless Edge over CDP (a real intercepted drag): row 01 to
04, the order the same after a fresh fetch. **A CDP drag needs a dragEnter
before its dragOvers**, or nothing on the page moves - the first run read as
a broken drag and was the test. Not driven on the frozen build: the rig has
no input that can start an HTML5 drag (rule 14 rules out SendInput).

**His second pass on Saved, the same day.** Rows 20px apart with a 2px line
from each cover down to the next (`.scov::after`, 41px = both paddings and
the border); iPhone's three-dash grip; a dead zone `.sleft` from the row's
edge through the number that never opens the title (it picks the row in
Select mode); the inner tabs on the Filter row; per-tab **Show on Home**
status ticks (`app_settings.home_statuses`, unset = every status, read by
`server._on_home` and Continue Collections); **Change Status** in Select mode
(`/api/saved_status`, the side's statuses; on Collections too since 12
December 2026, stored by `film_collections.set_status` - see integrations.md); Completed sorted to the bottom of every Saved list
and of Home's Watching/Reading rows (stable). Preferences' Saved, Schedule
and History ticks, **one each** (his next word: "separate the saved history
and schedule to be shown individually"; `app_settings.get_sidebar_sections`,
the first build's single `sections_in_sidebar` read as all three) put each
ticked one in a row above Downloads on every bar and take it off the bar
(`main.apply_sections_placement`, `TitleBar.set_sections_shown(keys)`); the
holder beside the field keeps at least the bell's width, or the field sat
43px right of centre (974 against 960 after, on a 1920px window). Photographed
on the frozen build: Select with Change Status, a click on a grip and a number
opening nothing, the Preferences tick landing live. Not driven: the Change
Status dropdown's native popup (harnessed instead), and the HTML5 drag.
The landing place of a drag is the dragged row itself, wearing a dashed
outline with its contents at 22% (his "a hover frame like a cutted boarders
to the place dragging to"); an outline, so nothing shifts when the drag
starts, and the numbers renumber live as it moves. Photographed mid-drag in
headless Edge - and a CDP drag needs **several** dragOvers per position, or
the frame never leaves the first row (one per position measured no move).

## The pages are a dock along the bottom (10 December 2026)

His ask: *"change the whole sidebar to make it at the bottom like the task
bar, and when hovered the buttons show the name under it and make the icon
have the same animations"*. `helpers/bottom_dock` is a 74px strip under the
body in the window's own layout (never over a page: a WebView2 page paints
over any non-native sibling), with every sidebar row in nav_config's blocks
and his order, thin rules between blocks, then whichever of Saved /
Schedule / History Preferences moves down, Downloads (with its count) and
Settings (with the update dot). Icons are rail_anim's at the sidebar's
340ms ramp and the gear's 1000ms turn; on hover the icon lifts 8px, a tile
washes in and the name fades in under it; the page on screen is white with
a short bar under it. Preferences, "Show the pages in a bar at the bottom"
(`app_settings.get_dock_nav`, on by default) puts the sidebar back - it is
still built, only hidden (rule 11 says removing it is his call).
**The rig cannot hover it**: a posted WM_MOUSEMOVE did not make Qt enter the
button (testing.md: a hover reads his real pointer), so the hover states
were rendered from the real paint code with `grab()` on the Windows platform
(the offscreen platform has no fonts and drew the names as boxes), and the
dock itself, a press and the lit icon were photographed on the frozen build.
**A hover check in paintEvent must fire once, never per frame** (his report
the same evening: the names "get stuck after the hover and may be super
slow to fade"). The dock's first build called `_leave()` from every paint
while the pointer was outside, and `_leave` restarts the fade from where it
stands while the fade's own tick asks for the next paint - so the clock
never advanced: measured on the real button, frozen at 0.236 for 3s, three
of three. A `_hovering` flag makes the guard fire once, and a 120ms check of
the real pointer while hovered (`_watch`) lets go of a Leave that never
came. After: 0.195-0.197s against LABEL_MS 200, and 0.30s with no Leave
sent at all. `main._MotionIconButton` restarts its non-snapping (gear)
unwind the same way on every paint; that is the hidden sidebar's, not
changed here.
**The dock's icons move as the rail's did, and the mark sweeps** (his next
asks: "make the games controller icon move slowly to the back like before,
also add a sweep animation when changing the page in the icons"). A page
icon's story is linear both ways at RAIL_HOVER_MS for the distance left and
eased only when drawn - main._RailMotion's arrangement; SmoothTween's own
ease-out had made the return fast-then-slow. Games back in 0.355s, holding
the pose for its first frames; Apps 0.909s (x2.6, as on the rail). The page
mark is the dock's, under the buttons: leading edge 240ms, trailing 420ms,
so it stretches across the gap (209px at its widest, Home to Websites) and
lands on the target at 415ms; the new icon lights over 160ms (RAIL_ACTIVE_MS).
Rendered mid-sweep from the real paint code (`grab()`, WA_DontShowOnScreen).
**An animation started by a navigation runs on a frame-capped clock** (his
report: "still not showing the sweep!"). Filmed on the frozen build with
sampler.py over the mark's strip during a real dock press: the screen did
not change for 804-833ms while the page was built, and on a wall clock the
first frame after it showed the mark half way there and 170px wide - only
the gathering half was ever seen. The mark's own ticker now advances at most
MARK_STEP_S (20ms) per tick, so a stall pauses it, and both edges ease in
and out (300/480ms) - on ease-out the leading edge had covered 58% in its
first four frames. After, the same press: the mark leaves Home, stretches
to 387px and lands on Games over 64 distinct frames (30 before). The page
build's 0.8s stall itself is unchanged. Anything else that animates on a
press that also builds a page (SmoothTween is wall-clock) will lose its
start the same way.

**Pages sweep, and the dock is small until reached for** (his asks: "make
the pages them selves also sweep on changing, and make the bar goes so small
when not hovering on it"). A page change is a shared-axis sweep in the dock's
direction (`main._sweep_between`, nav order): the outgoing page's picture in
widgets.PageFade slides SWEEP_SHARE (8%) of the width while it fades; the
incoming document slides in 6% (at most 140px) from the other side. A page
the host builds gets `sweepnow` when main shows it (`landed`) - not with its
first draw, which runs while the page is hidden under the fade (filmed: the
cards were home on the first visible frame) - and holds at the start for
SWEEP_SEEN_DELAY_MS (170): the shown page's first frame on screen came 167ms
after the fade landed while the document already said visible and ran rAF
5ms in, so no in-page signal marks it. A section change on the same page
(Movies -> Anime, Saved -> Schedule) sends `sweep` before the hash changes.
Filmed after, frozen build: Saved's rows from x=217 to 58 over ~330ms;
source: Schedule's headings from the left edge home. **The dock** rests at
24px (icons 14px, the mark 10x2) in a 24px strip the layout keeps, and is a
native window over that strip (`WA_NativeWindow`, `WA_DontCreateNativeAncestors`)
so it can grow to 74px over the page on hover (~150ms), shrinking 120ms
after the pointer leaves, over 150ms (0.25s in all; it was 0.64s and he
asked for faster) (a 120ms real-pointer check covers a lost Leave).
Rig traps: a posted move grows it and its pointer check (his real pointer
is elsewhere) shrinks it again within ~0.5s, so photograph within 0.25s;
a posted click does not reach the native dock at all - drive page changes
from the title bar's buttons. And a launch on a deleted copy starts a
fresh, empty data folder with the first-run screen: re-copy first.
**The small-until-hovered dock was taken back out at his word** ("tur it
back remove the hover thing", the same night): COMPACT_*, the grow/shrink
tweens, the pointer watch, the native window and main's `_dock_room` are
gone, and the dock is a strip in the window's layout again - 62px since his next
word ("decrease its height a bit"; 74 before), the icon's hover lift 7px,
the hover tile 4px in from top and bottom, the page mark 7px under the icon. The page
sweep, the icons' hover and their names, and the sweeping mark stay. If a
dock over the page is ever wanted again, the two facts it cost: it must be a
native window to lie over a WebView2 page, and the rig can neither hover it
nor click it once it is.

## A page change overlaps its halves (10 December 2026)

His report: *"the moving between pages seems laggy make it smooth!"*. Measured
on a clock shared between the app (`page change:` log line, perf_counter
marks) and sampler.py (which now saves its own `t0`; QueryPerformanceCounter
is system-wide): covering took ~30ms and building ~35ms - not the lag. The
lag was **~240ms of bare ground between the old page's fade and the new
page's first frame** (the new page was hidden until the fade landed and then
needed ~200ms to present), plus a one-frame ground flash on the first change.

Now: PageFade is a **native window**, the new page is **shown under it** as
soon as it is built (built with `sweepready` in its URL - `tell` cannot
reach a document that has not loaded, measured False - so its draws are
held at the sweep's start), the fade **hands over at 85%** (HANDOVER_AT)
and `sweepnow` starts the slide at once (3-5ms). Frozen build after: dark
frames 1-2 (from a ~240ms run), new page rising from 381-405ms (from
620-635ms), no stall over 30ms on a second change.

**Making PageFade native makes the window's central widget native**,
WA_DontCreateNativeAncestors or not, and a web view placed before that sits
48px low for good (read off the window tree: Home's Edge window 144-1018
over the dock, presses landing on the page). So `main._warm_page_fade`
makes one before the first page is built. And never `winId()` an alien
widget to warm it - that creates every ancestor natively too.

**Both halves of a page change run on Chromium's compositor** (his next
report: "the animation is lagging not smoothly going"). Measured per frame
(scratchpad motion.py: each frame's x-offset against the first and last by
profile correlation): the incoming sweep stepped 12, 10, 9, 7, 7 ... at
8-10ms, but the Qt-painted PageFade picture stepped 5-18px with frames 8-25ms
apart - the next page loads on the same thread, and the fade got 21-24 frames
in its run (47-51 before the new page loaded under it). The vblank ticker did
not fix that. So between two web pages the old page **slides itself out**
(`sweep_out` -> app.js `sweepout`, 260ms ease-in, main.SWEEP_OUT_MS) above the
new one, which is built held (`sweepready`) and shown beneath, and the window
hides the old page when it has run. After, frozen build: out 0,1,1,3,3,4,6,7,
8,9,11,15...91 at ~8ms, one 17ms ground frame, in 101,83,72,63... at ~8ms.
PageFade (native, vblank-stepped) remains only for a page that is not a web
page. **Stacking traps, each measured**: a page's host and Edge window live
under the page's own native window, so stacking hosts changes nothing; and
Qt's `stackUnder` does not move native windows at all (its platform half
only repaints) - `raise_()` on the old page plus SetWindowPos of the new page
under it is what works.

## Saved, the right-click menu, History's remove, the letterbox (11 December 2026)

- **Saved is grouped by status** in `SAVED_STATUSES` order (Watching, Plan to
  Watch, On Hold, Dropped, Completed; Reading/Plan to Read on Read), a bold
  named `.sgroup` line per group, a drag kept inside its group.
  `tracker._WATCHING_STATUSES`/`_READING_STATUSES` are the same order and
  feed the right-click menu, whose last row is a red Remove (a
  `QWidgetAction` - a stylesheet cannot colour one QMenu item) with the
  details page's undo toast.
- **A save is Plan to Watch / Plan to Read** unless History says the title
  was started (then Watching / Reading) or finished (a film with
  `history.FILM_KEY` -> Completed at once; a show through
  `auto_complete.note_marks` behind the save). `auto_complete.note_started`
  moves a Plan to row on when the player or a reader opens it.
- **History's Remove sent the card's `id`**, which `_row` makes the saved
  entry's id - `history.forget` matched nothing for 22 of his 70 rows and they
  came back on the next visit. Rows carry `hkey` now; a miss logs and redraws.
- **The "cut" lower bar in full screen was the film's letterbox.** Whalefall
  is 1924x1040 (1.85:1): a 28px band under the picture on his 2560x1440 panel,
  under the bar's empty bottom margin. `player._fit_letterbox` sets mpv's
  `panscan` 1 when filling crops at most `LETTERBOX_FILL_MAX` (1.9% a side at
  1.85, 2.5% at 1.90) and 0 otherwise, written on every page's first check
  because the mpv process is reused. Measured: 22 black rows -> 0 on a
  1920x1080 window; frozen build, `filled, 1.9% off each side`.
- `widgets.take_live_undo` met a deleted toast on Ctrl+Z (his log); a
  `RuntimeError` there is "nothing to undo".

## A `hidden` row stays drawn under `display: flex` (12 December 2026)

His report: *"the filter in the saved page is not working at all!"*. Since
Saved became a numbered list (10 December) applyFilter set `hidden` on the
right rows and the count read "1 of 2", but `.cfilm` and `.sgroup` are flex
boxes, and an author `display` beats the browser's own `[hidden] { display:
none }` - every row stayed on screen. `.srow[hidden], .sgroup[hidden]` now
say `display: none`, and app.js `savedGroupMarks` marks each group's first
and last showing row (`.sfirst` / `.slast`) and the first showing line
(`.sgtop`), because a hidden neighbour no longer tells `:first-child`, `+`
and `:has(+ ...)` where a group's border, cover line and margin stop.
Photographed on the frozen build: Series › Completed, Collections › Plan to
Watch, Clear All Filters. **Any element given `display` and then hidden with
the `hidden` attribute needs its own `[hidden]` rule** - `.homepick[hidden]`
was already one; the filter's rows were the ones nobody had looked at.

## A camera move is drawn at the screen's rate (16 December 2026)

`helpers/motion` (read its docstring first): a GPU shader that makes the
pictures between two source frames, Settings > Watching > Smooth motion, On or
Off, On by default. His two scenes were even in the file and evenly held on
screen; 24 positions a second was the whole complaint. What the next person
needs:

- **The picture moves whole, as the camera moved, or not at all. Do not bring
  back anything that moves its parts.** "Full" did, for anime, and was removed at
  his word the same day: "it is ruining everything". Moving a person apart from
  what is behind them invents the strip between the two: a band, stairs along a
  hat, holes in it (1:45:18 of The Hobbit: The Battle of the Five Armies), then a
  sheet that could not tear but dragged the background beside every outline 1.1px
  the wrong way 24 times a second. One motion is fitted to the whole picture and
  used only where it accounts for it (FIT) and serves nobody worse than the film
  does (HURT).
- **The one exception: a single solid thing a fast camera follows** (22 December
  2026, the snowmobile in Family Guy S09E07 17:17). Carried with the snow it
  shook and tore; refusing the shot was "the whole scene is stuttering now". It
  gets a path of its own, under a camera moving FAST (13px a frame at 1080p) or
  more: below that it took a man by a car and a hand with a mug for the thing.
  Any change is run against those two (Silicon Valley S06E01 7:14, S05E06 7:18),
  which must stay pixel-identical with the layer off.
- **A still cannot acquit a moving picture.** One of his pictures was the film's
  own frame to 2.6 levels and he was told the film did it; with smoothing off it
  went away. Ask "does it go away with it off?" before calling it the film's.
- **Score it, do not watch it.** Hold back real frames, have the shader make them
  again and compare (ffmpeg's `libplacebo` filter runs the same file offline:
  `custom_shader_path=`). To ask whether it left a shot alone, compare each
  picture with the film's own frames.
- **"It looks 1.15x" was not the speed.** Picture 1.0000x and sound 1.0005x at
  240Hz over 22s: people who glide look hurried. Measure the clock first.
- **The compiled shader is filed per screen and per brightness range**, so a
  warm cache on one monitor is cold on the other. `motion.warm_main` covers
  every screen, in SDR and HDR.
- **A refusal is checked against the file before it is believed** (20 December
  2026). "It stutters on this scene" was a rigid 30px tilt the shader had found
  to 0.3px and then refused, because its vote over block vectors falls as the
  camera speeds up. Read its own decision off the picture (write `carry`, `fits`
  and the rest into a corner of the draw pass, run it through ffmpeg's
  libplacebo, read the corner back) before tuning anything. What decides now
  is also whether the motion reproduces the next frame (SHOWN, STILL_BETTER),
  and the answer is the larger of the two tests, so nothing the vote carried
  can be lost.
- **A still thing over a moving camera is left where the film has it** (21
  December 2026: titles and ED names over tilts in A-Rank Party flickered, and
  "the whole scene" stepped when they came in). Not the banned "moving its
  parts": nothing gets a motion of its own. A still layer (same pattern in both
  frames where it stands, and not along the camera's way) is mixed in place,
  and the camera is decided without it while it is under STILL_SHARE of the
  detail. A clip that reproduces it: a title over a pan, and an ED. The bench is
  `fps=240,hwupload,libplacebo=custom_shader_path=...` on an ffv1 cut, with
  `carry` written into an 8x8 corner; check text pixels against the film's own
  two frames, never against one still reference (titles fade).
- **A still thing that jumps is a person** (28 December 2026, Yozakura S01E16
  3:58: a man walking before a slow pan, his outline in dashes). Drawn on threes,
  he is still to the pixel for two frames, so half his face was held as a title is
  and his outline went with the forest. The count that tells them apart is still
  edges that move at once (motion.JUMP_SHARE): 0.30-0.57 for him, 0.05 at most for
  titles, fading or not. The shot then plays the film's own frames.
- **Or stands, is gone and stands again** (30 December 2026, Yozakura S02E08 20:13: a
  small dog on twos before a 28px pan, in chips). The pan was too fast to say where it
  jumped to, so the count of still edges is watched instead (12,950, 456, 12,897:
  motion.STOOD_MANY, GONE), only under a pan over THING_FAST. Loose limits stopped clean
  pans under credits, a tilt over a field and two men by a car: each was found by running
  old against new over whole minutes and looking at every run that changed. That shot
  now steps at 24. A smaller creature, or a slower pan, is not caught.
- **A blurred thing in front of a pan outruns it** (28 December 2026, Yozakura
  S01E16 22:19: an arm at 1.75x the sky, an eased pan of up to 33px a frame). Only
  soft places are looked for further along the camera's way (motion.NEAR), and an
  eased pan is trusted at once only on one line (PICKS_UP): on speed alone,
  hand-held shots were carried in bursts of 2-6 frames. Count short runs, not only
  carried frames, after any change here.
- **A thing the camera follows under a slower pan takes the shot to the film's own
  frames** (29 December 2026, Yozakura S01E21 17:56, a gun barrel in dashes:
  motion.SLOW_*). Cutting it out there left scraps, so that shot steps at 24.
  And a still edge must change along its own place's motion too (20:55, a door
  frame's uprights in steps), but only where that is within half the camera's:
  asked everywhere it damaged S01E08's printed building name.
- **A layer sliding across the camera's way is a pass of its own** (29 December
  2026, the same door: "the smoothing was not on in the whole scene"). A fireplace
  going down with the wall and 8-12px sideways read as 18% not reproduced, so the
  first 0.4s and last 1.4s of a 3.2s tilt played at 24 (motion.SLIDES_*). Counted
  inside "the camera", the same test took a right 50px pan away (Yozakura S01E14
  1:32); after it, it can only add. Twelve one-minute pieces: 0 frames lost, 3
  gained. D3D also refuses a `return` on a stored value before a `barrier()`.
- **White words are joined up anywhere on the picture** (30 December 2026, Yozakura
  S01E26 1:56, staff names over a zoom, 三 in three pieces: motion.WHITE_MOST). The ink
  test knew only the bottom band. The dots round the names were a filter reading every
  second pixel of a speckled mask. **A control the shader does not carry proves
  nothing**: five of ten here were at 24 before and after; print the carried share.
- **So are black words, by a stricter black** (the same day, Yozakura S02E03 11:05, "the
  next day" over a tilt with its brackets stepped: motion.BLACK). Printed black reads 0,
  dark things in a film 7-18 of 255; by INK_DARK a suitcase's handle was held as a letter.
  194 -> 2.8 damaged pixels a picture.
- **The bench takes his GPU.** Five unthrottled ffmpeg runs lost his player 122
  frames in a second and switched smoothing off while he watched ("on ep 22 7:07
  the smoothing did not work!"; the shader carried that shot). Give every run
  `-readrate`, few at once. The player now tries again after a minute, then
  doubling (motion.RETRY_S), where it had stayed off until Atomic was reopened.
- **Layers of one pan at different depths are carried whole.** A part off the
  camera by up to PARALLAX (a quarter) of its motion counts as reproduced; it
  glides and snaps by its difference once a frame (4-5px on A-Rank E01's
  harbour, against 18px steps). Block vectors cannot judge this: their share
  within a third of their own motion read 0.73-0.81 even on a clean pan, so the
  test is the picture's.
- **The bench must run the file the app writes.** `shader_file` writes a
  shader only when none of its name exists. On 21 December 2026 the harbour fix
  shipped in a build whose VERSION was unchanged, his app played the
  previous build's `motion-10-1920x1080.glsl`, and every bench number described
  code he never ran ("still very bad"). The name now carries a fingerprint of
  the text (`motion._digest`). After a build, run `app\Atomic.exe --motion-warm
  <scratch dir>` and check the file it writes, not only the source.
- **libplacebo in ffmpeg is Vulkan; the app's mpv is D3D11.** A shader the
  bench ran for a whole evening (a `break` out of a nested loop in "the still
  thing") is refused by D3DCompile ("cannot use casts on l-values"), and the
  warm run then records nothing, so the player says "not compiled yet" for
  good. `py -3.13 src/main.py --motion-warm <scratch dir>` compiles under D3D11:
  a motion.json with gpu_ms (and blur_gpu_ms) is the pass, exit 1 the failure.
- **A stroke along the camera's way is never found by its edges** (27 December
  2026, Yozakura S01E08 3:33: a printed building name broken over a tilt). It
  looks the same moving or still, so the shader follows the words' ink (black or
  white, learnt from the edges it did find) along each stroke: 71.5 -> 1.1
  damaged pixels a picture (motion.INK_*). To test a theory like it, hand the
  shader the right answer first: with every ink pixel given, the damage was 0.
  That number counted solid ink only and passed a build with white flecks along
  the frame's lines (his next picture): count what is brighter or darker than
  the film ever is there, edges included, and read the worst picture, not the mean.
  D3D also refuses a vector written to by a loop's index; use an array.
  Made-up test shots must move by whole pixels in gbrp: a yuv420 crop jerks 8/10.
  A gliding dark stripe is rightly darker than either frame, which is not damage.
- **Smooth motion is on by default, and its switch is in the player** (26
  December 2026: "make the smoothing in the app can be toggled on and off, from
  inside the player"): `player._open_motion_panel`, the button beside the speed,
  crossed out when off, kept for every title as `in_between_pictures`. His
  settings file still holds `motion_smoothing: false` from a feature removed long
  before, so a new setting's name is checked against his file first. There is no
  Settings row (his word of 21 December 2026).
- **Switched on while paused, the picture went black**: the shader shows the
  earlier of its two frames and had none. The first frame is kept as both now,
  and `am_run` (`motion.step_option(begins=)`) starts it afresh each time, since
  mpv keeps a shader's pictures between uses. Test a player switch paused too.
  The site he compared against (yummyani, Kodik) was measured through Edge's
  requestVideoFrameCallback: plain 23.974fps at 1280x720, every frame 41.7ms,
  nothing blended, only softer than his file (his frame blurred 1.4px matched
  it best). A Motion blur mode built on that (the film's frames smeared along
  the camera) was removed the same night, unused.
- **A dip in a steady pan is not a refusal.** Characters drawn on twos dip the
  shown share every other frame; HOLD frames in a row are carried through
  while the camera keeps its track.
- The shader's clock must run on through a frame that comes a refresh early or
  late; started again at each frame it hiccuped 34 times in 231.
- **A panel's round corners are windows of their own, placed in real pixels**
  (29 December 2026, lines at the Motion Smoothing panel's corners). At 125% the
  panel, its region and each corner were rounded separately: 21 of 64 panels had a
  one-pixel gap or overlap, 0 after (`player._native_box`). Invisible at 100%.
  **His 2K panel is drawn at 1.3333, not 125%** (screen_scale: 2560/1920), and that
  fix was tried at 1, 1.25 and 1.5 only: he saw the lines again the next day, 12 of
  48 panels at 1.3333. The hole is cut with SetWindowRgn now, from the same squares as
  the pieces (`_corner_boxes`), and a piece is shown before it is placed, because a
  show puts it back on Qt's rounding. 0 of 48 at 1, 1.25, 1.3333, 1.5 and 1.75. Try
  any player window at 1.3333 (`QT_SCREEN_SCALE_FACTORS`).
  **A hidden window can keep its old size in Windows until it is shown** (1 January
  2027, the episode list ending above its own corner after full screen), so the cut is
  made again on the shown window (`_SmoothCorners.refresh`): cut 40px of 901 at the
  first open before, whole after, at 1, 1.25 and 1.3333.
- **Look for his own run before a build**: he runs `app\Atomic.exe` himself, and
  build.py ends by deleting `app\`. On 29 December 2026 a build was stopped 30s
  into it while he was watching; it was built into another folder instead.
- mpv's `--geometry=-1920+0` is measured from the right-hand edge: a bench window
  meant for the second monitor covered part of his. Make the window yourself at
  the monitor's own rectangle and hand mpv its `wid`.

## The sheet stays one document when its title is (16 December 2026)

"when I go to schedule page and click on some watch and scroll down it does not
show the suggestion, the page gets stuck!!!!". A Schedule row has no id until
one is looked up, so the sheet's address changed under his scroll - but only
after the `#`, which is the same document, and it never says `loaded` twice.
The host waited 5s for that and then showed a page that had never been told to
come in (`picture in place after 5047ms` with no `sheet move` in his log).
`_MoreSheet.retarget` leaves `_doc_ok` alone and runs when the id lands;
`title_known` asks an empty sheet again once the genres are in. **A test title
must resolve its id a moment after the page opens**: one that never does, or
that had it already, passes on the broken build.

## The picture over the seek bar (19 December 2026)

His ask: *"shows a small images from the seeker hovered seconds, and make it
smooth as hell"*. `helpers/seek_preview` takes the pictures in a process of its
own (`--preview-host`, a second mpv with no window); `helpers/seek_preview_window`
draws them. It replaced the strip's tooltip. Their docstrings have the numbers;
what cost time, so it is not paid again:

- **PyQt takes any memory handed to QImage as read-only.** Painting a DIB's own
  bits goes to a private copy and the window stays blank with every call
  answering success. Paint a QImage and copy it across.
- **python-mpv copies a stream read into mpv a byte at a time in Python**, and an
  MP4 is asked for in reads of up to 16.8MB: 751-823ms a picture, 15-26ms with
  one memmove and a capped read (`seek_preview._register_stream`).
- **A vblank clock's first tick has no elapsed time.** "Nothing moved, so stop"
  must not be asked on it.
- **A torrent's pictures are fetched before they are pointed at.** The first build
  asked for a position when the pointer rested there, and his word was "super
  slow". His log: 22ms to take a picture, so the swarm was the wait. On his Black
  Clover S02E12 (0.5MB pieces, ~200 peers, 10MB/s): 1.5-2.0s each and none in the
  first 10s - every position paid the ~3s of requests the peers already held.
  `torrent_engine.storyboard` plans a spread over the film (coarse to fine, capped
  at STORY_SHARE of it) wanted from the first frame: 50 of 50 hovers had a picture
  at once after 12s of playing, 144 pictures in 30s, playback never late.
- **A Real-Debrid link closes the connection after every answer**: about 1s a
  read, so 1.4-2.6s a picture one after another ("really slow on the movie I
  played"). `seek_preview._LinkStream` reads the file's index from its head and
  tail in one round, from the moment the film is opened, then keyframes over ten
  connections. **The read ends when the keyframe is whole**; a guess from the
  film's rate was 4MB a picture on a 48GB remux and an 80GB 4K,
  where a keyframe is 218-486KB and 0.9-1.5MB. Opening 7.7s and 21s -> 2.8 and
  2.3s, 37 pictures -> 100 in 15s. **Few connections, not many**: after several
  hundred in about a minute every read stalled, so there is a ceiling a minute
  and a pause after failures. Never test that limit on his account. Several
  ranges in one request, and "the last N bytes", are both misread by the server.
- **Dolby Vision gave no picture at all**, silently: mpv reports the matrix as
  "dolbyvision" and zscale has "no path between colorspaces". The base layer's
  colours are stated in front of the filter (`_HDR`).
- **An MP4's reader remembers an end it has met**: 39 of 40 pictures of an MP4
  torrent were the film's last frame. So every MP4 picture goes by way of 0:00
  (10ms), and once more by way of a picture far off when it comes back astray.
  Blank bytes in place of an end were tried: the decoder dropped the good frame
  with the bad, 10 in 40 of a RARBG x265. An MP4's index has decoding times, up
  to 0.25s before the frame is shown, hence `_LinkIndex.aim`. Check any change
  here against the same pictures from the whole file: a wrong picture looks like
  a working one.
- **A stand-in from anywhere looks broken**: one picture had come, and The Holiday
  showed it at 0:13, 1:12 and 1:58. STAND_IN_SHARE of the film at most.
- **Test on films he has not watched, through the app's own choice of source.**
  Real-Debrid refuses many (451, and the same release differently minutes apart),
  so they come as whatever torrent or MP4 wins; five of them found four faults
  that the films in his History had not.
- **A pack's file does not begin where its pieces do**: a read aligned to 256KB
  can begin in a missing piece with the picture in the next one.
- A film played before has its pictures in `seek_previews/` (120MB at most).
- **They must not cost the playback anything.** Beside its urgent pieces on a
  swarm 3x the film's rate, instead of its window (with reserve in hand) on a
  slower one: one peer at 1.5MB/s never sent a piece wanted beside the window.
  One local seeder at 0.8 and 1.5MB/s, with and without pictures: 0.00s late.
- The bars' 150ms timer is 2-5ms a composition, a refresh of a 240Hz panel; it
  waits up to BAR_WAIT_S while the picture moves. Frames over a 6s sweep: 99th
  percentile 8.8ms -> 6.7ms, median 4.2ms.
- **The rig cannot hover** (a posted move is followed by a Leave: the real pointer
  is elsewhere), so the sweep was sent inside a source run and the screen sampled
  from outside.
- **A resumed torrent has no opening on disk**, only the header and the seat, so
  the pictures' mpv opens at the playhead; at 0:00 it answered "did not open" on
  the frozen build (Family Guy S09E05) where every local clip had worked.

## Windows frames a popup of its own accord (1 January 2027)

His picture: an alert with a rough edge. Windows 11 rounds, edges and shadows a popup itself,
over the corners Qt painted, and **an offscreen render does not show it**.
`theme.without_system_frame` turns it off; a translucent popup also needs
`FramelessWindowHint`, or its corners are black.

Every question that deletes, clears or removes passes `danger=True` to `widgets.confirm` and
gets the outlined red button (his "Match them all"). `_SmoothButton` snaps its outline inward:
to the nearest pixel, 24 of 96 positions at 125% lost a side; 0 of 96 now at 1 to 1.75.
