/* Atomic's Home and Discover.

   **The wheel is the browser's, untouched, and that is deliberate.**
   Chromium scrolls 120 CSS px per notch on Windows, and every Qt page in
   this app except Home does exactly the same - widgets._SmoothWheel's
   NOTCH_FLOOR_PX is 120 and only Home passes a notch_scale (0.7, because
   the owner asked for that page alone to be slower). So "the same
   sensitivity as Movies" is 120px a notch, which is what the browser
   already does. An earlier version multiplied it by 1.3 and had to take
   the wheel over to do it; that is what made these pages feel unlike the
   rest, and it is gone.

   Two things the browser does not do, and this file does:

     * the rows scroll sideways, and a browser gives a horizontal
       scroller no animation at all from a sideways gesture;
     * the scrollbar thumb, which a browser snaps to the pointer every
       frame - on a long page that is ten content pixels per pointer
       pixel, and it reads as stepping.
*/

const page = document.getElementById('page');
const rail = document.getElementById('rail');
const EMBED = location.search.indexOf('embed=1') >= 0;

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

/* ---- talking back to Qt -------------------------------------------
   Embedded, a click has to reach the app: opening a details page is
   Qt's job and always was. window.open would put an actual browser
   window on screen, which is never what was wanted. */
/* **The two side buttons, from the page.** main._MouseNavFilter is
   installed on the application and catches these everywhere else, but a
   native child window is given the click by Windows and Qt never sees
   it - the same reason windows/player polls them over the bare picture
   rather than binding them. Buttons 3 and 4 are Back and Forward.
   `auxclick` rather than `mouseup`, so the browser's own back gesture
   does not also fire. */
addEventListener('auxclick', function (e) {
  if (e.button !== 3 && e.button !== 4) return;
  // Back from a collection's page goes to where it was opened from,
  // inside this page, rather than to the page before Movies.
  if (e.button === 3 && currentRoute().indexOf('collection?') === 0) {
    e.preventDefault();
    collectionBack();
    return;
  }
  tellHost({ action: 'key', key: e.button === 3 ? 'Alt+Left' : 'Alt+Right' });
  e.preventDefault();
});
// Chromium navigates the *page* on these unless the default is stopped
// here too; there is nowhere to navigate to and it would strand the view
// on a blank document.
addEventListener('mouseup', function (e) {
  if (e.button === 3 || e.button === 4) e.preventDefault();
});

/* **A press on a page leaves the search box.** The owner, 4 September
   2026: "the global search box, when I click anywhere outside it make
   it leave the search box".

   Qt's own answer to this is the search field losing focus, and it
   cannot see this press: a page is a WebView2 native child and Windows
   gives it the click directly, so the field keeps focus and the
   suggestion panel keeps standing. Photographed that day - "solo" still
   in the box and the panel over a details page the click had just
   opened.

   Capture phase and left button only, so it lands before whatever the
   press is actually for; the host does nothing at all unless a panel is
   open (web_pages._leave_search). */
addEventListener('pointerdown', function (e) {
  if (e.button === 0) tellHost({ action: 'pagepress' });
}, true);

addEventListener('keydown', function (e) {
  // Belt to webview2_host._accelerator's braces: if the accelerator
  // hook is unavailable, the page still hands these to the app.
  if (e.key === 'Escape' && window._histMenu) {
    // The open menu is what Escape means while one is up - the app's own
    // Escape (leave the page) would otherwise fire underneath it.
    closeHistMenu();
    e.preventDefault();
    return;
  }
  if (e.key === 'F11' || e.key === 'Escape') {
    tellHost({ action: 'key', key: e.key });
    e.preventDefault();
    return;
  }
  /* **And the Ctrl keys the window owns.** The owner, 11 September
     2026: Ctrl+F drew Edge's find bar over his Home, and with the
     browser's accelerator keys turned off it then did nothing at all -
     the search field never took the keyboard either way. The page is
     the one place that always sees the key: webview2_host's
     AcceleratorKeyPressed hook is the intended route and did not
     deliver it on his machine, while this same listener has carried
     F11 and Escape for as long as it has existed. So the rest of the
     window's own block goes down the proven path.

     Inside a text field (the pages' own "Filter by name") only Ctrl+F
     is taken (Ctrl+1-9 is gone - removed at the owner's word, 19
     October 2026), so undo, redo and the editing keys
     stay with whatever he is typing in. */
  if (e.ctrlKey && !e.altKey && !e.metaKey) {
    const typed = String(e.key || '').toLowerCase();
    const node = e.target || {};
    const tag = String(node.tagName || '').toLowerCase();
    const editing = tag === 'input' || tag === 'textarea' || node.isContentEditable;
    let name = '';
    if (typed === 'f') name = 'Ctrl+F';
    else if (!editing && (typed === 'n' || typed === 'z' || typed === 'y'))
      name = 'Ctrl+' + typed.toUpperCase();
    else if (!editing && typed === ',') name = 'Ctrl+,';
    if (name) {
      tellHost({ action: 'key', key: name });
      e.preventDefault();
    }
  }
});

// **A picture that fails shows nothing at all** - the owner, 1 September
// 2026: "when an image do not load ... make it simply shows nothing at
// all, no frame no image icon". Chromium draws a broken-image glyph in a
// box the size of the element, and where that element has a border (the
// banner's cover has one) the result is an empty framed rectangle with a
// torn-page icon in the corner, which is his image 2.
//
// One listener in the capture phase, because `error` on an <img> does not
// bubble - so this catches every image on every page, including ones
// added after it was installed, without a handler at each call site.
addEventListener('error', function (e) {
  const node = e.target;
  if (node && node.tagName === 'IMG') {
    if (node.closest(COVER_MARKED)) {
      // A transparent pixel, not a missing source: with the source only
      // stripped, Chromium kept drawing its broken-image glyph in the
      // corner of every marked card (photographed on a "kingdom hearts"
      // search, 9 December 2026). The pixel is a picture of nothing, so the
      // card's own ground - the mark - is what shows.
      if (node.src !== BLANK_PIXEL) node.src = BLANK_PIXEL;
      return;
    }
    node.removeAttribute('src');
    /* **A card's picture stays, as the app's mark.** The owner, 9 December
       2026, with a picture of a blank "Kingdom Hearts · 3asq" tile:
       "anything that has no image cover, give them a general image like
       something have the app icon". A card picture with no source shows
       its own ground, which carries the mark (app.css COVER_MARK), so a
       failed one keeps its box rather than vanishing; anything else -
       a reader page, a logo - is still taken out of the way. */
    node.style.display = 'none';
  }
}, true);
const COVER_MARKED = '.card .art, .gc, .cstack, .cfilm, .cinfo';
const BLANK_PIXEL = 'data:image/gif;base64,R0lGODlhAQABAAAAACH5BAEKAAEALAAAAAABAAEAAAICTAEAOw==';

function tellHost(message) {
  try {
    if (window.chrome && window.chrome.webview) {
      window.chrome.webview.postMessage(JSON.stringify(message));
    }
  } catch (err) { /* standalone, no host - ignore */ }
}

/* ---- the sidebar fold, carried by the page ------------------------
   The owner, 2 September 2026: "the cards transition on the fold/unfold
   the sidebar in the watch/read pages is not smooth at all!!!"

   What the window can do for a native view during its 180ms fold is
   move it (main._toggle_sidebar); what it must not do is resize it per
   step, because every resize is a full re-layout of this document
   (measured 11 per fold, and "they move in clear steps"). So the window
   sends the width the page will finish at, and the page does the rest
   here: lay the grid out at that width ONCE, then slide every visible
   card from where it was to where it now is on the compositor - one
   transform animation per card, no layout per frame - on the same
   curve for the same time as the rail, so a card's place on the glass
   (window position + place in the page, both eased alike) is one
   eased line from old to new.

   Only #page's own width is stepped, so the scrollbar rides the visible
   edge rather than sitting off screen or in the middle; the grid is
   given its final width outright so that stepping lays out one block,
   not two hundred cards. Measured 3 September 2026 in this document,
   60 cards: one forced layout after a #page width change costs 0.02ms
   with the grid's width pinned, 0.34ms when the grid re-flows with it;
   preparing a fold (rects, layout, 45 animations) costs 1.1-1.5ms; and
   the main thread does under 2.4ms of work in any frame of the fold. */
const FOLD_CURVE = 'cubic-bezier(0.215, 0.61, 0.355, 1)'; // ease-out cubic
let foldState = null;

/* The fold's own frames, once per fold. Reported from endFold as well
   as from the last step, because the window's `fold.done` usually
   arrives on the same tick the animation finishes and cancels the
   rAF - so the version that only reported from `step` reported one
   fold in thirty. `said` makes it once either way. */
function sayFold(st) {
  if (!st || st.said || !(st.frames || []).length) return;
  st.said = true;
  const f = st.frames.slice().sort(function (a, b) { return a - b; });
  tellHost({ action: 'diag', what: 'fold ran', route: currentRoute(),
             cards: st.cards, frames: f.length, median: f[f.length >> 1],
             worst: f[f.length - 1],
             over: f.filter(function (x) { return x > 20; }).length });
}

/* #page at `width`, its right edge on the view's: the left edge is where
   the rail's is (the view starts at the folded rail's edge - app.css
   --qtrail). Width and left together, one layout of one box. */
function foldEdge(width) {
  const w = Math.round(width);
  page.style.width = w + 'px';
  page.style.left = Math.max(0, innerWidth - w) + 'px';
}

/* Where the window says the rail's edge is, while no fold runs
   (web_pages._tell_rail), in the window's pixels beside its view's
   width - its pixel is not this page's (hostFold's `scale`). */
let railSaid = null;
function setRail(r) {
  if (!r || !r.view) return;
  railSaid = r;
  applyRail();
}
// Again on every resize: a page built hidden behind the cross-fade can be
// told before its viewport has its real width, and the scale is only
// right against the width it keeps.
function applyRail() {
  const r = railSaid;
  if (!r || !innerWidth) return;
  const px = (r.px || 0) * (innerWidth / r.view);
  document.documentElement.style.setProperty('--qtrail', px.toFixed(2) + 'px');
}
addEventListener('resize', applyRail);

function endFold() {
  const st = foldState;
  foldState = null;
  if (!st) return;
  sayFold(st);
  if (st.raf) cancelAnimationFrame(st.raf);
  if (st.timer) clearTimeout(st.timer);
  // A running slide is left to finish - a fold cut short re-aims the
  // cards from where they look to be (hostFold's `before`). A slide
  // that never started, though - fold.done arrived before fold.go, a
  // second click or a page change inside the ack window - would hold
  // its first keyframe's transform for ever (review, 3 September
  // 2026), so those are cancelled.
  if (!st.going) (st.anims || []).forEach(function (a) { try { a.cancel(); } catch (e) {} });
  // Back to app.css's `--qtrail`, which the window set to where the rail
  // stopped just before saying the fold was done (main._settle_fold).
  page.style.width = '';
  page.style.left = '';
  if (st.grid && st.grid.isConnected) st.grid.style.width = '';
  // Pictures for the cards the fold brought near the viewport - the
  // lazy sweep listens for resize, and an unfold never resizes the
  // viewport. After the slide, not during it: fired at the start, the
  // fetches and decodes it set off held the unfold at 16.7ms frames
  // for 13 of its 43 (measured 3 September 2026); the fold, whose new
  // layout is shorter and already loaded, ran clean at 4.2ms.
  dispatchEvent(new Event('resize'));
}

/* Two messages from the window per fold, and two answers. `fold` (to,
   view, ms, curve): lay out at the final width, make every card's
   slide, hold it at its first frame, answer `ok`. The window then sizes
   the view to that width and waits for `sized` - sent once a frame at
   the new size has been drawn, because Edge shows its old frame in the
   new box for ~16ms after a resize and a rail that left at once had the
   cards frozen for its first four frames. `fold.go` (at): the rail has
   started, at that wall-clock instant - Date.now() reads the same clock
   as the window's time.time() - so the slides are set to the time
   already gone and run in step with the rail however long the answers
   took. `fold.done`: drop the widths. */
function hostFold(f) {
  if (!f) return;
  if (f.done) { endFold(); return; }
  if (f.go) { goFold(f); return; }
  const t0 = performance.now();
  /* **The shelves fold the same way the catalogues do.** The owner, 4
     September 2026: "in the apps and games and websites pages make the
     page and the cards transition while sidebar folding/unfolding same
     as movies page exactly!"

     This looked for `.grid` and `.gc` and nothing else, and a shelf
     draws `.shelfgrid` and `.sc` - so Games, Apps and Websites fell
     straight through the guard below, answered the window nothing, and
     were left to the plain per-frame resize this whole mechanism exists
     to replace (see the note at the top of the file: eleven layouts per
     fold, "they move in clear steps"). One selector pair short.

     Everything after this is shape-agnostic already: it reads
     rectangles, sets the grid's width once, and animates the difference
     on the compositor. */
  const grid = page.querySelector('.grid') || page.querySelector('.shelfgrid');
  const all = grid ? Array.prototype.slice.call(
    grid.querySelectorAll('.gc, .sc')) : [];
  /* **A banner re-lays out with the page, every frame.** The owner, 29
     October 2026: "the banners images goes in clear un-smooth steps when
     folding and unfolding". Home and Discover had no grid, so they never
     answered and the window resized their native view on every step of
     the rail - and Edge shows its last frame at the window's *new* place
     for a frame before the new layout lands. Each step was therefore two
     pictures: the old layout moved by the step d, then the new one, and
     the banner's centre went -d, +d/2, -d, +d/2 ... Measured on the
     frozen build (screen band across the picture, every distinct frame):
     -44, +26, -42, +22 on a fold, the same on 3.12 - it was never new.

     **Every page takes the fold now, grid or not.** The view no longer
     moves or resizes for one (web_pages._fill, app.css --qtrail): this
     page's left edge is the only thing that follows the rail, so a page
     that did not answer would sit still while the rail covered or bared
     its first column, and jump when the fold landed. */
  /* **Only the cards that can be seen, found without looking at the
     rest.** The owner, 3 September 2026: "the cards transition while
     fold/unfold the sidebar on Manhwa and Movies still not the same as
     series and anime".

     His own log said why, once the fold started reporting itself:

       fold series:  cards=31   moved=31  prep=0.8-1.1ms
       fold manga:   cards=91   moved=45  prep=1.1-1.7ms
       fold manhua:  cards=218  moved=45  prep=1.5-1.8ms
       fold manhwa:  cards=725  moved=45  prep=2.6-3.4ms
       fold movies:  cards=917  moved=45  prep=3.0-3.6ms

     The same 45 cards move on every one of them; what grows is the
     preparation, because this read a rectangle for **every** card in
     the grid, twice, and a `.gc` is `content-visibility: auto` so each
     read forces the layout of a subtree the browser had skipped. And
     the preparation is not free time: the window waits for this ack
     before it starts the rail (web_pages.offer_fold), so a deep page
     began its whole fold later than a shallow one. The frames
     themselves were never the problem - measured the same day, 179
     cards, 43 frames, median 4.2ms, none over budget.

     A grid is row-major and uniform, so `top` never decreases along the
     list: the first and last card of the visible band can be found by
     bisection. Ten rect reads for 917 cards instead of 917, and the
     count no longer appears in the cost at all. */
  const seenTop = -320;
  const seenBottom = innerHeight + 320;
  const topOf = function (i) { return all[i].getBoundingClientRect().top; };
  const firstFrom = function (limit) {
    // lowest index whose bottom is past `seenTop`
    let lo = 0, hi = all.length - 1, best = all.length;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      const box = all[mid].getBoundingClientRect();
      if (box.bottom >= limit) { best = mid; hi = mid - 1; } else { lo = mid + 1; }
    }
    return best;
  };
  const lastTo = function (limit) {
    // highest index whose top is before `limit`
    let lo = 0, hi = all.length - 1, best = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (topOf(mid) <= limit) { best = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    return best;
  };
  // A row is one card tall, so widen by a row each way rather than
  // trusting the bisection's exact boundary on a partially-realised
  // grid: cheap insurance, and it is still O(log n).
  const columns = 12;
  let cards = [];
  if (all.length) {
    const from0 = Math.max(0, firstFrom(seenTop) - columns);
    const to0 = Math.min(all.length - 1, lastTo(seenBottom) + columns);
    cards = to0 >= from0 ? all.slice(from0, to0 + 1) : all.slice(0, 1);
  }
  // The window's pixel is not this page's (Qt 1.3333 against Chromium
  // 1.25 on the owner's panel, measured 3 September 2026): the width it
  // names is scaled by what its own view measures here.
  const scale = f.view ? innerWidth / f.view : 1;
  const to = Math.max(1, Math.round((f.to || 0) * scale));
  const ms = Math.max(1, f.ms || 180);
  const curve = f.curve || FOLD_CURVE;
  // Where every card *looks* to be right now - a card mid-slide from a
  // fold that was just cut short answers with its transformed box, so
  // a second click re-aims from there instead of jumping.
  const before = cards.map(function (c) { return c.getBoundingClientRect(); });
  const from = foldState ? foldState.width : page.getBoundingClientRect().width;
  endFold();
  const bar = page.offsetWidth - page.clientWidth;      // the scrollbar
  const top = page.scrollTop;
  foldEdge(from);
  if (grid) grid.style.width = Math.max(1, to - bar) + 'px';
  page.scrollTop = top;
  const after = cards.map(function (c) { return c.getBoundingClientRect(); });
  const seen = innerHeight + 320;
  const anims = [];
  cards.forEach(function (c, i) {
    const a = before[i], b = after[i];
    if ((a.bottom < -320 || a.top > seen) && (b.bottom < -320 || b.top > seen)) return;
    // Centres, not left edges: the card's box is as wide as its column
    // and the column changes, while the poster inside stays centred.
    const dx = (a.left + a.width / 2) - (b.left + b.width / 2);
    const dy = a.top - b.top;
    if (Math.abs(dx) < 0.5 && Math.abs(dy) < 0.5) return;
    const anim = c.animate([{ transform: 'translate(' + dx + 'px,' + dy + 'px)' },
                            { transform: 'none' }], { duration: ms, easing: curve });
    anim.pause();
    anims.push(anim);
  });
  const st = { seq: f.seq, grid: grid, from: from, to: to, ms: ms,
               width: from, anims: anims, raf: 0, timer: 0,
               going: false, sized: false, cards: all.length, frames: [] };
  foldState = st;
  // The window says when it has landed (fold.done); if it never does -
  // the page was rebuilt underneath, say - the widths are dropped anyway.
  st.timer = setTimeout(function () { if (foldState === st) endFold(); }, ms + 600);
  tellHost({ action: 'fold', seq: f.seq, ok: 1, from: from, to: to,
             w: innerWidth, n: all.length, near: cards.length,
             moved: anims.length,
             cost: +(performance.now() - t0).toFixed(2), now: Date.now() });
}

function goFold(f) {
  const st = foldState;
  if (!st || st.seq !== f.seq || st.going) return;
  st.going = true;
  const gone = Math.max(0, Math.min(st.ms, Date.now() - (f.at || Date.now())));
  st.anims.forEach(function (a) { a.currentTime = gone; a.play(); });
  const t0 = performance.now() - gone;
  // **How the fold actually ran, not how long preparing it took.** The
  // owner, 3 September 2026: "the cards transition while fold/unfold
  // the sidebar on Manhwa and Movies still not the same as series and
  // anime". His own log already showed why prep cannot answer that -
  // series 1.0ms at 31 cards against movies 3.4ms at 917, a difference
  // nobody can see - so the frames themselves are timed here and
  // reported with the card count beside them.
  st.frames = [];
  // #page's left edge follows the rail's, and its right edge stays on
  // the window's (foldEdge) - the view itself never moves.
  let last = 0;
  function step(now) {
    if (foldState !== st) return;
    if (last) st.frames.push(+(now - last).toFixed(1));
    last = now;
    const p = Math.min(1, (now - t0) / st.ms);
    const e = 1 - Math.pow(1 - p, 3);
    st.width = Math.min(innerWidth, st.from + (st.to - st.from) * e);
    foldEdge(st.width);
    if (p < 1) { st.raf = requestAnimationFrame(step); return; }
    sayFold(st);
  }
  st.raf = requestAnimationFrame(step);
  tellHost({ action: 'fold', seq: f.seq, went: 1, gone: gone });
}

/* The owner's globe (helpers/drawn_icons GLOBE_PNG_B64, the same bytes)
   for the reader's site button: a CSS mask of its alpha, filled with
   the text colour. His ask of 7 September 2026, the one picture for
   every globe in the app. */
const GLOBE_MASK = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACMAAAAjCAYAAAAe2bNZAAADpUlEQVR42u2Yz29VRRTHP6/6N7iTR2l04caIRqVCCD8M6EqFaNRgJJq4IIEQ0VSBlgQi1QUmRhcmNKgloWiMe7VNqUVMSFwaQ19pS/0r2vf6dfO9cDKde99t7YKFk5y8mTlnZr73nDPnnHkNSdwvrYf7qD24jjVPAA8DzwLPuV+0eWABmAamgJk17SypLj0paVhSJ1C7C92WtK/uGY2aPvMpcCKZWwBGAQFN4BBwzf3Niexl4DPgr/+imackTQdNzEk6m8jssRYueTwoqSVpKKOld6vO62aWaJKzGZkCyFCY6zUYJG1JQN2WdGY9YOYDkP0Z/m4fsDvD+1XSzjB+RNKs5VsJryuYqQDkhRKZtk2S4w1KOpXMbQkaaknaXAfMsQBktOSwXySNV2h1Vwn/7QDoYh0w85JW/Jvy9vqr25KaFWD6gt+kdDFoZ1cVmOO61w4kvGshtox3AXLJctFZmwFIO7dPutF1A7mSzB9NblbH17QvA2YiObAlacT90/aVwcBbBaYpaVPQylWPC/4Vz6+UROCWr22rJBJPJMAfDbw9xXxPiKavhlh4E2g499zw7x3PAVwHHgAeNx0BhoHFsEcj0CIwG3i3gN/M25GLwNFfkHTB/RtW7QmPX67wl9GMOTv2tzLZb1PNADwErDjjTgMHgPeBbc7GHWAM+Kkiu3zuXJXSJmAOOO+sf1cXzmWr6pllM7f54CZwIfCfrpFQm1b9mMdjXnfQQLf7Y7YmZlxlpsPBqcpMcL7CRAet9iMedyRtzcgNO4YVUf5yzkyzNtNKiRbmrLVcewW4ChwHvrJDA/yZkf0R+MeXgqiZnqRKK9r2zCazNl/aPgF+AI4BX3iuH/i+BPhN4GgY/5EDcweYdP/5zCYdl5gjQB+wD2gDrwMvAV8G2X5f/7LWH/pTZcXVgKQlSX9nbL1kisHsXEVGf6zCv4rU8l23RLkU6Jakn01pVN1fkbHbFUBeDPHnvcjLPVVGQv8bq3ExI7dQYoI3vK6sfeAQMgV8XacGLjQzE+beCUlwouLLZyS9WcKLSXRv3UrvGYNZdiGVq1VOZ9a95TW5PUcCkKG11sADFWXiTs8fylSAH2X2Gi+rYeqCwRtHQKdChXfSDj7gcb+1GdefTJx+ZCMecTN+mDUciSf9YNsBHAYmQiSdBHo9H8uJM8C5jXrefpiJNctJKCj8LNLHdc9YC5iCXnPciQemYKL52Oi3Nl1Ce6/NB/D7ejdq/P9nUUn7F/xue1Le9VOcAAAAAElFTkSuQmCC';
const ZOOM_STEP = 0.1;
let readerWheel = null;

function hostMessage(ev) {
  let m = ev.data;
  if (typeof m === 'string') {
    try { m = JSON.parse(m); } catch (err) { return; }
  }
  if (!m) return;
  if (m.fold) hostFold(m.fold);
  if (m.ground || m.sheet) sheetSay(m);
  /* A wheel the host received while this sheet was up (details._MoreSheet.
     forward_wheel): dispatched here as the page's own, so the glide and the
     sheet's way back answer it exactly as a notch the view took itself. */
  if (m.wheel) {
    forwardedWheel = true;
    try {
      page.dispatchEvent(new WheelEvent('wheel', { deltaY: m.wheel, deltaMode: 0,
                                                   bubbles: true, cancelable: true }));
    } finally { forwardedWheel = false; }
  }
  if (m.rail) setRail(m.rail);
  /* The outgoing half, in this document: the host shows the next page
     underneath and lets this one go once SWEEP_OUT_MS has passed
     (main._show_page). On the compositor, so the Qt thread loading the
     next page cannot make it stutter - measured, the Qt-painted picture
     it replaces got 21-24 frames in its run while the next page loaded,
     with 5-18px steps. */
  if (m.sweepout) {
    if (!REDUCED_MOTION) {
      page.style.setProperty('--sweepout', (m.sweepout > 0 ? -1 : 1) *
                             Math.round(Math.min(innerWidth * 0.06, 140)) + 'px');
      page.classList.remove('pagein', 'sweepin', 'sweeppre');
      void page.offsetWidth;
      page.classList.add('sweepout');
    }
  }
  if (m.sweepnow) {
    if (drawnRoute !== null) sweepWhenSeen(m.sweepnow);
    else sweepHint = { dir: m.sweepnow > 0 ? 1 : -1, at: performance.now() };
  }
  if (m.sweep) {
    // Landed after the draw it was meant for: sweep that draw now.
    if (lastArriveAt && performance.now() - lastArriveAt < 250) {
      lastArriveAt = 0;
      sweepNow(m.sweep);
    } else {
      sweepHint = { dir: m.sweep > 0 ? 1 : -1, at: performance.now() };
    }
  }
  // Escape, while the reader's Apps & Websites menu is down
  // (web_reader._escape_pressed).
  if (m.launcher === 'close' && launcherClose) launcherClose();
  // A key the host wants the page to act on as if pressed - the reader's
  // ArrowRight for mouse button 5 (web_reader.go_forward).
  if (m.key) {
    // A synthetic keydown reaches the handlers but scrolls nothing, so
    // the scrolling keys the Qt side forwards (web_reader.keyPressEvent)
    // are scrolled here by hand, a screen or a page at a time.
    const scroller = document.scrollingElement || document.documentElement;
    const screen = innerHeight;
    const scrolls = { PageDown: screen * 0.9, ' ': screen * 0.9, PageUp: -screen * 0.9 };
    if (m.key in scrolls) scroller.scrollBy({ top: scrolls[m.key], behavior: 'smooth' });
    else if (m.key === 'Home') scroller.scrollTo({ top: 0, behavior: 'smooth' });
    else if (m.key === 'End') scroller.scrollTo({ top: scroller.scrollHeight, behavior: 'smooth' });
    else {
      try { dispatchEvent(new KeyboardEvent('keydown', { key: String(m.key) })); }
      catch (err) { /* an old engine without the constructor: nothing to do */ }
    }
  }
  /* **Draw this route again, now.** The owner, 3 September 2026: "in
     the history make it when I clear the history it immediately clears
     not when I change pages or tabs then come back!"

     _WebPage.reload used to be `show_url(<the same url>)`, and a URL
     that differs in nothing - fragment included - is a *same-document*
     navigation: Chromium fires no hashchange, the router never runs,
     and the document keeps whatever it already drew. So Clear History
     emptied the file and the page went on showing the list until
     something changed the hash. Nothing about the clear was slow; the
     redraw was never asked for. */
  /* **A redraw keeps the place he was reading.** The owner, 4
     September 2026: "when I open an app or a website in the main page
     do not make it takes me up when its reload!". Opening one stamps
     `last_used` so Home can put it first (link_grid._stamp_used), the
     window notices the file move within 150ms and asks for this - and
     the page was drawn again from the top, which on Home means the row
     he had just scrolled down to jumps away under his hand.

     The scroll is this element's own, not the document's (html/body are
     `overflow: hidden` here - see the sweepLazy note), so it is read and
     put back around the render. Restored after a frame, because the new
     content has to be laid out before an offset into it means
     anything. */
  if (m.redraw) {
    const at = page.scrollTop;
    // go() now swaps the content in one synchronous task after its fetch
    // (no empty frame - see the note there), and its promise resolves
    // right after that render for a list route. Restoring the scroll in
    // this resolve microtask - not a frame later - puts it back before
    // the browser paints, so the redraw neither flashes nor bounces to
    // the top for a frame. (The old rAF restore was a visible one-frame
    // jump on Home when a launch stamped last_used.)
    go(currentRoute(), { quiet: true }).then(function () {
      page.scrollTop = at;
      requestAnimationFrame(function () { page.scrollTop = at; });
    }, function () { /* the route failed; nothing to restore into */ });
    return;
  }
  /* The marks under the file changed - patch the numbers where they
     are rather than redrawing (progressInto). */
  /* A collection's numbers are not a card's: its list and its grid are
     drawn again, in place, when a film is ticked anywhere (the player at
     the watched threshold, the details page, this page's own tick). */
  if (m.marks && currentRoute().indexOf('collection') === 0) {
    const at = page.scrollTop;
    go(currentRoute(), { quiet: true }).then(function () { page.scrollTop = at; },
                                             function () {});
    return;
  }
  /* A list was just made on the Custom tab: the redraw its write causes
     opens on it (web_pages._custom_list_action). */
  if (m.savedsub) { sideTab = 'custom'; savedSub.custom = m.savedsub; }
  if (m.marks) { progressInto(); refreshListButtons(); }
}
try {
  if (window.chrome && window.chrome.webview) {
    window.chrome.webview.addEventListener('message', hostMessage);
  }
} catch (err) { /* standalone */ }
// A fresh document does not know where the rail's edge is: ask
// (web_pages._from_page, `rail`), and setRail draws it.
tellHost({ action: 'rail' });
// The view being sized for a fold: once a frame at the new size has
// gone out (the rAF after the resize is that frame; the timeout runs
// after it is committed), the window may start the rail.
addEventListener('resize', function () {
  const st = foldState;
  if (!st || st.going || st.sized) return;
  st.sized = true;
  requestAnimationFrame(function () {
    setTimeout(function () {
      if (foldState === st) tellHost({ action: 'fold', seq: st.seq, sized: 1 });
    }, 0);
  });
});

/* ---- rendering ---------------------------------------------------- */

/* **Ask for the art at the size it will be drawn.** A cover is 844x1200
   and a card draws it 160 CSS wide - 200 device pixels at DPR 1.25 - so
   the browser was downscaling by four on every paint, which is what the
   owner sees as blurry. windows/games.py never does that: Qt decodes at
   the target size. The server scales and caches when asked (`?w=`). */
function artURL(src, cssWidth) {
  if (!src || src.indexOf('?') >= 0) return src;
  const want = Math.round(cssWidth * (window.devicePixelRatio || 1));
  return src + '?w=' + want;
}

/* **An app or website icon stays sharp when hovered** - the owner, 1
   December 2026: "why does the apps and sites images blur while
   hovering?? in main page, video player and reader!", and the same day
   "someday I will use the 2K or the 4K so always make a general fixes".

   Two causes, each measured alone in headless Edge (Chromium, as WebView2
   is) at forced device ratios - gradient energy of the drawn icon against
   one LANCZOS resample to its drawn size, 1.00 being as sharp as it can
   be (scratch h_webblur.py):

     * the icon grew by `scale(1.1)` from a picture cut for 28px: 35
       device pixels stretched to 38.5 at 125%. Hovered 0.74 / 0.62 /
       0.51 at 100 / 125 / 150%;
     * the row slid `translateX(6px)` - 7.5 device pixels at 125% and
       10.5 at 175%, so Chromium resampled the whole row at a half-pixel
       offset. A correctly sized icon under it: 0.64 at 125%, 0.48 at
       175%; 1.00 at 100% and 150%, where 6px happens to be whole.

   So the hover has a picture of its own, cut by the server at a whole
   number of device pixels grown by the same number each side (tileFor,
   `exact=1`), crossfaded in over the rest one and drawn 1:1 when it
   settles, and the slide is the nearest whole number of device pixels to
   6px. Serving the bigger picture at rest too was measured and refused:
   rest fell to 0.86 at 125%. After: 1.00 hovered at every ratio tried.
   The numbers are derived from devicePixelRatio, never a panel's. */
function tileIconPx() {
  const dpr = window.devicePixelRatio || 1;
  const rest = Math.max(1, Math.round(28 * dpr));      // home.ROW_ICON_SIZE
  return { dpr: dpr, rest: rest, grown: rest + 2 * Math.round(rest * 0.05) };
}
/* **The motion between rest and hovered lands on whole device pixels
   too** - the owner, the same day: "there is still blur when the hover
   finishes!". Recorded frame by frame (scratch h_frames.py: the real CSS
   in headless Edge at 125%, transitions slowed 20x): the icon had its
   hovered size inside 0.1s, but --ease-out's long tail then crept the
   slide from 41.0 to 42.0 device px - and the grow through scales like
   0.998 - for another 0.2s, every frame of it resampled. Sharpness
   0.45-0.5 for the first 0.14s and back to 1.00 only at 0.30s: a soft
   icon that sharpens as it stops. So both motions run on a staircase of
   the same curve (`linear()` with a jump wherever --ease-out crosses the
   middle of a device pixel): the same feel, every frame on the grid. */
function tileEase(steps) {
  if (steps < 1) return 'linear';
  // cubic-bezier(0.16, 1, 0.3, 1), app.css --ease-out: the time at
  // which it reaches `y`, by bisection on the curve's parameter.
  const at = function (y) {
    const b = function (s, p1, p2) {
      return 3 * (1 - s) * (1 - s) * s * p1 + 3 * (1 - s) * s * s * p2 + s * s * s;
    };
    let lo = 0, hi = 1;
    for (let i = 0; i < 40; i++) {
      const mid = (lo + hi) / 2;
      if (b(mid, 1, 1) < y) lo = mid; else hi = mid;
    }
    return b((lo + hi) / 2, 0.16, 0.3) * 100;
  };
  const stops = ['0'];
  for (let i = 1; i <= steps; i++) {
    const x = at((i - 0.5) / steps).toFixed(3);
    stops.push(((i - 1) / steps) + ' ' + x + '%', (i / steps) + ' ' + x + '%');
  }
  stops.push('1');
  return 'linear(' + stops.join(', ') + ')';
}
function tileGrid() {
  const px = tileIconPx();
  const root = document.documentElement.style;
  const shift = Math.round(6 * px.dpr);
  root.setProperty('--tile-k', String(px.grown / px.rest));
  root.setProperty('--tile-shift', (shift / px.dpr) + 'px');
  root.setProperty('--tile-slide-ease', tileEase(shift));
  // One step per device pixel each side: the icon grows about its centre.
  root.setProperty('--tile-grow-ease', tileEase((px.grown - px.rest) / 2));
}
tileGrid();
// A window carried to a monitor at another scale changes the ratio: the
// viewport's CSS size changes with it, so a resize is where it is seen.
addEventListener('resize', tileGrid);

/* The cards' zoom (app.css `--card-k`): the screen's width in CSS px over
   CARD_SCREEN_REF_PX, his 27" at 100% where the cards are the size he
   called perfect. A 1080p laptop at 125% is 1536 wide (0.8), at 150% 1280
   (0.667); 4K at 200% is 1920 and stays at 1. The screen, not the
   window: an unmaximised window keeps its cards' size and fits fewer of
   them, as on the 27".

   **Both ways, not only down** - the owner, 5 December 2026, from a
   friend's 2K monitor: "the cards cover images sizes in the 2K monitor
   are too small ... make the size like the 1080P monitor, do the correct
   100% scale!". The first version capped k at 1, so a screen wider than
   1920 CSS px kept the 27"'s pixel sizes: 2K at 100% (2560 wide) drew a
   poster at 160 of 2560 device px, 6.25% of the screen against 8.3% on
   1080p. Now 2K at 100% is 1.333, 4K at 100% 2.0 and 4K at 150% 1.333 -
   each 8.3% - and 2K at 125% (2048) is 1.067, 6.7% bigger than before.
   CARD_K_MAX only stops a wall of monitors reported as one screen. */
const CARD_SCREEN_REF_PX = 1920;
const CARD_K_MIN = 0.5;
const CARD_K_MAX = 2.5;
let cardK = 0;
function cardScale() {
  const w = (window.screen && screen.width) || CARD_SCREEN_REF_PX;
  const k = Math.max(CARD_K_MIN, Math.min(CARD_K_MAX, w / CARD_SCREEN_REF_PX));
  if (Math.abs(k - cardK) < 0.001) return;
  cardK = k;
  document.documentElement.style.setProperty('--card-k', k.toFixed(4));
  tellHost({ action: 'diag', what: 'card scale', k: +k.toFixed(3),
             screen: w, dpr: window.devicePixelRatio || 1 });
}
cardScale();
addEventListener('resize', cardScale);
/* The CSS width to ask a card's cover for (artURL multiplies by the
   device ratio). A card is drawn 160 CSS px wide and then zoomed by
   --card-k, so at k above 1 the cover must be asked for bigger too, or a
   2K screen at 100% upscales a 160px picture to 213 - the blur the
   2 September note on artURL was written against. Below 1 it stays 160,
   as it always was there: a slightly larger picture than drawn. */
const CARD_ART_CSS = 160;
function cardArtCss() {
  return Math.round(CARD_ART_CSS * Math.max(1, cardK || 1));
}

/* **`loading="lazy"` does not work on this page, and it fails silently
   into blank cards.** The owner: "fix the games and apps images."

   Measured 2 September 2026, in the page, against the real data. Open
   Games from another route and ten seconds later all ten covers are
   still `complete === false`, `naturalWidth === 0`, with **no network
   request ever issued** (performance.getEntriesByType('resource') has
   no entry for them). Controls, run in the same document:

     * the identical image with `loading = 'eager'` completes in <400ms;
     * scrolling the scroller and firing a resize kick nothing loose;
     * `content-visibility: visible` on the card changes nothing, so the
       card's containment is not the cause;
     * a bare lazy <img> appended straight to <body> at a fixed position
       inside the viewport never loads either - so it is not the grid,
       the card, or the order src is set in.

   The likeliest mechanism - not itself measured, so read it as the
   theory the controls left standing - is the page's own shape: `html`
   and `body` are `overflow: hidden` and the scrolling happens inside
   `<main>`, so the document has nothing to scroll and Chromium's
   deferred-image pass, which is driven off the document viewport, runs
   at first load and not again. What *is* measured either way is that
   every route reached by clicking in the app is a hash render on that
   same document, and that those renders load nothing: Games and Apps
   are never the first page opened, which is why they were the two he
   named, and Home on a cold load was fine.

   So the page does its own deferring, against the element that actually
   scrolls. Same benefit - nothing off screen is fetched - and it cannot
   be quietly skipped, because it is this file that decides.

   **By rectangle, not by IntersectionObserver**, which was tried first
   and measured failing the same way for a different reason: an observer
   delivers its entries inside the rendering lifecycle, so a view that
   is not producing frames never gets a callback - and this app suspends
   the view whenever an overlay covers it (windows/web_pages._check_covered).
   Reading a rectangle needs layout, which happens either way.

   After: Games' ten covers all decoded 21ms after the route changed,
   and History and Schedule load the rows on screen and hold the rest,
   which is what the deferring is for. */
/* How far outside the scroller a picture is fetched. Generous on
   purpose: it is the difference between a card arriving before it is
   looked at and arriving after. */
const LAZY_MARGIN_PX = 800;
/* **A chapter's pages are asked for four screens ahead.** The owner, 6
   September 2026: "while I am scrolling in the 3asq readings there is a
   black stutter". Sampled at the screen's rate on Kingdom (WAN) 886
   entered a second time and wheeled at 25 notches a second: page-sized
   frames of the reader's ground mid-scroll, at 1.9s, 3.1s and 5.5-6.8s
   after entry - the wheel reaching pages whose picture the 800px
   look-ahead above (less than one screen here) had not asked for yet,
   drawn as their ground box until the picture decoded. A grid holds
   hundreds of covers and needs that budget; a chapter is twenty pages
   the reader exists to show, so a page is fetched well before the
   wheel can reach it. */
const LAZY_MARGIN_READER_PX = 4500;
function lazyMargin() {
  return readerState.id ? LAZY_MARGIN_READER_PX : LAZY_MARGIN_PX;
}

const lazyPending = new Set();
let lazySweepQueued = false;

/* Everything the last render was waiting on died with it. */
function resetLazy() { lazyPending.clear(); lazySince = 0; lazyTold = false; }

/* Give `img` its picture when it comes near the scroller. A width of 0
   means the URL is already final - the reader's pages come through the
   app's own proxy and must not be scaled to a card. */
// When the first picture of a render was queued, so a render that never
// gets its pictures can say so instead of being reported as blank.
let lazySince = 0;
let lazyTold = false;

/* **A redraw keeps the pictures it already had.** The owner, 8 October
   2026: "why when I open a game, website or app in the main page the
   page cards and banner flickers !!!!". A launch stamps the entry, Home
   redraws (rule 13) - and the redraw emptied the page and built every
   card again with an <img> that only gets its address on the next
   lazy sweep. Sampled at the panel's rate on 3.5, clicking a game on
   Home: **one whole frame with every cover of Watching, Reading and
   Games empty** (64-73 levels off the settled picture), and the banner
   back on "01 / 06" with no art. So before a quiet redraw empties the
   page, every decoded picture is kept by the address it was asked for
   (keepArt), and the rebuilt card asking for the same address gets it
   at once, decoded synchronously from the memory cache it is already
   in. A first arrival is untouched - it has nothing to hand over. */
let keptArt = null;

function keepArt() {
  keptArt = new Map();
  page.querySelectorAll('img').forEach(function (im) {
    if (!im.complete || !im.naturalWidth) return;
    // The element itself, not its address: holding it keeps its decoded
    // picture alive until the rebuilt card has taken it.
    if (im._want) keptArt.set(im._want, im);
    if (im._coverKey) keptArt.set(im._coverKey, im);
  });
  // Only the render that follows may use it.
  Promise.resolve().then(function () { keptArt = null; });
}

function takeKept(img, key) {
  const had = keptArt && key ? keptArt.get(key) : null;
  if (!had) return false;
  lazyPending.delete(img);
  img.removeAttribute('data-src');
  img.classList.remove('blank');
  img._askCover = null;           // already the final picture
  img.decoding = 'sync';
  img.src = had.currentSrc || had.src;
  return true;
}

function lazyArt(img, src, cssWidth) {
  img.decoding = 'async';
  if (!lazySince) { lazySince = Date.now(); lazyTold = false; }
  if (src) img._want = cssWidth ? artURL(src, cssWidth) : src;
  if (src && drawQuiet && takeKept(img, img._want)) return img;
  if (!src) {
    // **A flat slab, not an empty outline.** images.blank_tile is what
    // Qt draws with nothing to show, at the owner's own instruction -
    // "completely empty until the image loads, whole app" - and a
    // src-less <img> is a hole with a placeholder border in it instead.
    // Apps had one (Stremio), Websites two.
    img.classList.add('blank');
    // **And a picture of nothing, not no picture.** A src-less <img> keeps
    // Chromium's placeholder frame whatever the CSS border says - the thin
    // white outline round the mark in the owner's picture of 9 December
    // 2026 ("remove the borders"). The transparent pixel draws nothing, so
    // the slab and its mark are what show; askForCover replaces it when it
    // finds a cover.
    img.src = BLANK_PIXEL;
    return img;
  }
  img.setAttribute('data-src', cssWidth ? artURL(src, cssWidth) : src);
  lazyPending.add(img);
  queueLazySweep();
  return img;
}

function queueLazySweep() {
  if (lazySweepQueued) return;
  lazySweepQueued = true;
  setTimeout(sweepLazy, 0);
}

function take(img) {
  lazyPending.delete(img);
  const want = img.getAttribute('data-src');
  if (want) { img.removeAttribute('data-src'); img.src = want; }
  // A card with nothing to draw asks for something, now that it has
  // been reached - see askForCover for why this waits until here.
  const ask = img._askCover;
  if (ask) { img._askCover = null; ask(); }
}

let sweepTold = 0;
function sweepLazy() {
  lazySweepQueued = false;
  if (!lazyPending.size) return;
  const sweepAt = performance.now();
  const pendingAt = lazyPending.size;
  try { sweepLazyInner(); } finally {
    // **A sweep that costs a frame says so.** It runs on every scroll
    // event, and on a laptop mid-flick with pictures decoding it is the
    // one piece of this file's work on the scroll path; a line here is
    // how his machine reports what this one cannot reproduce.
    const took = performance.now() - sweepAt;
    if (took > 8 && sweepAt - sweepTold > 5000) {
      sweepTold = sweepAt;
      tellHost({ action: 'diag', what: 'lazy sweep slow', ms: Math.round(took),
                 pending: pendingAt, route: location.hash });
    }
  }
}

function sweepLazyInner() {
  const box = page.getBoundingClientRect();
  // **A render that still has no pictures after four seconds says so.**
  // Blank cards have been reported three times and reproduced none of
  // them here (games and apps both render in the frozen app, measured),
  // so the page reports its own state into atomic.log rather than
  // leaving the next report to be another guess.
  if (!lazyTold && lazySince && Date.now() - lazySince > 4000) {
    lazyTold = true;
    tellHost({ action: 'diag', what: 'pictures still waiting',
               pending: lazyPending.size, images: document.images.length,
               box: Math.round(box.width) + 'x' + Math.round(box.height),
               view: innerWidth + 'x' + innerHeight,
               dpr: window.devicePixelRatio || 1,
               route: location.hash });
  }
  if (!box.height) {
    /* **No viewport to measure against - so fetch a screenful anyway.**
       A WebView2 that has not been sized yet lays every box out at zero
       height, so "is this near the viewport" has no answer and the
       first version of this waited, retrying, until one arrived.
       Measured against the frozen build, 2 September 2026: the ten
       Games covers were requested **8,092ms** after the page rendered,
       and every one of them landed 31ms later - the pictures were never
       slow, they were never asked for. That is the owner's "apps and
       games has no images still".

       A shelf is 5-50 cards and a grid's first screenful is about two
       dozen, so this budget covers a shelf completely and the top of a
       grid. The rest keep their place in the queue and are picked up by
       the retry once there is a viewport to measure. */
    let budget = 24;
    lazyPending.forEach(function (img) {
      if (budget-- > 0) take(img);
    });
    setTimeout(queueLazySweep, 60);
    return;
  }
  const margin = lazyMargin();
  const top = box.top - margin;
  const bottom = box.bottom + margin;
  lazyPending.forEach(function (img) {
    if (!img.isConnected) { lazyPending.delete(img); return; }
    /* **The card's rectangle, not the picture's.** A `.gc` carries
       `content-visibility: auto`, so asking for a rect *inside* one
       forces the browser to lay out a subtree it had deliberately
       skipped - and this runs over every pending picture, which on a
       scrolled Movies page is nine hundred of them. The card itself is
       the contained element, so its own rect is free; the picture is
       centred in it and a row tall, which is all this test needs. */
    if (img._box === undefined) img._box = img.closest('.gc');
    const at = (img._box || img).getBoundingClientRect();
    if (at.bottom < top || at.top > bottom) return;
    // Sideways too: a strip is a scroller of its own, and a card three
    // arrows along should not be fetched until it is scrolled to.
    if (at.right < box.left - LAZY_MARGIN_PX
        || at.left > box.right + LAZY_MARGIN_PX) return;
    take(img);
  });
}

// Capture, so the sideways rows' own scrolling arrives here too - a
// scroll event does not bubble, but it does propagate downwards.
addEventListener('scroll', queueLazySweep, true);
addEventListener('resize', queueLazySweep);

/* **Every card that shows a number says which title's number it is.**
   The owner, 3 September 2026: "make the ep and season / ch numbers
   change immediately when marked as watched/unwatched in home page, and
   saved and all pages that shows progress".

   A web page is a document: it is fetched once and then it is what it
   is, and the marks are written by the reader, the player and the
   details page - three surfaces over this one with no way to reach into
   it. Redrawing the page was the mechanism for Home alone
   (web_pages._WATCH_DATA_ROUTES) and cannot be the mechanism for the
   rest: a catalogue page holds hundreds of rows scrolled in a batch at
   a time and a shelf holds a sort and a selection, all of which a
   redraw throws away.

   So the card carries the two keys /api/progress is indexed by - the
   entry id and the lowercased title, exactly what server._marked_progress
   looks a mark up under - and the parts of the meta line either side of
   the number. progressInto() then rewrites the number where it stands.
   Nothing else on the page moves. */
function markProgress(card, row) {
  card.dataset.pid = row.id || '';
  card.dataset.ptitle = (row.title || '').trim().toLowerCase();
  card.dataset.ptype = row.type || '';
  if (row.status) card.dataset.pstatus = row.status;
  // A unit separator, so a genre containing a comma or a space cannot
  // be split in half by the filter's own delimiter.
  if ((row.genres || []).length) {
    card.dataset.pgenres = row.genres.join('');
  }
  card.dataset.pbase = row.metabase || '';
  card.dataset.psep = row.sep || '  ';
  // A Discover or search reading card names its site, and a mark never
  // replaces it (server._site_card, the owner's ask of 6 November 2026).
  if (row.site) card.dataset.psite = '1';
  return card;
}

/* **A reading card with no art asks for its own.** The owner, 3
   September 2026: "in the searching page the readings images are not
   loading". Madara's search endpoint - which is what 3asq answers with -
   returns titles and URLs and no picture at all, so those rows arrive
   coverless; /api/cover walks the same chain the Qt tracker walked for
   a saved entry (the site's own card, then MangaDex, then AniList).

   Asked here rather than inside the search, and that was measured: the
   chain is site round trips, and waiting for it took a 1.33s search to
   a 2.23-3.34s median with a 5.62s worst case (server._card_cover
   carries the numbers). This way the row is on screen at once with the
   blank slab lazyArt already draws, and the picture arrives behind it -
   rule 7's "show what there is". The server caches per (title, url), so
   a card re-drawn on the next visit costs one local request.

   The same route answers the other half of that report - "the reading
   cover images from the 3asq site are not clear at all". `row.thin` is
   the server saying this row's cover is a file the site *named* small
   (`cover_250x350.jpg`, 250px against a card that draws 201 device
   pixels - server._thin_cover has the measurement): the small picture
   is drawn at once and quietly replaced when the better one lands, so
   nothing is ever blank waiting for it.

   Only a reading row, and only one with a page to ask about: a video
   row with no poster has nothing this route could look up. */
const READING_KINDS = ['manga', 'manhwa', 'manhua', 'other', 'comic'];

/* `width` is what the picture is drawn at, so the replacement is asked
   for at the size it will occupy rather than at a card's 160. */
function askForCover(img, row, width) {
  /* **Every kind, not only reading.** The owner, 4 September 2026:
     "in the schedule page some of the cover images do not load" and
     "the history still does not load images". A video row was refused
     here on its `type` and had nothing else to fall back to, so one
     `image fetch failed for images.metahub.space: HTTPError` in his log
     is a row that stays blank for good - the window's own error handler
     hides the <img> and strips its src (top of this file). The server
     answers a watched title through cover_fetch now, so the gate is
     gone; what is still true is that a row with neither a title nor a
     url has nothing to ask about. */
  if (!row.url && !row.title) return;
  const drawn = width || cardArtCss();
  // Keyed so a quiet redraw can hand this card the cover it ended with
  // (keepArt) - the card's own address may be empty or a thin file.
  img._coverKey = 'cover:' + (row.title || '') + '|' + (row.url || '');
  if (drawQuiet && keptArt) {
    const had = keptArt.get(img._coverKey);
    if (had && (had.currentSrc || had.src) !== img.getAttribute('src')
        && takeKept(img, img._coverKey)) return;
  }
  function ask() {
    fetch('/api/cover?title=' + encodeURIComponent(row.title || '') +
          '&url=' + encodeURIComponent(row.url || '') +
          '&type=' + encodeURIComponent(row.type || '') +
          '&imdb=' + encodeURIComponent(row.imdb || '') +
          (row.thin ? '&thin=1' : ''))
      .then(function (r) { return r.json(); })
      .then(function (found) {
        if (!found.cover || !img.isConnected) return;
        /* **Decoded before it is shown, so a replacement can never be
           worse than what it replaces.** Measured 3 September 2026: the
           first version assigned the new URL straight onto the card,
           and Hunter X Hunter's replacement 404d - so a small but
           perfectly visible 250x350 cover became a blank tile. The
           server proves its candidates now (server._card_cover) and
           this proves it again on the way in, because the two failures
           are different: the server asks the host, this asks the
           browser's own cache and decoder. */
        const probe = new Image();
        probe.onload = function () {
          if (!img.isConnected) return;
          img.classList.remove('blank');
          img.style.display = '';
          img.removeAttribute('data-src');
          img.src = probe.src;
        };
        probe.src = artURL(found.cover, drawn);
      })
      .catch(function () { /* whatever is on the card stays */ });
  }
  /* **A cover that fails is the same as a cover that was never
     there.** Measured 3 September 2026 on his Manhwa page, cold: two of
     the twenty-four cards on the first screenful ended with no `src` at
     all, `complete === true` and `naturalWidth === 0` - the window's own
     error handler had hidden them and stripped the URL, which is what
     it is for. They are the blank tiles in the middle of an otherwise
     full page, and nothing was asking for anything better because the
     row *had* a cover; it just did not work.

     Once only, and the `error` listener removes itself first, so a
     replacement that also fails is final rather than a loop. */
  if (row.cover && !row.thin) {
    img.addEventListener('error', function failed() {
      img.removeEventListener('error', failed);
      ask();
    });
    return;
  }
  /* **Asked when the card is reached, not when it is built.** A
     catalogue page scrolled deep holds hundreds of rows, and firing
     this per row at build time would put a site round trip in flight
     for every coverless card on the page at once - the server is
     threaded, so that is dozens of threads doing dozens of scrapes for
     cards nobody has looked at. The lazy sweep already decides which
     pictures are near the viewport (sweepLazy); this rides on the same
     decision, so the number in flight is bounded by what is on screen.
     A card with a picture is unaffected: its `error` listener above is
     free until it fires. */
  img._askCover = ask;
  if (!row.cover) {
    // A card with no picture at all is not in the sweep's queue -
    // lazyArt draws the blank slab and returns without registering it -
    // so it is put there now, with nothing to fetch. take() then finds
    // no data-src, does nothing to the image, and fires the ask. That
    // keeps one rule for "which cards have been reached" rather than a
    // second rectangle test here.
    lazyPending.add(img);
    queueLazySweep();
  }
}

function cardFor(row) {
  const card = el('div', 'card' + (row.kind === 'person' ? ' person' : ''));
  // Keyed like a grid card (gridCard), so a section arriving late can
  // find a title already drawn elsewhere - mergeSections takes an anime
  // out of Series by these. Measured on the frozen build, 7 September
  // 2026: with no key on a strip card the removal found nothing and
  // Attack on Titan stayed under Series beside its Anime card.
  card.dataset.pid = row.id || '';
  card.dataset.ptitle = (row.title || '').trim().toLowerCase();
  // The frost is part of the ring, so a card without one is a plain
  // cover - a Discover result has nothing to resume.
  const art = el('div', row.resume ? 'art' : 'art plain');
  const img = el('img');
  img.width = 160; img.height = 216;
  img.alt = '';
  lazyArt(img, row.cover, cardArtCss());
  askForCover(img, row);
  art.appendChild(img);
  if (row.resume) {
    // tracker.ContinueCover: the ring resumes, the rest of the card
    // opens the list. Two targets on one card, as Home always had.
    const ring = el('div', 'ring');
    ring.title = 'Continue';
    ring.addEventListener('click', function (e) {
      e.stopPropagation();          // the body must not also fire
      tellHost({ action: 'open', mode: 'continue', kind: row.kind || 'title',
                 id: row.id || '', title: row.title || '',
                 type: row.type || '', url: row.url || '' });
    });
    art.appendChild(ring);
  }
  card.appendChild(art);
  card.appendChild(el('div', 't', row.title || ''));
  card.appendChild(el('div', 'm', row.meta || ''));
  card.addEventListener('click', function () {
    /* **The picture and the IMDb id go with it.** The owner, 4
       September 2026: "when I search and hit Enter then go to some
       watch/read it does not load the bg image and the logo in the
       ch/ep list page!", with a screenshot of a details page whose
       episode list read "This entry has no matched title".

       A row here is not in the library, so the app builds a transient
       entry from exactly what this message carries
       (web_pages._transient) - and this one carried neither. Without
       `poster` the details page's ground is a blur of nothing
       (details._seed_backdrop_from_cover walks cover_path then
       cover_url) and there is no logo to fetch; without `imdb` there is
       no id to match an episode list against, which is the sentence in
       his picture.

       gridCard has sent both since 3 September and this did not, so the
       same title opened correctly from a catalogue page and blank from
       a search, from Home, or from any Discover row - every surface
       drawn as a strip rather than a grid. `art` is the picture's real
       address rather than this server's own token, which is what
       helpers/images is keyed by (web/server._row). */
    tellHost({ action: 'open', kind: row.kind || 'title',
               id: row.id || '', title: row.title || '',
               type: row.type || '', url: row.url || '',
               poster: row.art || row.cover || '', imdb: row.imdb || '' });
  });
  return markProgress(card, row);
}

/* **A countdown that keeps counting.** The owner, 7 September 2026, with
   a banner reading "Countdown: any moment now" long after the hour: the
   text was written once per draw from the stored time. The banner's
   schedule line and every schedule row now carry the time itself, and
   this rewrites them every COUNTDOWN_TICK_MS from the clock - the same
   words the server uses (release_schedule.format_countdown and
   server._when_words). A time that has passed reads "any moment now"
   until the server's own refresh (server._refresh_stale_schedules)
   brings the next one and the page redraws. */
const COUNTDOWN_TICK_MS = 30000;
function formatCountdown(at, style) {
  const when = Date.parse(at);
  if (isNaN(when)) return '';
  let seconds = Math.floor((when - Date.now()) / 1000);
  if (seconds <= 0) return style === 'short' ? 'now' : 'any moment now';
  if (style === 'short') {
    if (seconds < 3600) return Math.floor(seconds / 60) + 'm';
    if (seconds < 86400) return Math.floor(seconds / 3600) + 'h ' + Math.floor((seconds % 3600) / 60) + 'm';
    return Math.floor(seconds / 86400) + 'd ' + Math.floor((seconds % 86400) / 3600) + 'h';
  }
  seconds += 30;
  const days = Math.floor(seconds / 86400); seconds -= days * 86400;
  const hours = Math.floor(seconds / 3600); seconds -= hours * 3600;
  const minutes = Math.floor(seconds / 60);
  if (days) return days + 'd ' + hours + 'h ' + minutes + 'm';
  if (hours) return hours + 'h ' + minutes + 'm';
  return minutes + 'm';
}
function markCountdown(box, at) {
  if (!at) return;
  box.querySelectorAll('p').forEach(function (p) {
    const text = p.textContent || '';
    const idx = text.indexOf('Countdown:');
    if (idx < 0) return;
    p.dataset.countdownAt = at;
    p.dataset.countdownPrefix = text.slice(0, idx);
    p.dataset.countdownStyle = 'long';
  });
}
function tickCountdowns() {
  document.querySelectorAll('[data-countdown-at]').forEach(function (node) {
    const words = formatCountdown(node.dataset.countdownAt, node.dataset.countdownStyle || 'long');
    if (!words) return;
    const text = (node.dataset.countdownPrefix || '')
                 + (node.dataset.countdownStyle === 'short' ? '' : 'Countdown: ') + words;
    if (node.textContent !== text) node.textContent = text;
  });
}
setInterval(tickCountdowns, COUNTDOWN_TICK_MS);

/* The banner cover's ask, in CSS px: the box is 168x226 (app.css,
   `.hero .herocover`) and object-fit: cover fills it by width for any
   cover narrower than 168:226. 196 leaves room for one up to 196:226
   before the browser would have to enlarge it, and the browser's own
   share of the shrink stays under 1.2x. */
const HERO_COVER_ASK = 196;

function heroFor(hero) {
  const box = el('div', 'hero' + (hero.poster ? ' poster' : ''));
  // A real <img>, not a CSS background. The banner is an element on the
  // page with the page's own ground around it - the same shape
  // widgets.HeroBanner has (300px tall, 28px corners, inset) - rather
  // than an image behind everything.
  const art_el = el('img', 'hart');
  if (hero.backdrop) art_el.src = hero.backdrop;
  art_el.alt = ''; art_el.decoding = 'async';
  box.appendChild(art_el);
  const inner = el('div', 'inner');
  if (hero.cover || (hero.poster && hero.title)) {
    const art = el('img', 'herocover');
    /* **Asked at the size it is drawn, never as the file.** The owner,
       29 November 2026, on his laptop: the 3asq covers on the banners
       are low resolution. Kingdom (WAN)'s is a 1440x2048 upload drawn
       in a 168x226 box - 210 device pixels at his 1.25 - and handed
       over whole, the browser shrank it 6.9x in one step: photographed
       on the frozen build, the cover was a field of sparkling single
       pixels, the line art broken up. Every grid card has asked the
       server for its own size since 2 September (artURL); the banner
       never did. The server's resample of the same file (Qt, smooth,
       once, cached) is clean. HERO_COVER_ASK is wider than the box so
       a cover a little squarer than it is still never enlarged. */
    if (hero.cover) art.src = artURL(hero.cover, HERO_COVER_ASK);
    art.alt = ''; art.decoding = 'async';
    /* **A banner with no cover at all asks for one, as a card does.**
       The owner, 6 September 2026, from the other device: no banner,
       twice. That library's entries carry no picture the server can
       hand over (cover paths into another machine's cache), and the
       banner was dropped for it while every card drew - a card asks
       /api/cover for its picture. So the cover is asked for the same
       way, kept hidden until it has decoded, and the blurred ground
       takes it too until TMDB's wide art arrives. */
    if (!hero.cover) {
      art.hidden = true;
      art.addEventListener('load', function () {
        art.hidden = false;
        if (!art_el.getAttribute('src')) art_el.src = art.src;
      });
    }
    /* **And ask for a better one, as a card does.** The owner, 4
       September 2026: "the 3asq readings cover image in the banners home
       and discover pages are not clear (blurry)". A grid card has asked
       /api/cover for a bigger picture since 3 September, which is why
       the same 3asq entry is sharp on Manga and soft here - the banner
       draws it at 196x264 CSS, three times a card's area, off the same
       `cover_250x350.jpg`. `askForCover` is that ask; it replaces the
       picture only when it has fetched something better (see the probe
       inside it), so a banner never blinks to a broken image. */
    askForCover(art, hero, HERO_COVER_ASK);
    inner.appendChild(art);
  }
  const text = el('div', 'col');
  /* The name's place, taken by a logo that arrives later. It replaces one
     already there: Home's answer can carry the logo off disk and
     /api/featured then names it again, which would draw two. */
  function wearLogo(url) {
    const first = text.firstChild;
    if (first && first.tagName === 'IMG' && first.getAttribute('src') === url) return;
    const logo = el('img', 'logo');
    logo.src = url; logo.alt = hero.title || '';
    if (first && (first.tagName === 'H1' || first.tagName === 'IMG')) text.removeChild(first);
    text.insertBefore(logo, text.firstChild);
  }
  if (hero.logo) {
    const logo = el('img', 'logo');
    logo.src = hero.logo; logo.alt = hero.title || '';
    text.appendChild(logo);
  } else {
    text.appendChild(el('h1', null, hero.title || ''));
  }
  // Joined with a middle dot, the way the details page writes its own
  // fact line. Drawn from what the entry knows, then replaced by
  // Cinemeta's runtime/years/rating when that arrives - the banner is
  // never left waiting on a network call.
  // **Four lines, not one run** - the owner's format, 1 September 2026:
  // the runtime, then the rating and the year, then the genres, then the
  // schedule. Held in a box so the live answer from /api/hero can
  // replace all of them at once; an empty line is skipped rather than
  // drawn, which is the rule the bullet run followed before it.
  const bullets = el('div', 'bullets');
  function writeLines(lines) {
    bullets.innerHTML = '';
    (lines || []).forEach(function (line) {
      if (line) bullets.appendChild(el('p', null, line));
    });
  }
  // `meta` is a list of lines (backend.schedule_lines). A plain string
  // is still honoured, which is what the Discover banner and any older
  // answer send.
  const metaLines = Array.isArray(hero.meta) ? hero.meta
                    : (hero.meta ? [hero.meta] : []);
  writeLines((hero.bullets || []).concat(metaLines));
  markCountdown(bullets, hero.next_at);
  text.appendChild(bullets);
  if (hero.poster && hero.title) {
    // Standing in with the cover, so the wide still and the title
    // treatment come from TMDB by name - the same two calls
    // tracker._featured_backdrop_worker makes. Two banners land here: a
    // discover title, which has no saved entry at all, and a library
    // entry helpers/hero_art has not yet given hero_backdrop to.
    fetch('/api/featured?title=' + encodeURIComponent(hero.title) +
          '&imdb=' + encodeURIComponent(hero.imdb || '') +
          '&type=' + encodeURIComponent(hero.type || ''))
      .then(function (r) { return r.json(); })
      .then(function (art) {
        if (art.backdrop) {
          box.classList.remove('poster');
          art_el.src = art.backdrop;
        }
        if (art.logo) wearLogo(art.logo);
      })
      .catch(function () { /* the poster stays */ });
  } else if (hero.id && !hero.logo) {
    // Has its ground, so /api/featured is not asked - and that was the
    // only ask for a logo. See backend.hero_for.
    fetch('/api/herologo?id=' + encodeURIComponent(hero.id))
      .then(function (r) { return r.json(); })
      .then(function (art) { if (art.logo) wearLogo(art.logo); })
      .catch(function () { /* the typed name stays */ });
  }
  if (hero.id) {
    fetch('/api/hero?id=' + encodeURIComponent(hero.id))
      .then(function (r) { return r.json(); })
      .then(function (live) {
        if ((live.bullets || []).some(function (b) { return b; })) {
          writeLines(live.bullets.concat(metaLines));
        }
      })
      .catch(function () { /* keep what the entry already told us */ });
  }
  inner.appendChild(text);
  // **The billboard itself opens nothing** - the owner, 1 October 2026:
  // "make the banner images in the home and discover pages not
  // clickable". Its two buttons are the way in; a press anywhere else on
  // the picture used to open the list, which is what the second button
  // already does.

  // Home's two hero actions: Continue resumes where the entry stopped,
  // the outlined one opens the episode or chapter list. Same pair the Qt
  // banner carries, and the same wording it uses. Discover's banner gets
  // them too - its title is not in the library, so both open the list.
  if (hero.id || hero.title) {
    const acts = el('div', 'acts');
    /* **Discover's banner saves; Home's resumes.** The owner, 3
       September 2026: "in the discovery page, instead of the continue
       btn in the banner make it 'Save to My List' or 'Remove from My
       List'".

       Continue was never right here and could not be: a Discover title
       is not in the library, so `hero.id` is empty, so the message went
       out with `mode: ''` and opened the details page - the identical
       thing the button beside it does. Two buttons for one action, and
       the one thing the banner could usefully offer (put this in the
       library) had no control at all.

       `hero.list` is the boolean the server reads back out of
       series.json/tracker.json on every build (server._discover), so
       the word is right whichever way the title was saved or dropped.
       The button re-labels itself the moment the app answers rather
       than waiting for the page to be rebuilt, because the banner
       rotates every six seconds and a stale word here is worse than a
       slow one. */
    let go;
    if (typeof hero.list === 'boolean') {
      const saved = hero.list;
      go = el('button', 'act go', '');
      saveButtonFace(go, saved, {
        title: hero.title || '', type: hero.type || '', url: hero.url || '',
        poster: hero.art || '', imdb: hero.imdb || '' });
    } else {
      go = el('button', 'act go', '\u25B6  Continue');
      go.addEventListener('click', function (e) {
        e.stopPropagation();
        tellHost({ action: 'open', mode: (hero.id || hero.film) ? 'continue' : '',
                   kind: 'title', id: hero.id || '',
                   title: hero.title || '', type: hero.type || '',
                   url: hero.url || '', poster: hero.cover || '',
                   imdb: hero.imdb || '' });
      });
    }
    acts.appendChild(go);

    const reading = ['manga', 'manhwa', 'manhua', 'comic'];
    const kind = (hero.type || '').toLowerCase();
    const label = reading.indexOf(kind) >= 0 ? 'View Chapters'
      : (kind.indexOf('movie') === 0 ? 'View Details' : 'View Episodes');
    const view = el('button', 'act quiet', label);
    view.addEventListener('click', function (e) {
      e.stopPropagation();
      tellHost({ action: 'open', kind: 'title', id: hero.id || '',
                 title: hero.title || '', type: hero.type || '',
                 url: hero.url || '', poster: hero.cover || '',
                 imdb: hero.imdb || '' });
    });
    acts.appendChild(view);
    text.appendChild(acts);
  }
  box.appendChild(inner);
  return box;
}

function tileFor(row) {
  // Apps and Websites: the icon, the name, and what it opens - the
  // shape they had in the Qt Home. A website has no poster, and a
  // poster-shaped card for one is mostly empty space.
  const item = el('div', 'tile');
  const art = el('div', 'tart');
  if (row.cover) {
    const img = el('img');
    img.src = artURL(row.cover, 28); img.alt = ''; img.decoding = 'async';
    art.appendChild(img);
    // The hovered picture, cut at its own size - see tileGrid. Only once
    // it has decoded does .grown let the hover hand over to it, so a
    // failed one (the error handler hides it) leaves the rest picture
    // growing as before rather than fading to nothing.
    const px = tileIconPx();
    if (row.cover.indexOf('?') < 0 && px.grown > px.rest) {
      const big = el('img', 'big');
      big.alt = '';
      // .grown only once the picture is decoded, so the hover never
      // swaps to a picture that cannot be drawn yet.
      big.addEventListener('load', function () {
        const ready = big.decode ? big.decode() : Promise.resolve();
        ready.then(function () { art.classList.add('grown'); }, function () {});
      });
      big.src = row.cover + '?w=' + px.grown + '&exact=1';
      art.appendChild(big);
    }
  } else {
    art.appendChild(el('span', null, (row.title || '?').slice(0, 1).toUpperCase()));
  }
  const body = el('div', 'tbody');
  body.appendChild(el('div', 'tname', row.title || ''));
  item.appendChild(art);
  item.appendChild(body);
  // The one thing the Qt row says besides the name: that it cannot
  // launch any more. Right-aligned, as link_grid draws it.
  if (row.missing) {
    item.appendChild(el('div', 'tgone', row.missing));
    if (row.missing_paths) {
      item.title = 'No longer on disk:\n' + row.missing_paths.join('\n');
    }
  }
  item.addEventListener('click', function () {
    // Same payload a card sends - see cardFor for why the picture and
    // the id have to travel with the click.
    tellHost({ action: 'open', kind: row.kind || 'title',
               id: row.id || '', title: row.title || '',
               type: row.type || '', url: row.url || '',
               poster: row.art || row.cover || '', imdb: row.imdb || '' });
  });
  return item;
}


/* ---- the banner's pager -------------------------------------------
   windows.home._HeroDash, in CSS. Its constants: 18px at rest, 30px
   lit, 6px tall, a 200ms tween that grows the incoming pill while the
   outgoing one shrinks, and HERO_SLIDE_INTERVAL_MS of 6000 between
   slides. The rotation re-arms whenever a pill is used, because a slide
   that changes as somebody reaches for it is worse than no rotation. */
const HERO_SLIDE_MS = 6000;

function heroCarousel(heroes) {
  const box = el('div', 'herobox');
  // The billboard's entrance (app.css .herobox.enter): on arrival, and on
  // every slide change after it - a slide's words rise as it fades in.
  if (drawArrive && !REDUCED_MOTION) box.classList.add('enter');
  const slides = heroes.map(function (hero, i) {
    const slide = heroFor(hero);
    slide.classList.add('slide');
    if (i === 0) slide.classList.add('on');
    box.appendChild(slide);
    return slide;
  });

  let at = 0, timer = 0;
  const pager = el('div', 'pager');
  // 1367's "01 / 03": where the billboard is, in mono, before the dashes.
  const count = el('span', 'pagecount');
  const two = function (n) { return (n < 10 ? '0' : '') + n; };
  const writeCount = function () {
    count.innerHTML = '';
    count.appendChild(el('b', null, two(at + 1)));
    count.appendChild(document.createTextNode(' / ' + two(heroes.length)));
  };
  writeCount();
  pager.appendChild(count);
  const pills = heroes.map(function (_hero, i) {
    const pill = el('div', 'pill' + (i === 0 ? ' on' : ''));
    pill.title = 'Slide ' + (i + 1);
    pill.addEventListener('click', function (e) { e.stopPropagation(); show(i); });
    pager.appendChild(pill);
    return pill;
  });
  if (heroes.length > 1) box.appendChild(pager);

  function show(next) {
    if (next === at) return;
    slides[at].classList.remove('on');
    pills[at].classList.remove('on');
    at = (next + slides.length) % slides.length;
    slides[at].classList.add('on');
    pills[at].classList.add('on');
    writeCount();
    if (!REDUCED_MOTION) box.classList.add('enter');
    arm();
  }

  function arm() {
    clearInterval(timer);
    if (slides.length > 1) {
      timer = setInterval(function () { show(at + 1); }, HERO_SLIDE_MS);
    }
  }

  arm();
  // Reaching for the banner stops it moving under the pointer.
  box.addEventListener('mouseenter', function () { clearInterval(timer); });
  box.addEventListener('mouseleave', arm);
  return box;
}

/* **The late sources of a search arrive into place.** The server answers
   with the sources that are in after 1.5s and says how many are still
   running (`pending`, server._search); this asks again with more=1 until
   none are, and a section that was not drawn yet is inserted where its
   order puts it (Anime, Series, Movies, Reading, Cast), never at the
   end. The owner, 7 September 2026: "the searching ... takes too long to
   load" - 5.9s measured, of which every fast source was in by 1.1s. */
// The server holds a pull until a pending source lands (server
// SEARCH_MORE_WAIT_S), so the next one goes at once - 650ms here used to put
// up to two thirds of a second between a section being ready and drawn.
const SEARCH_PULL_MS = 30;
const SEARCH_PULL_BUDGET_MS = 20000;
async function pullSearch(term, mine, noteEl) {
  const started = performance.now();
  while (mine === token && performance.now() - started < SEARCH_PULL_BUDGET_MS) {
    await new Promise(function (r) { setTimeout(r, SEARCH_PULL_MS); });
    if (mine !== token) return;
    let found;
    try {
      found = await (await fetch('/api/search?q=' + encodeURIComponent(term)
                                 + '&more=1')).json();
    } catch (err) { return; }
    if (mine !== token) return;
    const added = mergeSections(page, found.sections || []);
    if (noteEl && found.note) noteEl.textContent = found.note;
    if (added) sayBatch('search', performance.now() - routeAt, added, 'late');
    if (!found.pending) return;
  }
}

function mergeSections(parent, sections) {
  let added = 0;
  sections.forEach(function (section) {
    if (!section.rows || !section.rows.length || !section.key) return;
    if (parent.querySelector('.row[data-skey="' + section.key + '"]')) return;
    // A real element, not a fragment: sectionsInto reads its parent's
    // dataset (the card style), and a fragment has none - the pull died
    // on that silently on the frozen build, 7 September 2026, leaving
    // "still searching reading" on screen with the section already in.
    const holder = el('div');
    holder.dataset.cardstyle = parent.dataset.cardstyle || '';
    sectionsInto(holder, [section]);
    const block = holder.firstChild;
    if (!block) return;
    const mine = parseInt(block.dataset.sorder || '99', 10);
    let before = null;
    parent.querySelectorAll('.row[data-sorder]').forEach(function (other) {
      if (!before && parseInt(other.dataset.sorder, 10) > mine) before = other;
    });
    parent.insertBefore(block, before);
    added += section.rows.length;
    if (section.key === 'anime') {
      // The same title must not stay under Series (server._search does
      // this when both are in; here Anime came after Series was drawn).
      const series = parent.querySelector('.row[data-skey="series"]');
      if (series) {
        section.rows.forEach(function (r) {
          const title = (r.title || '').trim().toLowerCase();
          series.querySelectorAll('.card').forEach(function (card) {
            if ((r.id && card.dataset.pid === r.id)
                || (title && card.dataset.ptitle === title)) card.remove();
          });
        });
        if (!series.querySelector('.card')) series.remove();
      }
    }
  });
  return added;
}

function sectionsInto(parent, sections) {
  sections.forEach(function (section) {
    if (!section.rows || !section.rows.length) return;
    const block = el('div', 'row');
    if (section.key) block.dataset.skey = section.key;
    if (section.order !== undefined) block.dataset.sorder = String(section.order);
    block.appendChild(el('h2', null, section.title));
    if (section.style === 'list') {
      // **A panel, beside its neighbour.** home._build_quick_list makes
      // "Quick Apps" and "Websites" two columns of a single row, each a
      // titled list of icon-and-name - not two full-width grids with a
      // path under every entry, which is what this drew before.
      block.classList.add('quick');
      const list = el('div', 'tiles');
      section.rows.forEach(function (row) { list.appendChild(tileFor(row)); });
      block.appendChild(list);
    } else {
      const strip = el('div', 'strip' + (section.style === 'person' ? ' faces' : '')
                       + (section.style === 'top10' ? ' top10' : '')
                       + (section.style === 'collections' ? ' colls' : ''));
      // A face is never a status card: the Cast row lands on Saved's
      // page style nowhere today, and pinning it here means it cannot
      // start to.
      const make = section.style === 'collections'
        ? function (row) { return collectionCard(row, true); }
        : (parent.dataset.cardstyle === 'status'
           && section.style !== 'person') ? statusCard : cardFor;
      section.rows.forEach(function (row, i) {
        // A custom list on Home holds film collections beside titles.
        const card = row.kind === 'collection' ? collectionCard(row, true) : make(row);
        // Netflix's rank, an outlined numeral behind the poster's edge.
        if (section.style === 'top10') {
          card.insertBefore(el('span', 'rankn', String(i + 1)), card.firstChild);
          // Every Discover row is numbered now, so ranks run past 9 -
          // a two-digit numeral takes a wider card (app.css .two).
          if (i + 1 >= 10) card.classList.add('two');
        }
        // Its place in the row, for the stagger (app.css .rvrow).
        card.style.setProperty('--i', String(Math.min(i + 1, 12)));
        strip.appendChild(card);
      });
      block.appendChild(strip);
      rowArrows(block, strip);
    }
    reveal(block, 'arrive', 'rvrow');
    parent.appendChild(block);
  });
}

/* ---- arriving (the redesign, 1 October 2026) -----------------------
   The owner's references were Netflix, 1367 Studio and A24, and what he
   picked from them was motion: 1367's things-rise-into-place, Netflix's
   hover cards and paged rows. app.css carries the curves (THE REDESIGN);
   this decides *when* anything moves, which is the part that can go
   wrong in this app in particular:

   - **A redraw is not an arrival.** Rule 13 redraws a list page on every
     change the owner makes ({redraw:1} from web_pages), and replaying an
     entrance under a page he is reading would be the "blink" he reported
     on 16 September all over again. go(route, {quiet:true}) is a redraw:
     nothing it draws rises.
   - **Two policies.** Grid cards rise whenever they are *new* - the first
     screen and every batch scrolled into after it - but not on a quiet
     redraw. Rows, shelf cards and list rows rise only when the page
     *arrives* (a different route from the last one drawn), so a sort, a
     Select toggle or a reorder redraws without replaying anything.
   - The flags hold for the synchronous render only; a microtask clears
     them, so a later batch is judged on its own.

   An element rises the first time it intersects the scroller, so a page
   pays only for what is on screen; the observer drops each one as it
   goes. Cards that arrive together are staggered by their position on
   screen (top, then left), the way 1367 lets a list come in one after
   another rather than as one block. */
let drawnRoute = null;
let drawQuiet = false;
let drawArrive = false;

/* **Pages sweep in the dock's direction** - the owner, 10 December 2026:
   "make the pages them selves also sweep on changing". The host says which
   way (+1: the new page is to the right on the dock, so it comes in from
   the right). Two paths:
   - a section change on the same page (Movies -> Anime): `m.sweep`, sent
     before the route draws, so it is usually waiting as a hint; one that
     lands just after the draw it was meant for sweeps that draw.
   - a page the host has just built: `m.sweepnow`, sent the moment the
     host *shows* it (main._show_page's landed). Not earlier, and that is
     measured: the page is kept hidden under the old page's fade, so a
     sweep started with its first draw ran unseen - filmed on the source
     tree, the cards were in place on the first visible frame. If nothing
     has drawn yet, the hint sweeps the first draw instead.
   A hint is good for SWEEP_HINT_MS, so a stale one never sweeps a later,
   unrelated draw. */
const SWEEP_HINT_MS = 1500;
/* How long a page the host has just shown is held at the sweep's start
   before it runs. Filmed on the source tree, 10 December 2026: the shown
   page's first frame on screen came 167ms after the old page's fade
   landed, while the document already called itself visible and had run
   its animation frames 5ms in - so no signal in here marks the moment,
   and a sweep started on one had spent most of itself unseen (rows 16px
   from home at their first visible frame, of a 115px run). */
const SWEEP_SEEN_DELAY_MS = 170;
let sweepHint = null;
let lastArriveAt = 0;

function sweepNow(dir) {
  if (REDUCED_MOTION) return;
  page.classList.remove('pagein', 'sweepin');
  page.style.setProperty('--sweep', (dir > 0 ? 1 : -1) * Math.round(Math.min(innerWidth * 0.06, 140)) + 'px');
  void page.offsetWidth;                   // restart the one-shot animation
  page.classList.add('sweepin');
}

/* **Started on the first frames that are actually seen.** The host shows a
   built page the moment the old one's fade lands, and filmed on the source
   tree the page's first visible frame came 220ms after that - Chromium
   producing a frame for a window that has just been shown. A sweep started
   on the message had spent most of its 420ms in that gap and arrived ~12px
   from home. So the content is held at the sweep's start (`sweeppre`)
   and the run begins after the document is visible and has had two
   animation frames, which Chromium does not run for a window it is not
   showing. The wait is logged, so his log says what it cost. */
/* The page is shown under the old page's fade (main._show_page) and draws
   behind it, built with `sweepready` in its URL (web_pages.ready_from): its
   draws are held at the sweep's start until `sweepnow`, which then runs at
   once - the page is already on screen, so there is no first-frame wait to
   cover (SWEEP_SEEN_DELAY_MS is for a page that was not readied). */
let sweepHeld = 0;
(function () {
  // A page built to be shown under the old page's fade (web_pages.ready_from).
  const m = /[?&]sweepready=(-?1)/.exec(location.search);
  if (m && !REDUCED_MOTION_EARLY()) {
    sweepHeld = +m[1];
  }
})();
function REDUCED_MOTION_EARLY() {
  return matchMedia('(prefers-reduced-motion: reduce)').matches;
}
function sweepWhenSeen(dir) {
  if (REDUCED_MOTION) return;
  const asked = performance.now();
  if (sweepHeld) {
    sweepHeld = 0;
    requestAnimationFrame(function () {
      page.classList.remove('sweeppre');
      sweepNow(dir);
      tellHost({ action: 'diag', what: 'sweep in', waited: Math.round(performance.now() - asked),
                 visible: document.visibilityState, readied: true });
    });
    return;
  }
  page.style.setProperty('--sweep', (dir > 0 ? 1 : -1) * Math.round(Math.min(innerWidth * 0.06, 140)) + 'px');
  page.classList.remove('pagein', 'sweepin');
  page.classList.add('sweeppre');
  const go2 = function () {
    setTimeout(function () {
      requestAnimationFrame(function () {
        page.classList.remove('sweeppre');
        sweepNow(dir);
        tellHost({ action: 'diag', what: 'sweep in', waited: Math.round(performance.now() - asked),
                   visible: document.visibilityState });
      });
    }, SWEEP_SEEN_DELAY_MS);
  };
  if (document.visibilityState === 'hidden') {
    const seen = function () {
      if (document.visibilityState === 'hidden') return;
      document.removeEventListener('visibilitychange', seen);
      go2();
    };
    document.addEventListener('visibilitychange', seen);
  } else {
    go2();
  }
}

function takeSweep() {
  const hint = sweepHint;
  sweepHint = null;
  return (hint && performance.now() - hint.at < SWEEP_HINT_MS) ? hint.dir : 0;
}

function beginDraw(route, quiet) {
  drawQuiet = !!quiet;
  drawArrive = !quiet && route !== drawnRoute;
  // A page drawn into the same document over another (a search, a tab
  // inside a page) cross-fades in - or sweeps, when the host said which
  // way (above). The very first draw of a page the host has just built
  // sweeps too when it carries a hint; without one it is left to the
  // shell's own transition.
  const dir = drawArrive ? takeSweep() : 0;
  if (sweepHeld && drawArrive) {
    // Readied under the fade: the first draw stays at the sweep's start.
    page.style.setProperty('--sweep', sweepHeld * Math.round(Math.min(innerWidth * 0.06, 140)) + 'px');
    page.classList.remove('pagein', 'sweepin');
    page.classList.add('sweeppre');
  } else if (dir) {
    sweepNow(dir);
    lastArriveAt = 0;
  } else if (drawArrive && drawnRoute !== null) {
    page.classList.remove('pagein', 'sweepin');
    void page.offsetWidth;                 // restart the one-shot animation
    page.classList.add('pagein');
    lastArriveAt = performance.now();
  }
  drawnRoute = route;
  Promise.resolve().then(function () { drawQuiet = false; drawArrive = false; });
  /* The way back from a collection puts the page where he left it. Here
     and not after go() resolves: changing the hash makes the router run
     go() a second time (hashchange), and that later render reset a
     scroll restored after the first one - measured on the source tree,
     9 December 2026, Home back at its top every time. The render after
     beginDraw is synchronous, so a microtask queued now runs after it. */
  if (scrollBack && scrollBack.route === route) {
    const at = scrollBack.at;
    scrollBack = null;
    Promise.resolve().then(function () {
      page.scrollTop = at;
      requestAnimationFrame(function () { page.scrollTop = at; });
    });
  }
}

const revealIO = ('IntersectionObserver' in window) ? new IntersectionObserver(
  function (entries) {
    const coming = entries.filter(function (e) { return e.isIntersecting; });
    coming.sort(function (a, b) {
      return (a.boundingClientRect.top - b.boundingClientRect.top)
          || (a.boundingClientRect.left - b.boundingClientRect.left);
    });
    coming.forEach(function (e, n) {
      const node = e.target;
      revealIO.unobserve(node);
      if (!node.classList.contains('rvrow')) {
        node.style.setProperty('--d', Math.min(n, 12) * 30 + 'ms');
      }
      node.classList.add('in');
    });
  }, { root: page, rootMargin: '0px 0px -4% 0px' }) : null;

const REDUCED_MOTION = matchMedia('(prefers-reduced-motion: reduce)').matches;

/* `when` is 'new' (rises unless this is a quiet redraw) or 'arrive'
   (rises only when the page has just arrived). Returns the node. */
function reveal(node, when, cls) {
  if (!revealIO || REDUCED_MOTION || drawQuiet) return node;
  if (when === 'arrive' && !drawArrive) return node;
  node.classList.add(cls || 'rv');
  revealIO.observe(node);
  return node;
}

/* ---- the header pill (1367) ----------------------------------------
   The window's title bar draws its search group into a capsule once the
   page has left its top (window_chrome.TitleBar.set_compact). The page
   says so only when it *crosses* PILL_AT_PX - one message per crossing,
   never one per scroll event - and a page drawn fresh, which starts at
   its top, reports that too. */
const PILL_AT_PX = 48;
let pillOn = false;
function reportPill() {
  const on = page.scrollTop > PILL_AT_PX;
  if (on === pillOn) return;
  pillOn = on;
  tellHost({ action: 'scrolled', on: on ? 1 : 0 });
}
page.addEventListener('scroll', reportPill, { passive: true });

/* ---- the card tilt --------------------------------------------------
   The owner, 1 October 2026: "make the cards on all pages hover
   animation rotate towards cursor". One listener for the whole page,
   at most one update a frame (the pointer reports faster than the panel
   draws), writing two custom properties on the one hovered picture;
   app.css turns them into the lean.

   **The card's rect, never the picture's.** A card carries
   content-visibility, and reading a rect *inside* one forces its
   skipped subtree to lay out (rules/ui.md, 890ms measured once); the
   card's own rect is free, and the picture is centred in it. A card in
   select mode does not lean - its tick is what is being aimed at. */
const TILT_MAX_DEG = 9;
let tiltArt = null, tiltEvent = null, tiltFrame = 0;

function tiltRelease() {
  if (!tiltArt) return;
  tiltArt.classList.remove('tilting');
  tiltArt.style.removeProperty('--rx');
  tiltArt.style.removeProperty('--ry');
  tiltArt = null;
}

function tiltStep() {
  tiltFrame = 0;
  const e = tiltEvent;
  const card = e && e.target && e.target.closest
    ? e.target.closest('.card, .gc, .sc') : null;
  const art = card && !card.classList.contains('picking')
    && !card.classList.contains('dragging')
    ? card.querySelector('.art, .p, .sart') : null;
  if (art !== tiltArt) tiltRelease();
  if (!art) return;
  const box = card.getBoundingClientRect();
  if (!box.width || !box.height) return;
  const x = Math.max(-0.5, Math.min(0.5, (e.clientX - box.left) / box.width - 0.5));
  const y = Math.max(-0.5, Math.min(0.5, (e.clientY - box.top) / box.height - 0.5));
  tiltArt = art;
  art.classList.add('tilting');
  // Leaning *toward* the pointer: the side under it comes forward.
  art.style.setProperty('--ry', (x * 2 * TILT_MAX_DEG).toFixed(2) + 'deg');
  art.style.setProperty('--rx', (-y * 2 * TILT_MAX_DEG).toFixed(2) + 'deg');
}

if (!REDUCED_MOTION) {
  page.addEventListener('pointermove', function (e) {
    if (e.pointerType && e.pointerType !== 'mouse' && e.pointerType !== 'pen') return;
    tiltEvent = e;
    if (!tiltFrame) tiltFrame = requestAnimationFrame(tiltStep);
  }, { passive: true });
  page.addEventListener('pointerleave', tiltRelease, { passive: true });
  // A scroll moves the card out from under a still pointer without a
  // pointermove, so the lean is let go rather than left behind.
  page.addEventListener('scroll', tiltRelease, { passive: true });
}

/* ---- a row's arrows (Netflix) --------------------------------------
   Two round buttons over the row's ends, shown on hover when there is
   somewhere to go, paging the strip by most of its width on Netflix's
   own pace (~0.7s, ease-in-out) rather than the wheel's 6-12 frame
   ease, which is sized for a notch. A wheel or a finger takes the row
   back from it at once (the wheel handler stops strip._side; this
   stops itself when scrollLeft moves under it). */
const PAGE_ROW_MS = 700;
const PAGE_ROW_EASE = bezier(0.65, 0, 0.35, 1);

function pageStrip(strip, dir) {
  if (strip._side) strip._side.stop();
  if (strip._paging) cancelAnimationFrame(strip._paging);
  const from = strip.scrollLeft;
  const limit = strip.scrollWidth - strip.clientWidth;
  const to = Math.max(0, Math.min(limit, from + dir * strip.clientWidth * 0.85));
  if (to === from) return;
  const began = performance.now();
  let last = from;
  function step(now) {
    if (Math.abs(strip.scrollLeft - last) > 2) { strip._paging = 0; return; }
    const done = Math.min(1, (now - began) / PAGE_ROW_MS);
    last = from + (to - from) * PAGE_ROW_EASE(done);
    strip.scrollLeft = last;
    strip._paging = done < 1 ? requestAnimationFrame(step) : 0;
  }
  strip._paging = requestAnimationFrame(step);
}

function rowArrows(block, strip) {
  const left = el('button', 'rowarrow l', '');
  const right = el('button', 'rowarrow r', '');
  left.title = 'Previous'; right.title = 'Next';
  function sync() {
    const limit = strip.scrollWidth - strip.clientWidth;
    left.classList.toggle('can', strip.scrollLeft > 2);
    right.classList.toggle('can', limit > 2 && strip.scrollLeft < limit - 2);
  }
  left.addEventListener('click', function (e) { e.stopPropagation(); pageStrip(strip, -1); });
  right.addEventListener('click', function (e) { e.stopPropagation(); pageStrip(strip, 1); });
  // Read on hover and as the row moves, never per frame of the page.
  block.addEventListener('mouseenter', sync);
  strip.addEventListener('scroll', sync, { passive: true });
  block.appendChild(left);
  block.appendChild(right);
}

/* ---- the reader ---------------------------------------------------
   One long strip of pictures, scrolled by the browser. The Qt reader
   this replaces built the same strip out of widgets and had to pace its
   own scrolling; here there is nothing to pace.

   **Every page reserves its true height before it loads**, taken from
   the first picture that arrives, because a scanlated chapter is
   uniform. Without it each image replaces a guessed box with its real
   one and everything below moves - once per page, twenty to two hundred
   times a chapter, which is the reader "jumping" as it loads. */
let readerState = { id: '', index: 0, key: '', total: 0, zoom: 1 };
// A novel's text at 100%: about what a reading site sets (kolnovel's own
// column is 16px at 200% line height; this is a little larger for a
// desktop window read from further away).
const NOVEL_TEXT_PX = 19;
/* **The novel's typeface, the reader's choice** - the owner, 10 October
   2026: "make the font size and font type customizable in the novels".
   Faces that ship with Windows, so every pick renders without a
   download; Arabic and English keep separate lists and separate
   remembered picks, since no Latin book face carries Arabic. "" is the
   stylesheet's own (.ntext). */
const NOVEL_FONTS = {
  ar: [['', 'Default'], ['Segoe UI', 'Segoe UI'], ['Tahoma', 'Tahoma'],
       ['Arial', 'Arial'], ['Sakkal Majalla', 'Sakkal Majalla'],
       ['Traditional Arabic', 'Traditional Arabic'],
       ['Simplified Arabic', 'Simplified Arabic'],
       ['Times New Roman', 'Times New Roman']],
  en: [['', 'Default'], ['Georgia', 'Georgia'],
       ['Palatino Linotype', 'Palatino'], ['Cambria', 'Cambria'],
       ['Constantia', 'Constantia'], ['Calibri', 'Calibri'],
       ['Bahnschrift', 'Bahnschrift'], ['Consolas', 'Consolas']],
};
// The reader's key handler, so re-opening a chapter replaces it
// rather than stacking a second one that also changes chapter.
let readerKeys = null;
// The strip's ResizeObserver, for the same reason - a re-opened chapter
// replaces it rather than leaving the old one sizing a detached strip.
let readerResize = null;
// Closes the reader's Apps & Websites menu (launcherMenu), or null when
// none is down - a chapter change and the host's Escape both call it.
let launcherClose = null;
// The launcher's tab, kept between openings (and chapters).
let launcherTab = 'apps';
/* **The launcher's tiles are built once and kept** - the owner, 1
   December 2026: "inside the reader the images load every time I open
   the apps or games or webs tabs!!!". Every tab click and every opening
   emptied the list and built every tile again (tileFor), so each icon was
   a new <img> - two with the hover picture - fetched, decoded and drawn
   from nothing, and the menu said "loading..." until /api/launchers had
   answered, every time it opened. Now the last answer (launcherData) and
   each tab's tiles (launcherTiles: the rows they were built from, and the
   nodes) live as long as the page: a tab shows the same elements, whose
   pictures are already decoded, and the menu draws what it had at once.
   A fresh answer replaces a tab's tiles only when its rows changed. They
   are asked for once as the reader opens (launcherMenu), so the first
   opening is ready too.

   Not reproduced off his screen, said plainly: in headless Edge over the
   real server and a copy of his data (scratch h_launch_real.py) a rebuilt
   tab drew every icon in its first frame, GPU raster or not - a headless
   screenshot may wait for pictures the window does not. What is measured
   is the cause's size: new pictures per tab click, before and after. */
let launcherData = null;
const launcherTiles = {};
function launcherList(key) {
  const rows = (launcherData && launcherData[key]) || [];
  const sig = JSON.stringify(rows);
  const have = launcherTiles[key];
  if (have && have.sig === sig) return have.nodes;
  const nodes = rows.map(function (row) {
    const tile = tileFor(row);
    // The menu open at the time of the click, not the one built with it.
    tile.addEventListener('click', function () { if (launcherClose) launcherClose(); });
    // Decoded now, off the page, so the first sight of a tab is drawn whole.
    tile.querySelectorAll('img').forEach(function (img) {
      if (img.decode) img.decode().catch(function () {});
    });
    return tile;
  });
  launcherTiles[key] = { sig: sig, nodes: nodes };
  return nodes;
}
let launcherAsking = null;
function launcherFetch() {
  if (launcherAsking) return launcherAsking;
  launcherAsking = fetch('/api/launchers').then(function (r) { return r.json(); })
    .then(function (data) {
      launcherData = data;
      ['apps', 'websites', 'games'].forEach(launcherList);
      return data;
    })
    .finally(function () { launcherAsking = null; });
  return launcherAsking;
}

/* **Apps and Websites, from inside the reader.** The owner, 29 October
   2026: "add a feature that I can open my apps and websites from inside
   the video player and reader". A menu under the bar's launcher button
   holding Home's own rows (server `launchers`: most recently opened
   first, "Not found" where a program is gone), and a row is Home's own
   tile - its click is the same {action:'open', kind:'app'|'site'|'game'},
   which web_reader._open_card launches the way Home does.

   Inside the bar, so the pointer on the menu is the pointer on the bar
   and it stays down (.rbar:hover). Asked for each time it opens, so
   what was just launched is first the next time. Escape never reaches
   the page (webview2_host._accelerator takes it for the app), so the
   shell is told the menu is up and asks for it to close
   (web_reader._escape_pressed). */
function launcherMenu(button, bar) {
  let menu = null;
  function close() {
    if (!menu) return;
    menu.remove();
    menu = null;
    launcherClose = null;
    button.classList.remove('on');
    button.blur();                // let the bar hide again (.rbar:focus-within)
    removeEventListener('pointerdown', outside, true);
    tellHost({ action: 'launcher', open: 0 });
  }
  function outside(e) {
    if (menu && !menu.contains(e.target) && !button.contains(e.target)) close();
  }
  /* **Two tabs, one list each** - the owner, 29 October 2026: "make the
     Apps and Websites has different tabs not in the same scrollable
     small window". The tabs sit above the list, outside its scroller. */
  function fill() {
    const data = launcherData;
    menu.innerHTML = '';
    const tabs = el('div', 'rlaunch-tabs');
    const list = el('div', 'rlaunch-list');
    let shown = null;
    // The list scrolls itself - the page's wheel glide takes every wheel
    // event on the window and would scroll the chapter behind it.
    list.addEventListener('wheel', function (e) {
      e.preventDefault();
      e.stopPropagation();
      list.scrollTop += e.deltaY;
    }, { passive: false });
    function show(key) {
      launcherTab = key;
      Array.prototype.forEach.call(tabs.children, function (b) {
        b.classList.toggle('on', b.dataset.tab === key);
      });
      const nodes = data ? launcherList(key) : [];
      shown = nodes;
      list.scrollTop = 0;
      if (!data) list.replaceChildren(el('div', 'rlaunch-none', 'loading\u2026'));
      else if (!nodes.length) list.replaceChildren(el('div', 'rlaunch-none', 'None added yet'));
      else list.replaceChildren.apply(list, nodes);
    }
    menu.reshow = function () {
      // A fresh answer: the tab is drawn again only if its tiles changed.
      if (launcherList(launcherTab) !== shown) show(launcherTab);
    };
    // Games beside them - his ask of the same evening.
    [['apps', 'Apps'], ['websites', 'Websites'], ['games', 'Games']].forEach(function (pair) {
      const tab = el('button', 'rlaunch-tab', pair[1]);
      tab.dataset.tab = pair[0];
      tab.addEventListener('click', function () { show(pair[0]); });
      tabs.appendChild(tab);
    });
    menu.appendChild(tabs);
    menu.appendChild(list);
    show(launcherTab);
  }
  button.addEventListener('click', async function () {
    if (menu) { close(); return; }
    if (launcherClose) launcherClose();
    menu = el('div', 'rlaunch');
    const mine = menu;
    // Under its button, whatever the right-hand cluster grows to.
    const edge = bar.getBoundingClientRect().right - button.getBoundingClientRect().right;
    menu.style.right = Math.max(8, Math.round(edge)) + 'px';
    fill();
    bar.appendChild(menu);
    button.classList.add('on');
    launcherClose = close;
    addEventListener('pointerdown', outside, true);
    tellHost({ action: 'launcher', open: 1 });
    const had = launcherData;
    try {
      await launcherFetch();
    } catch (err) {
      if (!launcherData) launcherData = {};   // drawn as empty tabs below
    }
    if (menu !== mine) return;          // closed while it was asked for
    if (had) mine.reshow(); else fill();
  });
  // Asked for as the reader opens, so the first opening has its tiles.
  if (!launcherData) launcherFetch().catch(function () {});
}

/* **The reader's top bar follows the pointer's position** (app.css
   .rbar.shown says why :hover could not be trusted with it). Shown while
   the pointer is in the top READER_BAR_REACH_PX (the old .rreach strip)
   or on anything inside the bar - its launcher menu hangs below it - and
   hidden by the first move that is neither. A pointer that leaves the
   page while the bar is up is either over the bar's drag region or out
   of the window across its top edge; both keep the bar, and the next
   move inside the page decides again. That leave is said once a session,
   so a report from another machine arrives with its cause attached. */
const READER_BAR_REACH_PX = 72;
let readerBar = null;
let readerBarLeaveSaid = false;
let readerBarY = -1;
document.addEventListener('pointermove', function (e) {
  const bar = readerBar;
  if (!bar || !bar.isConnected) return;
  readerBarY = e.clientY;
  bar.classList.toggle('shown',
    e.clientY < READER_BAR_REACH_PX || bar.contains(e.target));
}, { passive: true });
document.addEventListener('pointerout', function (e) {
  if (e.relatedTarget) return;                 // still inside the page
  const bar = readerBar;
  if (!bar || !bar.isConnected || !bar.classList.contains('shown')) return;
  if (readerBarLeaveSaid) return;
  readerBarLeaveSaid = true;
  tellHost({ action: 'diag', what: 'reader bar held',
             y: Math.round(readerBarY), fs: document.body.classList.contains('fs') ? 1 : 0 });
}, { passive: true });

async function openChapter(id, index) {
  if (launcherClose) launcherClose();
  // The zoom survives a chapter change - it is the reader's setting,
  // not the chapter's (it reset to 100% on every Next; review, 3
  // September 2026).
  readerState = { id: id, index: index, key: '', total: 0,
                  zoom: readerState.zoom || 1 };
  page.scrollTop = 0;
  page.innerHTML = '';

  // **The top bar, control for control as windows/reader builds it.**
  // Its _build_bar puts the way out and the chapter list at the far
  // left with the chapter's own number beside them, the title centred on
  // the *window* rather than between the two clusters (they are
  // different widths, so a centred flex item would sit off centre by
  // half their difference - reader's own note), and to the right: full
  // screen, then the size buttons around the percentage, then download,
  // refresh and open-in-browser. The glyphs are the same codepoints from
  // the same font, so these are the icons the Qt bar draws.
  const topbar = el('div', 'rbar');
  // Shown on hover only - the owner's ask. A reach for the top of the
  // window brings it back; reading is otherwise uninterrupted.
  const reach = el('div', 'rreach');
  page.appendChild(reach);

  const left = el('div', 'rgroup');
  const back = el('button', 'rglyph', '\ue76b');      // ChevronLeft
  back.title = 'Leave the reader (Esc)';
  back.addEventListener('click', function () { tellHost({ action: 'close' }); });
  /* **The chapter list is this dropdown, and there is no second one.**
     The owner, 4 September 2026: "the ch list button, REMOVE IT
     ENTIRELY AND REMOVE ITS PAGE" and "make the ch selection list in
     the bottom bar of reader at top bar instead of the ch num in the
     mid of top bar".

     There were three ways to change chapter - a button to a whole
     chapter-list *page*, a dropdown on the floor, and Previous/Next -
     and the page was the odd one out: the details page already lists
     every chapter with its read ticks, so the reader's copy of it was
     a second list to keep working and a second place to be wrong.

     The dropdown takes the middle, where the chapter's own number was
     (`title` below): it says which chapter is open, which is all that
     number did, and changes it without leaving the page. The series
     name keeps the left, where he put it on 1 September. */
  const num = el('div', 'rnum', '');
  left.appendChild(back); left.appendChild(num);

  const jump = el('select', 'rjump rtitle');
  jump.title = 'Chapter';
  const label = el('div', 'rlabel', 'loading\u2026');

  const right = el('div', 'rgroup rright');
  // Apps and Websites (launcherMenu) - first on the right, apart from
  // the controls that act on this chapter.
  const launch = el('button', 'rglyph', '\ue71d');    // AllApps
  launch.title = 'Apps and websites';
  launcherMenu(launch, topbar);
  const full = el('button', 'rglyph', '\ue740');      // FullScreen
  full.title = 'Full screen (F)';
  full.addEventListener('click', function () {
    tellHost({ action: 'key', key: 'F11' });
  });
  const zoomOut = el('button', 'rglyph', '\u2212');
  zoomOut.title = 'Smaller (\u2212)';
  const zoomLabel = el('div', 'rzoom', '100%');
  zoomLabel.title = "Page size - 100% is the image's own size (0 resets)";
  const zoomIn = el('button', 'rglyph', '+');
  zoomIn.title = 'Bigger (+)';
  const download = el('button', 'rglyph', '\ue896');  // Download
  download.title = 'Download this chapter';
  const refresh = el('button', 'rglyph', '\ue72c');   // Refresh
  refresh.title = 'Reload the chapter (R)';
  const browser = el('button', 'rglyph');
  const globe = el('span', 'rglobe');                   // the owner's globe
  globe.style.webkitMaskImage = 'url(' + GLOBE_MASK + ')';
  globe.style.maskImage = 'url(' + GLOBE_MASK + ')';
  browser.appendChild(globe);
  browser.title = 'Open in browser';
  [launch, full, zoomOut, zoomLabel, zoomIn, download, refresh, browser]
    .forEach(function (node) { right.appendChild(node); });

  topbar.appendChild(left);
  topbar.appendChild(jump);
  topbar.appendChild(right);
  topbar.appendChild(label);
  page.appendChild(topbar);
  readerBar = topbar;

  // **The chapter controls, on the floor.** reader.BOTTOM_HEIGHT is 60
  // and _build_bottom puts them left to right as previous, the jump
  // list, next - the list being a dropdown that changes chapter without
  // leaving the page, which is a different thing from the top bar's
  // button back to the chapter list.
  const floorReach = el('div', 'rreach-b');
  page.appendChild(floorReach);
  const floor = el('div', 'rfloor');
  const prev = el('button', 'rbtn', '\u2039  Previous Chapter');
  const next = el('button', 'rbtn', 'Next Chapter  \u203A');
  // The jump list moved to the top bar (see above); the floor keeps
  // the two buttons it always had.
  floor.appendChild(prev);
  floor.appendChild(next);
  page.appendChild(floor);

  const strip = el('div', 'reader');
  page.appendChild(strip);

  // Asked beside the pages, not after them - see startPlace.
  stopPlace();
  const placeAsk = fetch('/api/place?id=' + encodeURIComponent(id))
    .then(function (r) { return r.json(); })
    .catch(function () { return {}; });

  let data;
  try {
    data = await (await fetch('/api/pages?id=' + encodeURIComponent(id) +
                              '&i=' + index)).json();
  } catch (err) {
    label.textContent = 'could not load';
    strip.appendChild(el('div', 'empty', 'could not load this chapter'));
    return;
  }
  if (data.error) {
    label.textContent = data.error;
    strip.appendChild(el('div', 'empty', data.error));
    return;
  }
  // **A chapter with no pages says so.** Found by the aggressive reader
  // pass of 6 September 2026: two of ten chapters opened blank and
  // silent - Lava Scans lists its paid chapters (the "30" in the row is
  // the coin price) and a "latest chapter" placeholder beside the free
  // ones, and answers 200 with no <img> for them. The reader drew
  // nothing, said nothing, and marked the chapter read. The bars, the
  // previous/next buttons and the browser button below are still wired,
  // so the reader is left, not abandoned.
  /* **A novel's chapter is text** (server: backend.pages answers `text`
     instead of `pages` for helpers/novel_sites). Everything around the
     page - the bar, the jump list, Previous/Next, the keys and the read
     mark - is the same reader; only the column is different, and the
     zoom is the text's size. */
  const isText = Array.isArray(data.text);
  const noPages = isText ? !data.text.length : !(data.pages && data.pages.length);
  if (noPages) {
    const box = el('div', 'empty rnopages');
    box.appendChild(el('div', 'rnopages-head', isText
      ? 'This chapter has no text here'
      : 'This chapter has no pages here'));
    box.appendChild(el('div', 'rnopages-why', data.reason === 'locked'
      ? 'The site lists it as a paid or locked chapter.'
      : (data.reason === 'unreachable'
          ? 'The site did not answer for it.'
          : 'The site shows no pages for it yet.')));
    const onSite = el('button', 'rbtn', 'Open on the site');
    onSite.addEventListener('click', function () {
      tellHost({ action: 'browser', id: id, i: index });
    });
    box.appendChild(onSite);
    strip.appendChild(box);
  }

  /* reader.MEDIUM_TARGET_WIDTH, kept for one job only: the size of the
     box a page occupies *before* it has arrived, so nothing below jumps
     as the chapter fills in. What a page is actually drawn at is its
     own width - see sizePage. In CSS px, capped to the column by the
     same `min(..., 100%)` the loaded page is held to, and no longer
     divided by devicePixelRatio - sizePage stopped dividing on 2
     September 2026 (below), and a box a fifth narrower than the page
     that replaces it is exactly the jump this estimate exists to stop. */
  const WIDTHS = { manga: 1100, manhwa: 762, manhua: 762, comic: data.paged ? 1024 : 800 };
  strip.style.setProperty('--pagew', (WIDTHS[data.medium] || 1100) + 'px');
  // The strip's own gutter, .reader's horizontal padding in app.css -
  // 30px a side, the site's own `.container{padding:0 30px}`.
  const STRIP_PAD = 30;
  function availableWidth() {
    // clientWidth counts the padding; the column a page may fill is what
    // is left inside it. Read live rather than once: the scrollbar
    // arrives after the first pages do and takes 12px off the strip.
    // The padding is read off the strip too, not assumed: a manga strip
    // has none (app.css .reader.paged), everything else keeps the 30px.
    let pad = 2 * STRIP_PAD;
    try {
      const cs = getComputedStyle(strip);
      pad = (parseFloat(cs.paddingLeft) || 0) + (parseFloat(cs.paddingRight) || 0);
    } catch (err) { /* the constant stands */ }
    return Math.max(1, strip.clientWidth - pad);
  }
  // reader.STRIP_ASPECT_MIN - a page shaped like a strip is one whatever
  // the entry's type says, which is what decides the gap below.
  const STRIP_ASPECT = 3.0;
  // **Only manga.** The owner, 1 September 2026: "ONLY in manga add a
  // tiny space between pages". A manga page is a bordered scan and the
  // join between two of them is invisible without it; a manhwa or
  // manhua strip is one continuous image cut into pieces, and a gap
  // there would draw a line through the artwork.
  // A scanned comic is pages too; WEBTOON's are one picture cut into slices.
  if (data.medium === 'manga' || data.paged) strip.classList.add('paged');
  // **And only manga fills a spread to the column** - see sizePage.
  const fillSpreads = data.medium === 'manga';
  /* **A manga single page at 85% of the site's size.** The owner, 6
     September 2026: "decrease the Manga ONLY SINGLE PAGES width by 15%
     keeping the good quality". Only a paged manga scan - a spread fills
     the column (sizePage) and a strip-shaped page is a strip whatever
     the entry is typed (STRIP_ASPECT) - and the quality is askForExact's
     job as before: the proxy resamples the scan once to the device
     pixels actually drawn. */
  const MANGA_SINGLE_SCALE = 0.85;
  function singleWant(natW, natH) {
    if (!fillSpreads || !natW) return natW;
    if (natH && natH / natW >= STRIP_ASPECT) return natW;
    return Math.round(natW * MANGA_SINGLE_SCALE);
  }
  readerState.key = data.key || '';
  readerState.total = data.total || 0;

  /* **Every page at its own width in CSS px, capped to the column, times
     the zoom - which is what the site draws.** The owner, three times
     over, the last on 2 September 2026: "the 3asq mangas still do not
     show the real size and quality of pages" and "make sure to show it
     as is in the browser website".

     The first pass here (same day) fixed a target width derived once
     per chapter from whichever page reported first - Kingdom (WAN)
     opens on a 2560 spread and drew every 828 page at ~1550, One Piece
     ch.1191 mixes 822, 1644 and 3288 in one chapter - and it fixed that
     by drawing each page at naturalWidth / devicePixelRatio: 1:1 device
     pixels, never upscaled. That was the wrong target. Measured against
     the site on Kingdom ch.886 (3asq.online/manga/kingdom-2/886/):

       what the app fetches is byte-identical to what the site shows
       (00.jpg 2760x1917 2.37MB, 01.jpg 1325x1920 1.94MB, 02.jpg
       1325x1920 2.38MB, served through /img/<token> unscaled) - so
       quality was never lost in transit; only the DRAWN size differed.

       the site's CSS: `.container{max-width:100%;padding:0 30px}`,
       `.main-col{width:100%}` (the sidebar is hidden on a reading page)
       and Madara's `.reading-content img{max-width:100%;height:auto}`,
       so it draws every page at min(naturalWidth, viewport - 60) CSS
       px, centred, and lets the browser upscale at DPR > 1. On his
       2560px panel at DPR 1.25 (CSS viewport ~2048) that is 01.jpg at
       1325 CSS px = 1656 device px, and the 2760 spread at ~1988.

       the app drew 01.jpg at 1325 / 1.25 = 1060 CSS px = 1325 device
       px: sharper per pixel and 20% smaller on screen, and the 20% is
       what he has been reporting as "zoomed out" and "not the real
       size".

     So the rule is now the site's rule, and the browser upscales at
     DPR > 1 exactly as the site does. It is also every other reading
     site's rule - Madara/WP-manga themes and the MangaDex-style readers
     all draw `max-width:100%; height:auto` in a padded column - so no
     site needs a case of its own here. Zoom multiplies the site's size
     (100% is the site's size), and the result is still held to the
     column: a page wider than the strip would be centred by the flex
     row and clipped on both sides by #page's overflow-x, which is
     unreadable rather than bigger. */
  /* **One width for the whole chapter, and it is the chapter's own.**
     The owner, 3 September 2026: "the 3asq readings are still not
     loading on fixed pages size and not in good quality as the source
     website".

     Measured that day, every page of two real 3asq chapters fetched
     directly: Kingdom (WAN) ch.886 is **twenty pages at 1325x1920 and
     one spread at 2760x1917**; One Piece ch.1191 is **twelve at
     1644x2400 (one 1644x2335) and three spreads at 3288x2400**. A
     chapter is uniform, and a spread is exactly twice a single page -
     the "822, 1644 and 3288 in one chapter" this file used to record
     was not what these chapters hold.

     So drawing each page at its *own* naturalWidth, which is what this
     did, gave a fixed width by accident for the loaded pages and a
     different one for every page still loading: `--pagew` is
     reader.MEDIUM_TARGET_WIDTH (manga 1100) and the real pages are
     1325 or 1644, so the strip stepped in and out by 20-30% as it
     filled - which is the "not ... on fixed pages size" half of the
     report, and it is worst on 3asq because 3asq's scans are the widest.

     `single` is learned from the first page that is not a spread and
     every single page is then drawn at it, capped to the column;
     `--pagew` is set to the same number so an unloaded box already
     occupies it. A spread keeps its own width, capped the same way,
     because that is what the site does with it and halving it would
     draw two facing pages at half size.

     Quality is unchanged and is still the site's rule: nothing is
     drawn wider than the column, so nothing is upscaled beyond what
     Madara's own `max-width:100%` upscales - and the pages inside one
     chapter differ by pixels, not by a factor, so holding them to one
     width costs nothing measurable. */
  /* **The Qt reader's own rule, number for number.** The owner, 3
     September 2026: *"the reading view page sizes and the quality are
     not good at all, compare them with the old Qt and make it like the
     Qt it was good! (keep the Webviewer2)"*.

     So this is windows/reader.py's `_on_page_width` transcribed rather
     than re-derived, and its constants are that file's:

       MEDIUM_TARGET_WIDTH  manga 1100, manhwa 762, manhua 762
       STRIP_TARGET_WIDTH   762      (a page taller than 3x its width)
       STRIP_ASPECT_MIN     3.0

     and the rule it applies, in logical pixels:

       a strip-shaped page  -> STRIP_TARGET_WIDTH, whatever the entry
                               calls itself;
       a paged scan wider
       than its medium's
       target               -> its own width, capped to the window
                               ("native up to the window" - his ask of
                               24 August, "why does the ch appear in
                               less resolution than the original");
       a paged scan narrower -> the medium's target, i.e. scaled up to
                               a readable column;
       a double-page spread -> fitted to the window, untouched by the
                               above (reader._show does exactly this).

     What that gives on the four chapters measured 3 September 2026,
     with 1899 CSS px of column:

       Kingdom 883    1326 wide, aspect 1.45  -> 1326  (its own width)
       Kingdom 885     829 wide, aspect 2.32  -> 1100  (manga's target)
       One Piece      1644/822,  aspect 1.46  -> 1644 / 1100
       Eternal Supreme 800 wide, aspect 14.3  ->  762  (a strip)

     The previous version here drew every one of them at 1326 - one
     size, which is what "fixed page size" had asked for, and the wrong
     size for a webtoon strip and for a narrow manga scan. Qt never had
     one size; it had one size *per medium and per shape*, and that is
     what he is comparing against.

     Unknown media keep their own width, capped to the column, because
     that is what Qt does when MEDIUM_TARGET_WIDTH has no row: it never
     sets a base scale at all. */
  const DPR = window.devicePixelRatio || 1;
  let single = 0;          // this chapter's page width, in image pixels

  /* **Qt's targets are image pixels, and that is the half that was
     missing.** The owner, 4 September 2026: "the manga still has no
     size and quality as before in Qt".

     reader._decode_page_job scales a page to `target` **pixels** and
     `_tagged` then hands the pixmap to Qt with the screen's device
     ratio on it - so a 1100-pixel page occupies 1100/1.25 = 880
     *logical* pixels on his panel and is blitted one image pixel to one
     screen pixel. Nothing is ever resampled at paint time; the one
     resample happens in the decode, with SmoothTransformation, and the
     result is exact.

     The first attempt at this read the same numbers as CSS pixels, so
     every page came out 1.25x too wide AND upscaled by the compositor
     on top - bigger and softer, which is precisely the two words he
     used. Dividing by the device ratio is what makes it Qt.

     Measured against his own chapters (1899 CSS px of column, DPR 1.25):

       Kingdom 883   1326px scan -> 1326 image px -> 1061 CSS (1:1)
       Kingdom 885    829px scan -> 1100 image px ->  880 CSS
       One Piece      822px scan -> 1100 image px ->  880 CSS
       Eternal Sup.   800px strip ->  762 image px ->  610 CSS (a downscale)
       any spread                 -> the column, as reader._show fits it

     This is about 20% smaller on screen than the version before it, and
     that is the trade he has now asked for twice: Qt's size was the one
     he called good. The zoom control multiplies it. */
  /* **The medium's width is the size; the file's width is the quality,
     and they are two different questions.** The owner, 4 September
     2026: "the reader quality is bad in all readings, but the 3asq also
     has the pages size different from the source site!!!!"

     Measured against the site he reads on, same chapter, same maximised
     window: 3asq draws its page at about **55%** of the screen, which
     on his panel is ~1136 CSS px - and MEDIUM_TARGET_WIDTH's 1100 is
     that number. The scan itself is only **829 px** (the reader's own
     `reader sized` line), so the site is *enlarging* it too. Drawing it
     at 829 to avoid that made it 40% of the screen and no longer the
     size he reads at, which is the pass before this one.

     So the size stays the medium's - Qt's own targets - and the
     enlargement is made to cost nothing, which is askForExact's job
     below: the browser upscales the original file once, rather than the
     proxy upscaling it *and* re-encoding it and the browser then drawing
     that. Two resamples and a JPEG round trip is what "the quality is
     bad in all readings" was. */
  /* **The site's rule, and nothing else - 5 September 2026.** The owner:
     "3asq manga page size and sharpness: make it like the source site
     exactly on size and quality, also the other sites like TeamX and
     others". Measured that day on his own three reading hosts, each
     site's reader page fetched with its stylesheets and one chapter's
     images:

       3asq (Madara)       page 1325x1920, `.reading-content img
                           {max-width:100%}` in a `.container{max-width:
                           100%;padding:0 30px}` - drawn at its natural
                           width, capped to the column (1327 of a 1638px
                           viewport, read off the live page)
       TeamX/olympustaff   page 760x12945, `.manga-chapter-img` in a
                           `.reading-content{padding:0}` column - natural
       Lava Scans          page 800x14995, `.reader-area{max-width:800px}
                           .reader-area img{width:100%}` - 800, which is
                           the natural width of every page it serves

     So every site draws a page at its own width in CSS px, capped to
     the column, and the medium floors this function used to apply
     (manga 1100, strips 762) are what made the app differ: an 829px
     3asq chapter drew at 1100 - a 1.33x enlargement the site does not
     make, which is the "sharpness" in his report - and a 800px strip
     drew at 762, 5% under the site. His earlier ask to make narrow
     scans bigger (4 September) is superseded by this one, and said so
     here rather than silently.

     Quality follows from size: a page drawn at its natural CSS width on
     a 125% display is enlarged 1.25x by *some* resampler either way;
     the site leaves that to the browser's bilinear stretch, the app asks
     the proxy for the device pixels once (askForExact, server._scaled's
     LANCZOS + unsharp, measured 13.53 against 10.18 for the stretch) and
     draws them 1:1. Same size, at least the site's sharpness. */
  function targetFor(naturalWidth, naturalHeight, available) {
    return Math.min(naturalWidth, available);
  }
  /* **The target is a width on the page, not a count of image pixels.**
     The owner, 4 September 2026, with the app beside the site the same
     chapter is read on: the app's page took about **37%** of the window
     and the site's took **55%** of the same screen - "look at the diff
     BRO!!!!".

     Dividing by the device ratio here is what made it small: the page
     was laid out at `target / 1.25` CSS px, so MEDIUM_TARGET_WIDTH's
     1100 became 880 CSS - 1100 device pixels on his panel, measured -
     against roughly 1420 for the same page on the site. Without the
     divide, 1100 is 1100 CSS px (1375 device, 53% of his window), and a
     1325px scan draws at 1325 CSS - which is that scan at its own
     resolution, one image pixel per CSS pixel, exactly what a browser
     showing the file does.

     Nothing is lost on sharpness by this: askForExact still asks the
     proxy for `drawn * DPR` device pixels and Qt still does the one
     resample (server._scaled), so the page is cut for the pixels it
     actually occupies. */
  function pageWidth(width, available, zoom) {
    const css = Math.round(width * zoom);
    return Math.max(1, Math.min(css, available));
  }
  /* **A page's own size, remembered.** Once askForExact swaps in a
     copy resampled to the drawn width, `naturalWidth` is that width -
     so every rule that reads it would be reading its own last answer
     and the page would walk. `_natW/_natH` are the scan's, taken the
     first time it loads and never touched again. */
  function natural(img) {
    if (!img._natW && img.naturalWidth) {
      img._natW = img.naturalWidth;
      img._natH = img.naturalHeight;
    }
    return [img._natW || img.naturalWidth, img._natH || img.naturalHeight];
  }
  function isSpread(img) {
    const [w, h] = natural(img);
    return h > 0 && w / h > 1.2;
  }
  function sizePage(img) {
    const [natW, natH] = natural(img);
    if (!natW) return;
    /* **The shape lands with the width, never a frame behind it.** The
       owner, 6 September 2026: "while I am scrolling in the 3asq
       readings there is a black stutter". Traced frame by frame on
       Kingdom (WAN) 886, which opens on a 2760x1917 spread, entered a
       second time: a cached picture's natural size is known the moment
       `src` is set, so this sized the spread to the column, 2051px, in
       the first frame - while its aspect ratio still came from the
       placeholder until `learn` ran on the load event two frames later.
       The box was 2051x2972 and then 2051x1425; the strip went 32090 ->
       34163 -> 32616px tall inside 50ms, every page below jolted down
       1400px and up 1547px, and the compositor rastered the strip anew
       each time - sampled at the screen's rate, a whole frame of the
       reader's ground under a fast wheel, exactly where he saw it.
       Shaping the box here, from the same natural size, keeps the two
       together. `learn` still sets the same value on load. */
    if (natH && !img.style.aspectRatio) img.style.aspectRatio = natW + ' / ' + natH;
    /* **The chapter's width, but never past this page's own pixels.**
       The owner, 4 September 2026: "in the reading viewer some pages
       load in perfect quality and some in bad quality in 3asq
       readings!!!!"

       `single` is one width for the whole chapter, taken from its first
       ordinary page, so the strip lines up. A 3asq chapter is not cut at
       one width though - measured across his own chapters, 829, 1325 and
       1327 - and every page narrower than `single` was being stretched
       to it: a 800px scan drawn at 1327 CSS is a 1.66x upscale, beside
       neighbours drawn 1:1. That is exactly "some perfect, some bad",
       within one chapter.

       Drawing each page at its own width answered that and cost the
       thing it was protecting. The owner, 4 September 2026: "make the
       small pages bigger, keep them sharp". Measured on his own titles:
       a chapter is not a few odd narrow pages, it is scanned small
       *whole* - One Piece ch906 is 890 to 921 px across all sixteen
       pages against a manga target of 1100, and those sixteen widths
       are all slightly different, so per-page sizing gave the strip a
       ragged edge as well as a small one.

       So the chapter's one width is back, and the sharpness is bought
       where it was actually being lost: server._scaled now enlarges
       with LANCZOS and an unsharp mask instead of handing the job to
       the compositor, measured at 13.53 against 10.18 for the browser's
       own stretch on that page. See askForExact. */
    /* **Each page at its own width now, as the site draws it** (5
       September 2026 - see targetFor). The chapter-wide `single` above
       stretched every narrower page to the first page's width, which on
       a 3asq chapter mixing 829 and 1325 is a 1.6x enlargement of some
       pages beside neighbours drawn 1:1 - the site makes no such
       stretch, and "exactly like the site" is the ask. `single` keeps
       its other job: the size of the box a page occupies before it has
       arrived (--pagew), so the strip does not jump as it fills. */
    /* **A manga spread is drawn at the column's width, whatever the
       scan's.** The owner, 5 September 2026: "make the double pages in
       the Manga fit in width and make sure it works in all resolutions
       monitors! (ONLY IN MANGA, and keep the single pages as is)".

       Measured that night on his Kingdom (WAN), through the app's own
       pages route: ch.886 opens on a 2760x1917 spread and ch.885 holds
       a 1205x880 one beside 1327px singles. Under the site's rule above
       the first took the whole 1991px column of his panel and the second
       took 60% of it - the same kind of page at two sizes, and the
       smaller one drawn at the width of a single page, which is what a
       spread is not. So a spread's target is the column itself, read
       live (availableWidth) so every window and monitor gets its own,
       and zoom still multiplies it; a single page keeps the site's rule
       untouched. Only manga, by the same medium test `paged` uses: a
       manhwa or manhua strip is never a spread. The enlargement is the
       proxy's LANCZOS pass (askForExact), as for any small scan. */
    const spread = fillSpreads && isSpread(img);
    /* **A spread is the column, whatever the zoom.** The owner, 6
       September 2026: "the manga double page still does not fill the
       width!!!!" - after the column rule above had been measured filling
       it here at three window sizes. The zoom is remembered between
       sessions (atomic.reader.zoom), and a reader zoomed out by hand
       drew the spread at column x zoom along with everything else: a
       70% zoom is a double page at 70% of the width. "Fit in width" is
       absolute, so the zoom multiplies single pages only. */
    const [, natH0] = natural(img);
    const want = spread ? availableWidth() : singleWant(natW, natH0);
    const drawn = spread ? Math.max(1, Math.round(availableWidth()))
                         : pageWidth(want, availableWidth(), readerState.zoom);
    img.style.width = drawn + 'px';
    if (spread && Math.abs((img._spreadAt || 0) - drawn) / drawn > 0.02) {
      // Once per real change of size, so his log carries the number.
      img._spreadAt = drawn;
      const [, natH] = natural(img);
      tellHost({ action: 'diag', what: 'reader spread', scan: natW + 'x' + natH,
                 column: Math.round(availableWidth()), drawn: drawn,
                 zoom: Math.round(readerState.zoom * 100) });
    }
    askForExact(img, drawn);        // in image pixels: drawn * DPR
  }

  /* **Ask the server for the page at the size it is drawn, once.**
     The owner, 4 September 2026: "the manga still has no size and
     quality as before in Qt".

     The size is Qt's now (targetFor above), and what was left is who
     does the resampling. Qt decoded each page once at its drawn size
     with `scaledToWidth(..., SmoothTransformation)` and blitted the
     result 1:1; the browser was given the scan at its own resolution
     and a CSS width, so the compositor resampled it on every paint with
     the filter it uses for that - which on line art is what softens the
     inking. server._scaled(exact=1) is Qt's resample, done once and
     cached beside the page.

     In device pixels, because that is what is actually painted: a page
     drawn 1100 CSS px wide on his 1.25 display is 1375 real ones.
     Re-asked only when the drawn size genuinely changes (a zoom, a
     window resize, the sidebar folding), never per paint - `_exactAt`
     is the guard, and a change under 2% is not worth a re-decode. */
  function askForExact(img, drawn) {
    const want = Math.round(drawn * (window.devicePixelRatio || 1));
    if (!want || !img._rawSrc) return;
    /* **A request that will not be made puts the original back.** The
       owner, 4 September 2026: "when I zoom on or out while I am inside
       the reader the quality goes bad!".

       Zooming out asks for fewer pixels than the scan has, so the proxy
       answers with a genuinely smaller file and `img.src` becomes that
       file. Zooming back in past the ceiling below then returns -
       correctly, there is nothing better to ask for - and it used to
       return leaving the *downscaled* copy in place, so the browser was
       enlarging a 600px picture instead of the 921px original. Every
       out-and-back lost resolution for good, which is both of his
       directions in one bug. Restoring the scan costs nothing but the
       assignment: the browser already holds that file. */
    /* **A page whose size is not known yet is not asked for at all.**
       The owner, 4 September 2026: "now the ch pages sometimes has the
       quality and the size issue!!!!!!!!!!!!!!!"

       `natural()` pins the scan's width the first time the picture
       decodes, and sizePage runs before that too - on the placeholder
       box, on a resize, on a zoom. With `natW` still 0 the guard below
       could not fire, so those calls asked the proxy for whatever the
       estimate said, which for a scan narrower than its medium's width
       is an upscale and a JPEG round trip: exactly the softness this
       guard exists to prevent, on whichever pages happened to be sized
       before they arrived. That is the "sometimes".

       Not knowing the width is a reason to wait, not to guess: the load
       calls sizePage again (see the `load` handler on each page), and by
       then `natural()` has an answer. */
    const [natW] = natural(img);
    if (!natW) return;
    /* **An enlargement is asked for again, because the proxy is now
       better at it than the browser.** The owner, 4 September 2026:
       "make the small pages bigger, keep them sharp".

       The pass before this declined every upscale and left the browser
       to stretch the original, on the reasoning that the proxy's
       enlargement plus a JPEG round trip was two resamples where the
       browser does one. The first half was right and the second was
       measured wrong: it is one resample either way (the answer is
       exactly the device pixels the page occupies, so nothing resamples
       it again), and the browser's is a bilinear stretch - the worst of
       the four measured. server._scaled's enlargement is LANCZOS plus
       an unsharp mask and scores 13.53 edge contrast against its 10.18.

       The ceiling is 2.5x the scan. Past that there is nothing left to
       sharpen and the file is only getting heavier - a 200px thumbnail
       blown to a full page is a different problem from a small scan. */
    if (want > natW * 2.5) {
      if (img._exactAt) {
        img._exactAt = 0;
        if (img.getAttribute('src') !== img._rawSrc) img.src = img._rawSrc;
      }
      return;
    }
    /* **A long strip is never asked to be enlarged.** The owner, 5
       September 2026: "the eternal supreme ch 550 is the one that has
       the quality issue!".

       800px is what these sites publish for a strip, not a scan that
       came out small - measured that day, his manhwa and manhua sources
       are 800px on every page, and lavascans' own unsuffixed variant is
       690px, smaller than what it already serves. So there is nothing to
       recover by enlarging, and enlarging costs something real here: a
       strip is 13,000-17,000px tall, so the 1.25x his display asks for
       made every page of ch.550 16,831 to 21,379 pixels tall - past the
       16,384-pixel edge a browser can texture, whereupon it downsamples
       the whole page to fit. That is the softness, and it lands only on
       the strips because a manga page is 1920px tall.

       server._scaled refuses the same enlargement and clamps to the
       edge limit, which is the invariant; this is the round trip that no
       longer has to happen at all. A *reduction* is still asked for
       normally - that is the zoomed-out case, and it is real work. */
    const [, natHeight] = natural(img);
    if (natHeight && natHeight >= natW * 3 && want > natW) {
      if (img._exactAt) {
        img._exactAt = 0;
        if (img.getAttribute('src') !== img._rawSrc) img.src = img._rawSrc;
      }
      return;
    }
    if (img._exactAt && Math.abs(img._exactAt - want) / want < 0.02) return;
    img._exactAt = want;
    const url = img._rawSrc + (img._rawSrc.indexOf('?') >= 0 ? '&' : '?')
              + 'w=' + want + '&exact=1';
    /* **Decoded before it is shown, not merely loaded.** `load` fires
       when the bytes are in; with `decoding = 'async'` on the page, the
       frame that swaps `src` paints nothing until the new file has been
       decoded, and a page is taller than the view. The owner, 6
       September 2026: "while I am scrolling in the 3asq readings there
       is a black stutter". Measured on the source tree with the reader's
       entry flicker already fixed (webview2_host) and its look-ahead at
       LAZY_MARGIN_READER_PX, Kingdom (WAN) 886 entered again and wheeled
       at 25 notches a second, ground frames per run sampled at the
       screen's rate: 1, 2, 0 without this, 0, 1, 0 with it - the one
       left being the reveal frame itself. `decode()` finishes the work
       on the probe first, so the swap paints in the same frame; a file
       that refuses to decode is left alone, the way a failed load was. */
    const probe = new Image();
    probe.decoding = 'async';
    const swap = function () {
      // Only if this is still the size it wants - a zoom mid-fetch
      // makes the answer stale, and the newer request will land.
      if (img._exactAt === want && img.isConnected) img.src = probe.src;
    };
    probe.onload = function () {
      if (typeof probe.decode === 'function') {
        probe.decode().then(swap, function () { /* undecodable: keep what is shown */ });
      } else {
        swap();
      }
    };
    probe.src = url;
  }

  function applyZoom() {
    zoomLabel.textContent = Math.round(readerState.zoom * 100) + '%';
    if (isText) {
      // A text size reads as a size, not a zoom.
      zoomLabel.textContent = Math.round(NOVEL_TEXT_PX * readerState.zoom) + 'px';
      strip.style.fontSize = (NOVEL_TEXT_PX * readerState.zoom).toFixed(1) + 'px';
      return;
    }
    // The estimate box moves with the pages, or a chapter re-sized
    // mid-load steps around whatever has not arrived yet.
    if (single) {
      strip.style.setProperty(
        '--pagew',
        pageWidth(single, availableWidth(), readerState.zoom) + 'px');
    }
    strip.querySelectorAll('img.rpage').forEach(sizePage);
  }
  // Re-sized when the column changes width - the window, full screen,
  // the sidebar fold, and the scrollbar arriving once the chapter is
  // taller than the window. A ResizeObserver on the strip sees all four;
  // a window 'resize' listener sees only the first two.
  if (readerResize) readerResize.disconnect();
  readerResize = new ResizeObserver(function () {
    if (strip.isConnected) applyZoom();
  });
  readerResize.observe(strip);

  function changeZoom(step) {
    readerState.zoom = Math.min(4, Math.max(0.25, readerState.zoom + step));
    try { localStorage.setItem(ZOOM_KEY, String(readerState.zoom)); }
    catch (err) { /* a private window; the zoom still holds this session */ }
    applyZoom();
  }
  /* **The zoom is remembered between sessions.** It survived a chapter
     change already; it did not survive closing the app, so a size he
     had set by hand was gone the next morning and the argument started
     again. Kept in settings beside everything else he sets once.

     **A novel's text size is its own setting.** A manga page zoomed out
     to 70% is a reasonable page and an unreadable paragraph, so text
     keeps a separate remembered size and always starts from it. */
  const ZOOM_KEY = isText ? 'atomic.reader.textzoom' : 'atomic.reader.zoom';
  if (isText) readerState.zoom = 0;
  if (!readerState.zoom) {
    try {
      const kept = parseFloat(localStorage.getItem(ZOOM_KEY));
      readerState.zoom = (kept > 0.2 && kept < 5) ? kept : 1;
    } catch (err) { readerState.zoom = 1; }
  }
  applyZoom();
  /* Ten percent a step everywhere - the bar's buttons, the +/- keys and
     Ctrl+wheel - the owner, 7 September 2026. */
  zoomIn.addEventListener('click', function () { changeZoom(ZOOM_STEP); });
  zoomOut.addEventListener('click', function () { changeZoom(-ZOOM_STEP); });
  zoomLabel.addEventListener('click', function () {
    readerState.zoom = 1;
    try { localStorage.setItem(ZOOM_KEY, '1'); } catch (err) {}
    applyZoom();
  });

  // The chapter's *own* number beside the door, and the series title
  // centred - reader keeps those two apart on purpose, the index in a
  // 507-chapter listing saying nothing the number does not.
  // **The name at the door, the chapter in the middle.** The owner, 1
  // September 2026: "in the upper bar in the reading write the reading
  // name in the place of the ch num up left, and make the ch num in the
  // mid top bar instead of the reading name".
  num.textContent = data.title || '';
  label.textContent = (data.count || 0) + ' pages';
  if (isText) {
    let words = 0;
    data.text.forEach(function (line) { words += line.split(/\s+/).length; });
    label.textContent = words.toLocaleString('en') + ' words';
    zoomLabel.title = 'Text size (0 resets)';
    // A chapter download is page images into a .cbz (helpers/downloads).
    download.style.display = 'none';
  }

  // **The list runs newest first**, so the next chapter is a *lower*
  // index and the previous one a higher. Measured on the owner's
  // Kingdom: index 0 is chapter 886, index 380 is chapter 1. Wired the
  // other way round, Next Chapter walked backwards through the series.
  next.disabled = index <= 0;
  prev.disabled = index >= (data.total || 1) - 1;
  prev.addEventListener('click', function () { openChapter(id, index + 1); });
  next.addEventListener('click', function () { openChapter(id, index - 1); });
  refresh.addEventListener('click', function () { openChapter(id, index); });
  browser.addEventListener('click', function () {
    tellHost({ action: 'browser', id: id, i: index });
  });
  download.addEventListener('click', function () {
    tellHost({ action: 'download', id: id, i: index });
  });

  // The jump list on the floor: changes chapter without leaving the
  // page, which is what _ChapterCombo is and why the top bar's button
  // back to the list is a separate control.
  fetch('/api/chapters?id=' + encodeURIComponent(id))
    .then(function (r) { return r.json(); })
    .then(function (all) {
      const rows = all.items || all.rows || [];
      if (!rows.length) { jump.style.display = 'none'; return; }
      rows.forEach(function (row, i) {
        const opt = el('option', null, row.label || row.title || ('#' + (i + 1)));
        opt.value = String(i);
        if (i === index) opt.selected = true;
        jump.appendChild(opt);
      });
      jump.addEventListener('change', function () {
        openChapter(id, parseInt(jump.value, 10) || 0);
      });
    })
    .catch(function () { jump.style.display = 'none'; });

  // **The Reading block of global_search.SHORTCUTS.** Up/Down, Space,
  // PageUp/PageDown, Home and End are the browser's own and are left
  // alone; these are the rest. Bound to the document because the page is
  // what has focus - the window never sees them (see
  // webview2_host._accelerator).
  if (readerKeys) removeEventListener('keydown', readerKeys);
  readerKeys = function (e) {
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    const k = e.key;
    if (k === 'ArrowRight') { if (!next.disabled) openChapter(id, index - 1); }
    else if (k === 'ArrowLeft') { if (!prev.disabled) openChapter(id, index + 1); }
    else if (k === '+' || k === '=') changeZoom(ZOOM_STEP);
    else if (k === '-' || k === '_') changeZoom(-ZOOM_STEP);
    else if (k === '0') { readerState.zoom = 1; applyZoom(); }
    else if (k === 'r' || k === 'R') openChapter(id, index);
    else if (k === 'f' || k === 'F') tellHost({ action: 'key', key: 'F11' });
    else return;
    e.preventDefault();
  };
  addEventListener('keydown', readerKeys);
  // Ctrl+wheel zooms the pages (the browser's own zoom is off in
  // webview2_host, so the event reaches the page with ctrlKey set).
  if (readerWheel) removeEventListener('wheel', readerWheel);
  readerWheel = function (e) {
    if (!e.ctrlKey) return;
    e.preventDefault();
    tellHost({ action: 'diag', what: 'reader wheel', dy: Math.round(e.deltaY),
               zoom: Math.round(readerState.zoom * 100) });
    if (e.deltaY) changeZoom(e.deltaY < 0 ? ZOOM_STEP : -ZOOM_STEP);
  };
  addEventListener('wheel', readerWheel, { passive: false });

  let measured = false;
  function learn(img) {
    const [natW, natH] = natural(img);
    if (!natW || !natH) return;
    // This page's own shape, always. A double-page spread is twice as
    // wide as a single one, and forcing it into the shared ratio is
    // what squashed it instead of fitting it to the width.
    img.style.aspectRatio = natW + ' / ' + natH;
    // **Never wider than the scan itself, in CSS px.** The strip used
    // to lay every page out at the medium's target width and a narrower
    // scan was stretched up to meet it - the owner's "manga/manhua/
    // manhwa images are blurry". The site's own cap, and the reasoning
    // for it, is on sizePage.
    sizePage(img);
    // **One strip-shaped page anywhere closes the gap for the whole
    // chapter** - reader._on_page_shape, and its asymmetry: being wrong
    // towards 0 costs two printed pages sitting flush, being wrong
    // towards 6 draws a line through artwork cut mid-panel.
    if (natH / natW >= STRIP_ASPECT) {
      strip.classList.remove('paged');
    }
    // **And a spread gets the whole width.** A single manga page is
    // drawn at reader.MEDIUM_TARGET_WIDTH (1100); a two-page spread is
    // about twice as wide, and holding it to the single-page column
    // left it small in the middle of the window instead of filling it.
    // 1.2 rather than exactly 2: scans are trimmed unevenly, and
    // nothing that is merely taller than wide should ever qualify.
    if (natW / natH > 1.2) {
      img.classList.add('spread');
    }
    if (measured) return;
    /* **The first *single* page becomes the estimate for every box
       still unloaded**, so nothing below moves as they come in - and
       the width as well as the shape, which is the half that was
       missing. `--pagew` was reader.MEDIUM_TARGET_WIDTH (manga 1100)
       while the loaded pages drew at the scan's own width (1325 on his
       Kingdom, 1644 on One Piece), so the strip changed width around
       every page that had not arrived yet.

       Never from a spread: Kingdom ch.886 *opens* on one (2760x1917),
       and taking it would give every unloaded box twice the width and
       two-thirds the height of the page that replaces it - the worst
       possible estimate, and the one this chapter would always have
       picked. A chapter that is nothing but spreads keeps the first of
       them rather than no estimate at all. */
    const spread = isSpread(img);
    if (spread && !strip.dataset.est) {
      strip.dataset.est = 'spread';       // a stand-in until a single arrives
      strip.style.setProperty('--ar', natW + ' / ' + natH);
      return;                             // keep looking
    }
    if (spread) return;
    measured = true;
    strip.dataset.est = 'single';
    // The chapter's one width, decided by the first ordinary page the
    // way reader._on_page_width decides it - see targetFor.
    single = targetFor(singleWant(natW, natH), natH, availableWidth());
    /* **The reader says what it decided.** Three rounds of "the sizes
       and the quality are wrong" were argued from words alone, because
       nothing on either side of the conversation carried a number. This
       one line puts the scan's size, the medium's target, the width on
       screen and the pixels asked of the proxy into atomic.log, so the
       next report arrives with its own evidence. */
    tellHost({ action: 'diag', what: 'reader sized',
               medium: data.medium || '', scan: natW + 'x' + natH,
               target: single, dpr: DPR,
               column: Math.round(availableWidth()),
               drawn: pageWidth(single, availableWidth(), readerState.zoom),
               zoom: Math.round(readerState.zoom * 100) });
    strip.style.setProperty('--ar', natW + ' / ' + natH);
    // The same number sizePage will compute, so an unloaded box is
    // already the width of the page that replaces it.
    strip.style.setProperty(
      '--pagew', pageWidth(single, availableWidth(), readerState.zoom) + 'px');
    // Every page already on screen re-measured against it, so the one
    // width applies from the first page rather than the second.
    strip.querySelectorAll('img.rpage').forEach(sizePage);
  }
  /* **The text column.** Paragraphs as the site wrote them, in its
     direction - right to left for the two Arabic sites - with the
     chapter's own name above them, since a novel chapter has no title
     page the way a scanlated one does. textContent only: this is a
     site's text, never markup. */
  if (isText && data.text.length) {
    strip.classList.add('novel');
    strip.dir = data.dir === 'rtl' ? 'rtl' : 'ltr';
    strip.lang = data.dir === 'rtl' ? 'ar' : 'en';
    const column = el('article', 'ntext');
    column.appendChild(el('h1', 'nhead', data.label || ''));
    // The typeface picker, in the bar beside the size - see NOVEL_FONTS.
    const lang = data.dir === 'rtl' ? 'ar' : 'en';
    const fontKey = 'atomic.reader.font.' + lang;
    let face = '';
    try { face = localStorage.getItem(fontKey) || ''; } catch (err) {}
    const fontPick = el('select', 'rjump rfont');
    fontPick.title = 'Font';
    NOVEL_FONTS[lang].forEach(function (pair) {
      const opt = el('option', null, pair[1]);
      opt.value = pair[0];
      if (pair[0]) opt.style.fontFamily = '"' + pair[0] + '"';
      if (pair[0] === face) opt.selected = true;
      fontPick.appendChild(opt);
    });
    function applyFace(name) {
      column.style.fontFamily = name ? '"' + name + '", sans-serif' : '';
    }
    applyFace(face);
    fontPick.addEventListener('change', function () {
      applyFace(fontPick.value);
      try { localStorage.setItem(fontKey, fontPick.value); } catch (err) {}
      fontPick.blur();      // let the bar hide again (.rbar:focus-within)
    });
    right.insertBefore(fontPick, zoomOut);
    zoomOut.title = 'Smaller text (\u2212)';
    zoomIn.title = 'Bigger text (+)';
    data.text.forEach(function (line) {
      column.appendChild(el('p', line === '* * *' ? 'nbreak' : null, line));
    });
    strip.appendChild(column);
    if (data.key) startHighlights(id, data.key, column);
  }

  (data.pages || []).forEach(function (src, i) {
    const img = el('img', 'rpage');
    img.alt = '';
    img.addEventListener('load', function () { learn(img); });
    // A chapter is 20-200 files, so only what is near the viewport is
    // fetched - through lazyArt rather than loading="lazy", which does
    // not work on this page at all (the measurement is above it). That
    // silently left every page past the third unrequested, which is one
    // half of the owner's "some manga images do not load"; the retry
    // below was the other, and could never have covered this one -
    // nothing was asked for, so nothing could fail.
    // The page's own address, kept so it can be re-asked for at the
    // size it is drawn - see askForExact.
    img._rawSrc = src;
    lazyArt(img, src, 0);
    // **One retry before a page is given up on.** These come through
    // the app's own proxy from hosts that rate-limit, and a single
    // refused fetch left a hole in the middle of a chapter - the owner's
    // "some manga images do not load". The global error handler hides an
    // image that fails; this gets in first, once, with a cache-buster so
    // the retry is not served the same refusal from the memory cache.
    // **The window's capture-phase handler has already run by now.**
    // `error` reaches the window's capture listener (top of this file)
    // before this target-phase one, and that listener hides the image
    // and strips its src - so reading the attribute here answered null
    // and the retry never fired (review, 3 September 2026: the hole in
    // the chapter this was written to close was still there). The URL
    // comes from the closure instead; the retry itself removes this
    // listener first, so a second refusal is final.
    img.addEventListener('error', function retry() {
      img.removeEventListener('error', retry);
      setTimeout(function () {
        img.style.display = '';
        img.src = src + (src.indexOf('?') >= 0 ? '&' : '?') + 'retry=1';
      }, 400);
    });
    // `complete` is true for an <img> that has no src at all, and
    // learn() would then set an aspect ratio of "0 / 0" on it.
    if (img.getAttribute('src') && img.complete) learn(img);
    strip.appendChild(img);
  });

  /* **Previous and Next at the end of every chapter** - the owner, 10
     October 2026: "add the Previous btn also as the next in the ch
     bottom also add these in the manga manhua and manhwa". Where the eye
     already is when a chapter runs out; the floor's pair stays for a
     reach to the bottom edge. `ltr` on the row: English words with
     arrows inside an Arabic column had the bidi algorithm put the arrow
     first (photographed). */
  const ending = el('div', 'rendnav');
  ending.dir = 'ltr';
  const prevHere = el('button', 'rbtn', '\u2039  Previous Chapter');
  const nextHere = el('button', 'rbtn go', 'Next Chapter  \u203A');
  prevHere.disabled = prev.disabled;
  nextHere.disabled = next.disabled;
  prevHere.addEventListener('click', function () { openChapter(id, index + 1); });
  nextHere.addEventListener('click', function () { openChapter(id, index - 1); });
  ending.appendChild(prevHere);
  ending.appendChild(nextHere);
  strip.appendChild(ending);

  // **Opening is not reading.** The owner, 5 November 2026: "what happened
  // to making the chapter readed only if the end reached in readings???".
  // Opening moves the title up History and Home and marks nothing; the mark
  // is checkEnd's. A chapter that showed nothing never gets here (noPages).
  if (readerState.key && !noPages) {
    fetch('/api/opened?id=' + encodeURIComponent(id)).catch(function () {});
    startPlace(id, readerState.key, strip, ending, placeAsk);
  }
}

/* **Highlights in a novel's text.** The owner, 18 October 2026: "make
   the user select the text then right click then Highlight, then the
   text will be highlighted until the user select it again then right
   click then unhighlight it". A right click over a selection in the
   column opens a small menu - Highlight when any of the selection is
   not highlighted yet, Unhighlight when any of it is - and a right click
   on a highlight with nothing selected offers Unhighlight for that one.

   A selection is sent as character ranges inside each paragraph it
   touches ("p:start-end", web/backend.set_novel_highlight), measured
   off the paragraph's text so the marks drawn into it change nothing;
   the server merges or cuts and answers with the chapter's ranges, and
   those are what gets drawn. The spans are taken at the right click,
   not at the menu press: pressing a button can move the selection. */
let novelMarks = null;

function startHighlights(id, key, column) {
  const nm = { id: id, key: key, column: column, ranges: {} };
  novelMarks = nm;
  column.addEventListener('contextmenu', function (e) { highlightMenu(e, nm); });
  fetch('/api/highlights?id=' + encodeURIComponent(id) +
        '&key=' + encodeURIComponent(key))
    .then(function (r) { return r.json(); })
    .then(function (answer) {
      if (nm !== novelMarks) return;
      nm.ranges = (answer && answer.ranges) || {};
      drawHighlights(nm);
    })
    .catch(function () {});
}

function novelParagraphs(nm) {
  return nm.column.getElementsByTagName('p');
}

/* Each touched paragraph is rebuilt from its own text: plain text nodes
   and <mark class="nhl"> runs, textContent only - a site's text is never
   markup. Only paragraphs whose ranges changed are touched. */
function drawHighlights(nm, only) {
  const ps = novelParagraphs(nm);
  for (let i = 0; i < ps.length; i++) {
    if (only && !only.has(i)) continue;
    const p = ps[i];
    const ranges = nm.ranges[String(i)] || [];
    if (!ranges.length && !p.querySelector('mark.nhl')) continue;
    const text = p.textContent;
    p.textContent = '';
    let at = 0;
    ranges.forEach(function (r) {
      const s = Math.max(at, Math.min(text.length, r[0]));
      const e = Math.min(text.length, r[1]);
      if (e <= s) return;
      if (s > at) p.appendChild(document.createTextNode(text.slice(at, s)));
      const mark = document.createElement('mark');
      mark.className = 'nhl';
      mark.dataset.p = String(i);
      mark.dataset.s = String(s);
      mark.dataset.e = String(e);
      mark.textContent = text.slice(s, e);
      p.appendChild(mark);
      at = e;
    });
    if (at < text.length) p.appendChild(document.createTextNode(text.slice(at)));
  }
}

function textOffsetIn(p, node, offset) {
  const r = document.createRange();
  r.setStart(p, 0);
  r.setEnd(node, offset);
  return r.toString().length;
}

function selectionSpans(nm) {
  const sel = getSelection();
  if (!sel || sel.isCollapsed || !sel.rangeCount) return [];
  const range = sel.getRangeAt(0);
  const ps = novelParagraphs(nm);
  const spans = [];
  for (let i = 0; i < ps.length; i++) {
    const p = ps[i];
    if (!range.intersectsNode(p)) continue;
    const s = p.contains(range.startContainer)
      ? textOffsetIn(p, range.startContainer, range.startOffset) : 0;
    const e = p.contains(range.endContainer)
      ? textOffsetIn(p, range.endContainer, range.endOffset) : p.textContent.length;
    if (e > s) spans.push([i, s, e]);
  }
  return spans;
}

// How much of [s, e) the paragraph's ranges already cover, in characters.
function coveredBy(ranges, s, e) {
  let n = 0;
  (ranges || []).forEach(function (r) {
    n += Math.max(0, Math.min(e, r[1]) - Math.max(s, r[0]));
  });
  return n;
}

function highlightMenu(e, nm) {
  let spans = selectionSpans(nm);
  if (!spans.length) {
    const mark = e.target.closest && e.target.closest('mark.nhl');
    if (!mark) return;
    spans = [[+mark.dataset.p, +mark.dataset.s, +mark.dataset.e]];
  }
  let total = 0, covered = 0;
  spans.forEach(function (sp) {
    total += sp[2] - sp[1];
    covered += coveredBy(nm.ranges[String(sp[0])], sp[1], sp[2]);
  });
  e.preventDefault();
  closeHighlightMenu();
  const menu = el('div', 'histmenu');
  const add = function (label, on) {
    const b = el('button', 'hlitem', label);
    b.addEventListener('pointerdown', function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      closeHighlightMenu();
      setHighlight(nm, spans, on);
    });
    menu.appendChild(b);
  };
  if (covered < total) add('Highlight', true);
  if (covered > 0) add('Unhighlight', false);
  document.body.appendChild(menu);
  const box = menu.getBoundingClientRect();
  menu.style.left = Math.max(8, Math.min(e.clientX, innerWidth - box.width - 8)) + 'px';
  menu.style.top = Math.max(8, Math.min(e.clientY, innerHeight - box.height - 8)) + 'px';
  window._hlMenu = menu;
  const away = function (ev) {
    if (ev && ev.target && menu.contains(ev.target)) return;
    closeHighlightMenu();
  };
  window._hlAway = away;
  setTimeout(function () {
    addEventListener('pointerdown', away, true);
    addEventListener('wheel', away, true);
    page.addEventListener('scroll', away, { passive: true });
  }, 0);
}

function closeHighlightMenu() {
  if (window._hlMenu) { window._hlMenu.remove(); window._hlMenu = null; }
  const away = window._hlAway;
  if (away) {
    removeEventListener('pointerdown', away, true);
    removeEventListener('wheel', away, true);
    page.removeEventListener('scroll', away);
    window._hlAway = null;
  }
}

function setHighlight(nm, spans, on) {
  const touched = new Set(spans.map(function (sp) { return sp[0]; }));
  const sel = getSelection();
  if (sel) sel.removeAllRanges();
  fetch('/api/highlight?id=' + encodeURIComponent(nm.id) +
        '&key=' + encodeURIComponent(nm.key) +
        '&on=' + (on ? '1' : '0') + '&spans=' +
        encodeURIComponent(spans.map(function (sp) {
          return sp[0] + ':' + sp[1] + '-' + sp[2];
        }).join(',')))
    .then(function (r) { return r.json(); })
    .then(function (answer) {
      if (nm !== novelMarks) return;
      nm.ranges = (answer && answer.ranges) || {};
      drawHighlights(nm, touched);
    })
    .catch(function () {});
}

/* **Where reading stopped, kept and given back.** The owner, 18 October
   2026: "when I continue reading make sure it takes me to the exact
   place I stopped in the ch not the next one! and if I finished the ch
   make sure that it takes me to the next ch".

   The place is the strip child at the top of the view (a page, or a
   paragraph of a novel), how far down it the view starts, and whether
   the chapter's end - the Previous/Next row - has come on screen, which
   is also what marks it read (checkEnd). A
   child and a fraction rather than a scrollTop, because pages above it
   load at their own pace and a pixel offset taken now names a different
   page once they have; the fraction is re-applied against the child's
   real box until the pictures settle. Written 400ms after scrolling
   stops (web/backend.save_reading_place, no redraw), and `done` sticks
   for this open once reached. Continue then reopens the chapter at this
   spot, or the next one when `done` (web_pages._place_index). */
let readerPlace = null;
const PLACE_SAVE_MS = 400;
// How long a restore keeps re-applying itself while the pages above the
// spot load; any wheel, key, press or touch of his ends it at once.
const PLACE_RESTORE_MS = 8000;

function stopPlace() {
  if (!readerPlace) return;
  clearTimeout(readerPlace.timer);
  readerPlace.restoring = false;
  readerPlace = null;
}

function placeTopOf(node, base) {
  return node.getBoundingClientRect().top - base + page.scrollTop;
}

function placeNow(rp) {
  const kids = rp.strip.children;
  if (!kids.length) return null;
  const base = page.getBoundingClientRect().top;
  const top = page.scrollTop;
  // The strip runs top to bottom, so the child at the view's top is
  // found by bisection - a few rect reads, not one per page.
  let lo = 0, hi = kids.length - 1, at = 0;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (placeTopOf(kids[mid], base) <= top + 1) { at = mid; lo = mid + 1; }
    else hi = mid - 1;
  }
  const kid = kids[at];
  const height = kid.getBoundingClientRect().height || 1;
  const frac = Math.min(1, Math.max(0, (top - placeTopOf(kid, base)) / height));
  return { page: at, frac: frac };
}

// A page has settled once it decoded, or failed: the window's error handler
// hides a failed picture and strips its src, and one dead page must not stop
// a chapter from ever finishing.
function pageSettled(img) {
  return img.naturalWidth > 0 || img.style.display === 'none';
}

function checkEnd(rp) {
  if (rp !== readerPlace || rp.done || rp.restoring || !rp.ready) return;
  const imgs = rp.strip.getElementsByClassName('rpage');
  // Before pictures arrive every box is a guess, and on a short guess the
  // end row is on screen the moment the chapter opens. So the last page must
  // be in; and when he has not scrolled at all, every page must be, which
  // leaves only a chapter that truly fits on one screen.
  if (imgs.length) {
    if (!pageSettled(imgs[imgs.length - 1])) return;
    if (!rp.scrolled) {
      for (let i = 0; i < imgs.length; i++) {
        if (!pageSettled(imgs[i])) return;
      }
    }
  }
  if (rp.ending.getBoundingClientRect().top >= page.clientHeight) return;
  rp.done = true;
  // keepalive: Next on the end row is pressed the moment this is true, and
  // it takes the page with it.
  fetch('/api/mark?id=' + encodeURIComponent(rp.id) +
        '&key=' + encodeURIComponent(rp.key), { keepalive: true })
    .catch(function () {});
  tellHost({ action: 'diag', what: 'reader end reached', key: rp.key,
             scrolled: rp.scrolled ? 1 : 0, pages: imgs.length });
  savePlace(rp);
}

function savePlace(rp) {
  if (rp !== readerPlace || rp.restoring || !rp.ready) return;
  const now = placeNow(rp);
  if (!now) return;
  fetch('/api/place_set?id=' + encodeURIComponent(rp.id) +
        '&key=' + encodeURIComponent(rp.key) +
        '&page=' + now.page + '&frac=' + now.frac.toFixed(4) +
        '&done=' + (rp.done ? '1' : '0'), { keepalive: true })
    .catch(function () {});
}

function startPlace(id, key, strip, ending, placeAsk) {
  const rp = { id: id, key: key, strip: strip, ending: ending,
               done: false, restoring: false, timer: 0,
               ready: false, scrolled: false };
  readerPlace = rp;
  // Capture, because `load` does not bubble: the end row can already be on
  // screen when the last page arrives.
  strip.addEventListener('load', function () { checkEnd(rp); }, true);
  placeAsk.then(function (place) {
    if (rp !== readerPlace) return;           // another chapter since
    rp.ready = true;      // nothing is written over the place before it is read
    place = place || {};
    const resume = place.key === key && !place.done
      && ((place.page | 0) > 0 || (+place.frac || 0) > 0);
    if (!resume) { savePlace(rp); checkEnd(rp); return; }   // this chapter, from its top
    restorePlace(rp, place.page | 0, +place.frac || 0);
  });
}

function restorePlace(rp, index, frac) {
  rp.restoring = true;
  const started = performance.now();
  let stopped = false;
  const stop = function () {
    if (stopped) return;
    stopped = true;
    rp.restoring = false;
    ['wheel', 'keydown', 'pointerdown', 'touchstart'].forEach(function (name) {
      removeEventListener(name, stop, true);
    });
    tellHost({ action: 'diag', what: 'reader place restored', page: index,
               frac: frac.toFixed(3), top: Math.round(page.scrollTop),
               ms: Math.round(performance.now() - started) });
  };
  ['wheel', 'keydown', 'pointerdown', 'touchstart'].forEach(function (name) {
    addEventListener(name, stop, true);
  });
  const step = function () {
    if (rp !== readerPlace || !rp.restoring) return;
    const kid = rp.strip.children[Math.min(index, rp.strip.children.length - 1)];
    if (kid) {
      const base = page.getBoundingClientRect().top;
      const want = placeTopOf(kid, base) + frac * kid.getBoundingClientRect().height;
      if (Math.abs(page.scrollTop - want) > 1) page.scrollTop = want;
    }
    if (performance.now() - started < PLACE_RESTORE_MS) requestAnimationFrame(step);
    else stop();
  };
  requestAnimationFrame(step);
}

page.addEventListener('scroll', function () {
  const rp = readerPlace;
  if (!rp || rp.restoring || !rp.ready) return;
  rp.scrolled = true;
  // Here and not in the 400ms save: leaving inside that pause cancels the
  // save, and a chapter read to its last line would stay unread.
  checkEnd(rp);
  clearTimeout(rp.timer);
  rp.timer = setTimeout(function () { savePlace(rp); }, PLACE_SAVE_MS);
}, { passive: true });

/* ---- routing ------------------------------------------------------ */
let token = 0;

async function go(route, opts) {
  // currentRoute is a *function* (see the bottom of this file). Compared
  // as a value it never equals a string, so this reset ran on every
  // go() - the shelf sort and Select were undone before shelfInto drew
  // them - and the Downloads poll and the Movies wheel below never ran
  // at all. Found by review, 3 September 2026.
  if (route !== currentRoute() && ['games', 'apps', 'websites', 'comicsites'].indexOf(route) >= 0) {
    // A shelf remembers its sort and its picks only while it is the page
    // being looked at - the Qt pages rebuild from scratch on every visit
    // and keep no state either (.claude/rules/ui.md).
    // `sort: ''` takes the one the server saved for this shelf
    // (shelfInto) - see app_settings.get_shelf_sort.
    shelfState = { sort: '', selecting: false, picked: new Set() };
    savedState = { selecting: false, picked: new Set() };
  }
  const mine = ++token;
  routeAt = performance.now();
  // A filter belongs to the page it was typed on - see filterInto.
  if (route.split('&')[0] !== currentRoute().split('&')[0]) resetFilter();
  // Every picture the last render was waiting on died with it.
  resetLazy();
  location.hash = route;
  // read/<id>/<index> is the reader. It draws itself rather than going
  // through the sections path below. `chapters/<id>` used to be a route
  // too - a whole chapter-list page - and was removed on 4 September
  // 2026 at the owner's word ("REMOVE IT ENTIRELY AND REMOVE ITS
  // PAGE"): the details page already lists every chapter with its read
  // ticks, and the reader's own dropdown changes chapter in place.
  const bits = route.split('/');
  if (bits[0] === 'read') {
    openChapter(decodeURIComponent(bits[1] || ''),
                parseInt(bits[2] || '0', 10));
    return;
  }
  if (bits[0] === 'search') {
    // Drawn before the answer arrives: four site searches take seconds
    // and an empty window for that long reads as nothing happening.
    const term = decodeURIComponent(bits.slice(1).join('/') || '');
    page.innerHTML = '';
    const head = el('header');
    head.appendChild(el('h1', null, 'Search'));
    head.appendChild(el('p', null, 'searching for “' + term + '”…'));
    page.appendChild(head);
    try {
      const found = await (await fetch('/api/search?q=' +
        encodeURIComponent(term))).json();
      if (mine !== token) return;
      beginDraw(route, opts && opts.quiet);
      page.innerHTML = '';
      const done = el('header');
      done.appendChild(el('h1', null, 'Search'));
      done.appendChild(el('p', null, found.note || ''));
      page.appendChild(done);
      sectionsInto(page, found.sections || []);
      if (found.pending) pullSearch(term, mine, done.querySelector('p'));
    } catch (err) {
      page.appendChild(el('div', 'empty', 'the search could not finish'));
    }
    return;
  }
  /* **The page keeps its current cards until the new ones are built.**
     The owner, 16 September 2026: "when I open an app, website or a game
     from the main page, all cards and items in the page blink (stutter)".

     go() used to blank the page here, *before* awaiting the fetch, so an
     empty frame painted for the length of that await (~50ms on Home). A
     launch stamps last_used/last_played (link_grid._stamp_used,
     game_launch._stamp_played), the 150ms file watch turns that into a
     redraw of Home (web_pages._check_covered -> {redraw:1}), and every
     launch therefore flashed the whole page white before it drew again.

     So the blank now waits until *after* the fetch, at the swap below -
     the old content stays on screen the whole time and is replaced in
     one synchronous task, with no empty frame between. The two routes
     that draw a door before their (slow) fetch are the exception: they
     are drawn into web_reader's shell, which has no cards to lose, and
     rule 7 wants their Back button up at once. search returned above.
     resetLazy already ran; the swap re-observes the new pictures. */
  const early = route.split('&')[0].split('?')[0];
  const drawEarly = (early === 'genre' || early === 'cast');
  if (drawEarly) {
    page.scrollTop = 0;
    page.innerHTML = '';
    page._genreBox = null;
    const head = el('header', 'gridhead');
    const door = el('button', 'pback', '');
    door.title = 'Back (Esc)';
    door.addEventListener('click', function () {
      tellHost({ action: 'close' });
    });
    head.appendChild(door);
    head.appendChild(el('p', 'pwait', 'looking...'));
    page.appendChild(head);
  }

  let data;
  try {
    const sided = ['saved', 'history', 'schedule'].indexOf(route) >= 0;
    data = await (await fetch('/api/' + route +
                              (sided ? '?tab=' + sideTab : '') +
                              (route === 'saved' && savedSub[sideTab]
                                ? '&sub=' + encodeURIComponent(savedSub[sideTab]) : ''))).json();
  } catch (err) {
    page.appendChild(el('div', 'empty', 'could not load'));
    return;
  }
  if (mine !== token) return;              // a later click won
  beginDraw(route, opts && opts.quiet);

  // The swap. For every route but the draw-early two, the page still
  // shows the old cards at this point - clear and refill happen in one
  // task from here down (the render below is synchronous; the only
  // awaits after this are background pulls), so no empty frame paints.
  const heroes = data.heroes || (data.hero ? [data.hero] : []);
  /* **An unchanged banner is not rebuilt.** The same report as keepArt:
     a new carousel starts on its first slide, fetches its art again and
     replays its drift, which is the banner half of "the cards and banner
     flickers". When a quiet redraw brings the very same banner, the
     drawn one stays where it is - not even detached, since putting a
     node back restarts its CSS animations - and the rest of the page is
     rebuilt after it. It also stops each redraw leaving the old
     carousel's slide timer running on a detached box. */
  // Compared without its countdown words: `meta` carries "Countdown: 11d
  // 3h 30m", which changes every minute and so never matched (measured
  // on the first build of this - the banner still went back to 01 / 06),
  // and the drawn banner already rewrites them itself (tickCountdowns).
  const heroKey = heroes.length ? JSON.stringify(heroes, function (_k, v) {
    return typeof v === 'string' ? v.replace(/Countdown: [^·\n]*/g, '') : v;
  }) : '';
  let keptHero = null;
  if (opts && opts.quiet && heroKey && page._heroKey === heroKey) {
    const first = page.firstElementChild;
    if (first && first.classList.contains('herobox')) keptHero = first;
  }
  if (opts && opts.quiet) keepArt();
  if (!drawEarly) {
    page.scrollTop = 0;
    if (keptHero) {
      while (keptHero.nextSibling) page.removeChild(keptHero.nextSibling);
    } else {
      page.innerHTML = '';
    }
    // The tick list is a child that was just removed; the reference to
    // it is not, and a page without a filter would otherwise keep
    // writing into the last page's box.
    page._genreBox = null;
  }
  page._heroKey = heroKey;

  if (heroes.length && !keptHero) page.appendChild(heroCarousel(heroes));
  // The shelves and the queue draw their own title, in their own
  // header with the buttons opposite it - this generic one would print
  // the word a second time above it (it did, in the first screenshot).
  const ownsHeader = data.kind === 'shelf' || data.kind === 'downloads'
                     || data.kind === 'collection' || !!data.tabs;
  if (!ownsHeader && (data.note || data.title || data.error)) {
    // The medium name and the note under it - the two lines the Qt page
    // opens with, where the name is the panel heading its own chrome
    // drew and the note is _category_note. Both small and dim: when the
    // name was set large the two "sat stacked" and the owner sent a
    // screenshot of it (tracker's own note, 22 August 2026).
    // Reuse the door drawn before the fetch, if there is one, so the
    // button does not jump as the rows arrive - see the note above.
    const early_head = page.querySelector('header.gridhead');
    const head = early_head || el('header',
                                  (data.kind === 'grid' || data.kind === 'collections') ? 'gridhead' : null);
    if (early_head) {
      const wait = early_head.querySelector('.pwait');
      if (wait) wait.remove();
    }
    /* **A door out of the genre and cast pages.** The owner, 3
       September 2026: "in the same genere/ cast pages there is no back
       button, add it".

       These two routes are the only ones drawn inside web_reader's
       shell, which takes `immersive_host` - the whole window, the app's
       own title bar included - so there was no Back anywhere on screen
       and Escape was the only way back. The same shell already carries
       `{action:'close'}` for the reader's own chevron, so the button is
       that message and the Qt side needs nothing new.

       The glyph is the reader's own: U+E76B, ChevronLeft out of Segoe
       Fluent Icons, the same codepoint openChapter's back button uses,
       so the two doors look like one control in two places. */
    if (data.back && !head.querySelector('.pback')) {
      const door = el('button', 'pback', '');
      door.title = 'Back (Esc)';
      door.addEventListener('click', function () {
        tellHost({ action: 'close' });
      });
      head.appendChild(door);
    }
    /* **The person at the head of their own page.** His ask, 12
       September 2026: "in the cast page, I want you to add the actor
       image on top mid". Round, like every other face the app draws
       (app.css .strip.faces): a 2:3 TMDB portrait reads as a face when
       it is a circle and as a poster of a person when it is not. The
       name and the count centre under it, which is what `withface`
       does - the genre page, which shares this header and has no
       picture, is left exactly as it was.

       Only when the server had one (server._cast -> people.portrait):
       a name TMDB has no picture of keeps the plain heading rather than
       getting a grey hole where a face should be. `width`/`height` are
       set on the element as well as in the CSS so the rows below do not
       move when it decodes. */
    if (data.face && !head.querySelector('.pface')) {
      head.classList.add('withface');
      const face = el('img', 'pface');
      face.width = 132; face.height = 132;
      face.alt = '';
      face.src = data.face;
      head.appendChild(face);
    }
    if (data.title) head.appendChild(el('p', 'ptitle', data.title));
    /* **Anime / Series / Movies on a genre or a cast page.** The owner,
       3 September 2026. The kind is on every row already, so a tab is a
       re-fetch of the same route with `tab=` rather than a different
       source - which keeps the scroll-for-more cursor honest, because
       `browse` carries the tab too (server._more_browse). */
    if ((data.browsetabs || []).length) {
      const tabs = el('div', 'btabs');
      data.browsetabs.forEach(function (t) {
        const pill = el('button',
                        'pill2' + (t.key === data.browsetab ? ' on' : ''),
                        t.label);
        pill.addEventListener('click', function () {
          const base = route.split('&tab=')[0];
          go(base + '&tab=' + encodeURIComponent(t.key));
        });
        tabs.appendChild(pill);
      });
      head.appendChild(tabs);
    }
    /* **No "Most watched" under a medium's name.** The owner, 21
       September 2026: "remove this label from all read and watch pages
       under the page name like (Anime, Manga, etc...)". A medium page is
       one whose `browse` is the medium itself (a genre or cast page's is
       "genre:..." / "cast:...", and keeps its line). Classed `pnote` so
       liveBrowse can only ever touch the note: it wrote `header p`, the
       first paragraph - the page's name - which is how Manhwa read "Most
       followed manhwa" twice. */
    const mediumPage = !!data.browse && String(data.browse).indexOf(':') < 0;
    // An empty, finished cast or genre tab says its note in the middle of
    // the page instead (gridSettledEmpty), not twice.
    if (data.note && !mediumPage && !gridSettledEmpty(data))
      head.appendChild(el('p', 'pnote', data.note));
    // A route that raised answers {error} now (server.do_GET) - said
    // here rather than drawn as an empty page.
    if (data.error) head.appendChild(el('p', 'empty', data.error));
    // Movies | Collections, centred on the heading's line (app.css .mtabs).
    if ((data.movietabs || []).length && !head.querySelector('.mtabs')) {
      head.classList.add('withtabs');
      head.appendChild(movieTabs(data));
    }
    if (!head.isConnected) page.appendChild(head);
  }
  if (downloadsTimer) { clearInterval(downloadsTimer); downloadsTimer = null; }
  // The last grid's load-more listener goes with the grid.
  if (page._morePull) { page.removeEventListener('scroll', page._morePull); page._morePull = null; }

  if (data.tabs) tabsInto(page, data, route);
  if (data.kind === 'more') {
    moreInto(page, data);
    sayRender(route, performance.now() - routeAt,
              (data.sheettabs || []).reduce(function (n, t) { return n + (t.rows || []).length; }, 0));
    pullMore(route, mine, !!data.pending);
    return;
  }
  if (data.kind === 'collections' || data.kind === 'collection') {
    if (data.kind === 'collections') collectionsInto(page, data);
    else collectionInto(page, data);
    sayRender(route, performance.now() - routeAt,
              (data.rows || data.films || []).length);
    return;
  }
  if (data.kind === 'history') {
    historyInto(page, data);
    return;
  }
  if (data.kind === 'schedule') {
    scheduleInto(page, data);
    return;
  }
  if (data.kind === 'shelf') {
    shelfInto(page, data);
    return;
  }
  if (data.cardstyle === 'status') {
    // Saved: the library, grouped by status - so the ticks are the
    // statuses on the page, which is what the Qt filter menu offered
    // (tracker._build_filter_menu reads _page_statuses()).
    /* **Every status the side has, not only the ones in use.** The
       owner, 4 September 2026: "re-add like the Qt the other than
       Watching / Reading like on hold and so on in the saved!". This
       read the statuses off the section headings, so a library that is
       all Watching offered one pill - and On Hold, Dropped, Completed
       and Plan to Watch could not be reached from the page at all. The
       server sends the whole list now (server.SAVED_STATUSES, which is
       tracker's own); the headings are still the fallback for a status
       an older answer does not name. */
    const seen = (data.statuses || []).slice();
    (data.sections || []).forEach(function (sec) {
      const status = String(sec.title || '').split('·')[0].trim()
        .replace(/\s*\(\d+\)\s*$/, '');
      if (status && seen.indexOf(status) < 0) seen.push(status);
    });
    filterInto(page, data, [{key: 'all', label: 'All'}].concat(
      seen.map(function (t) { return {key: t.toLowerCase(), label: t}; })));
    savedSelectInto(page, data);
  }
  if (data.kind === 'downloads') {
    downloadsInto(page, data);
    /* **Asked again every second, redrawn only when something changed.**
       The owner, 4 September 2026: "the Downloads page stutters even
       when I am not moving."

       This used to call `go('downloads')` on the timer, and go() empties
       the page and builds it again from nothing - so the whole document
       was torn down and re-created once a second whether or not a single
       byte had moved. That is the stutter, and it is why it happened
       with the page sitting still.

       A download has no event to listen to, so the polling stays (the Qt
       page's own QTimer does the same); what changes is that the answer
       is *patched* into the rows that are already there, the way
       progressInto patches a card's number. A job list that has not
       moved touches nothing at all, and a running one writes one string
       and one width per row. Only a change in *which* jobs exist rebuilds
       the page. */
    downloadsTimer = setInterval(function () {
      if (currentRoute() !== 'downloads' || mine !== token) return;
      fetch('/api/downloads')
        .then(function (r) { return r.json(); })
        .then(function (fresh) {
          if (currentRoute() !== 'downloads' || mine !== token) return;
          downloadsPatch(fresh);
        })
        .catch(function () { /* one dropped poll changes nothing */ });
    }, 1000);
    return;
  }
  if (data.kind === 'grid') {
    // The six Watch/Read catalogues, and the genre and cast pages -
    // every page whose rows are titles the library may or may not hold.
    filterInto(page, data, [{key: 'all', label: 'All'},
                            {key: 'saved', label: 'Saved'},
                            {key: 'unsaved', label: 'Not saved'}]);
    const grid = el('div', 'grid');
    (data.rows || []).forEach(function (row) { grid.appendChild(gridCard(row)); });
    page.appendChild(grid);
    if (!(data.rows || []).length) {
      // Centred - the owner, 6 September 2026, with a picture of it at
      // the left edge of an empty Manhwa page: "make the looking around
      // in the mid, not left!" (app.css .empty.looking).
      //
      // **"Looking around" only while something is.** The owner, 19
      // October 2026, with a picture of Tom Holland's Anime tab reading
      // "nothing under this name" under the tabs and "Looking around..."
      // in the middle for ever: a cast tab has every row it will get in
      // this answer, and a genre tab says when it is still walking
      // (`pending`). Finished and empty, the note takes the middle.
      page.appendChild(el('div', 'empty looking', gridSettledEmpty(data)
        ? (data.note || 'Nothing here.') : 'Looking around...'));
    }
    sayRender(route, performance.now() - routeAt, (data.rows || []).length);
    // The ticks are built from the cards, so they can only be built once
    // the cards exist - filterInto runs before the grid is appended.
    refreshGenres(page);
    applySort(page);
    applyFilter(page);
    liveBrowse(data, page, grid, token);
    moreOnScroll(data, page, grid, token);
    return;
  }

  if (data.kind === 'saved') {
    savedListInto(page, data);
    applyFilter(page);
    sayRender(route, performance.now() - routeAt, (data.rows || []).length);
    return;
  }

  page.dataset.cardstyle = data.cardstyle || '';
  sectionsInto(page, data.sections || []);
  refreshGenres(page);
  applyFilter(page);
  if (!(data.sections || []).some(function (s) { return s.rows.length; })) {
    page.appendChild(el('div', 'empty looking',
                        data.pending ? 'Looking around...'
                        : (early === 'related' ? 'Nothing to suggest for this one yet.'
                                            : 'Nothing here yet.')));
  }
  sayRender(route, performance.now() - routeAt,
            (data.sections || []).reduce(function (n, s) {
              return n + (s.rows || []).length; }, 0));
  if (data.pending && early === 'discover') pullDiscover(page, mine, data);
}

/* ---- the sheet under a title's page (9 December 2026) -------------
   windows/details._MoreSheet holds this document in a web view that
   slides up over the details page when he scrolls down past it - the
   owner: "when I scroll down on any read or watch, it shows its
   collection (if there is any), and show related and suggestions ...
   just like Youtube!". The page is server._more_like's rows; these are
   the three things only the sheet needs. */
/* The sheet's own document: it opens on `#related?...` and keeps the look
   whatever it navigates to inside (a collection's page). Its ground is the
   title page's own backdrop, pictured by the host (details._MoreSheet
   pushes `ground`), so the sheet reads as the page itself going on, not a
   panel laid over it - the owner, 9 December 2026: "make it transparent,
   and do not make it comes from bottom to top, make it like Netflix". The
   host says `sheet: in/out`; the veil and the rows move on that. */
const SHEET_DOC = location.hash.indexOf('#related?') === 0;
if (SHEET_DOC) {
  document.documentElement.classList.add('sheetdoc');
  // Listening now (hostMessage is wired above): the host holds a scroll
  // asked for before this point instead of losing its hand-off.
  tellHost({ action: 'sheet', go: 'loaded' });
}

/* **The scroll is one page moving, run here.** The owner, 9 December
   2026: "make it smooth scrolling like I am really going down not the page
   is coming up (add an animation of the original page going up and the new
   page coming from down)". Two layers in lockstep - a picture of the title
   page (`#sheetunder`, which the host takes and sends as `under`) going up
   by a screen while this page comes up by a screen - on one curve and one
   duration, so they move as a single page; Chromium runs both on its
   compositor at the panel's refresh. The host shows this view only once
   the picture is decoded and in place (`ready`), so the swap is the same
   pixels; on the way back it takes the view away only once the picture is
   home again (`gone`). The durations here are app.css's. */
const SHEET_IN_MS = 720;
const SHEET_BACK_MS = 560;
let sheetGoneTimer = 0;

function sheetQuiet(root, fn) {
  root.classList.add('sheetquiet');
  fn();
  void root.offsetWidth;
  root.classList.remove('sheetquiet');
}

function sheetUnder() {
  let layer = document.getElementById('sheetunder');
  if (!layer) {
    layer = el('div');
    layer.id = 'sheetunder';
    document.body.appendChild(layer);
  }
  return layer;
}

function sheetFrames(dir, ms) {
  let frames = 0;
  const began = performance.now();
  (function step() {
    frames += 1;
    if (performance.now() - began < ms) requestAnimationFrame(step);
    else tellHost({ action: 'diag', what: 'sheet move', dir: dir, frames: frames,
                    ms: Math.round(performance.now() - began) });
  })();
}

function sheetSay(m) {
  const root = document.documentElement;
  if (m.ground) root.style.setProperty('--sheetground', 'url("' + m.ground + '")');
  if (m.sheet === 'prep') {
    clearTimeout(sheetGoneTimer);
    sheetQuiet(root, function () { root.classList.remove('sheetin'); });
    const layer = sheetUnder();
    const picture = new Image();
    picture.src = m.under;
    const ready = function () {
      layer.style.backgroundImage = 'url("' + m.under + '")';
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { tellHost({ action: 'sheet', go: 'ready' }); });
      });
    };
    (picture.decode ? picture.decode() : Promise.resolve()).then(ready, ready);
  }
  if (m.sheet === 'in') {
    if (m.instant) {
      sheetQuiet(root, function () { root.classList.add('sheetin'); });
    } else {
      root.classList.add('sheetin');
      sheetFrames('in', SHEET_IN_MS);
    }
  }
  if (m.sheet === 'out') {
    root.classList.remove('sheetin');
    sheetFrames('out', SHEET_BACK_MS);
    clearTimeout(sheetGoneTimer);
    sheetGoneTimer = setTimeout(function () {
      tellHost({ action: 'sheet', go: 'gone' });
    }, SHEET_BACK_MS + 40);
  }
  if (m.sheet === 'reset') {
    clearTimeout(sheetGoneTimer);
    sheetQuiet(root, function () { root.classList.remove('sheetin'); });
  }
}

/* The sheet's page: the grip, the two tabs centred at the top (the Movies
   page's own pills), the collection's one card when the title is in one,
   and the active tab as the catalogue's grid of cards. The tab is kept
   across the quiet redraws pullMore makes while TMDB is answering. */
let moreTab = '';
let moreTabPicked = false;      // he chose one: keep it through the redraws
function moreInto(parent, data) {
  sheetHead(parent);
  const tabs = (data.sheettabs || []).filter(function (t) {
    return (t.rows || []).length || data.pending;
  });
  const hasRows = function (key) {
    return tabs.some(function (t) { return t.key === key && (t.rows || []).length; });
  };
  // More Like This leads whenever it has cards - it can land a second after
  // the first draw (TMDB), and must not be left behind the other tab then.
  if (!moreTabPicked || !hasRows(moreTab)) {
    const first = tabs.filter(function (t) { return (t.rows || []).length; })[0] || tabs[0];
    moreTab = first ? first.key : '';
  }
  const bar = el('div', 'mtabs sheettabs');
  parent.appendChild(bar);
  /* Every collection the film is in - its own series, then the franchises
     (the owner, 10 December 2026: "it is ok for one movie to be on several
     collections like Spiderman"). */
  const colls = data.collections || (data.collection ? [data.collection] : []);
  if (colls.length) {
    sectionsInto(parent, [{ title: colls.length === 1 ? 'Part of a Collection'
                                   : 'Part of ' + colls.length + ' Collections',
                            style: 'collections', key: 'collection', rows: colls }]);
  }
  const grid = el('div', 'grid sheetgrid');
  parent.appendChild(grid);
  function draw() {
    bar.innerHTML = '';
    tabs.forEach(function (t) {
      const pill = el('button', 'pill2' + (t.key === moreTab ? ' on' : ''), t.label);
      pill.addEventListener('click', function () {
        if (t.key === moreTab) return;
        moreTab = t.key;
        moreTabPicked = true;
        draw();
      });
      bar.appendChild(pill);
    });
    grid.innerHTML = '';
    const tab = tabs.filter(function (t) { return t.key === moreTab; })[0];
    (tab ? tab.rows : []).forEach(function (row) { grid.appendChild(gridCard(row)); });
    // Every picture now, not by the lazy sweep: until the page is scrolled
    // to, it waits a whole screen below the view (translated), past any
    // margin the sweep looks within - and the sheet holds forty cards at most.
    Array.from(lazyPending).forEach(take);
  }
  draw();
  if (!tabs.length) {
    parent.appendChild(el('div', 'empty looking', 'Nothing to suggest for this one yet.'));
  } else if (data.pending && !(tabs.filter(function (t) { return t.key === moreTab; })[0] || {}).rows.length) {
    grid.appendChild(el('div', 'empty looking', 'Looking around...'));
  }
}

function sheetHead(parent) {
  const head = el('div', 'sheethead');
  const grip = el('button', 'sheetgrip');
  grip.title = 'Back to the title';
  grip.addEventListener('click', function () { tellHost({ action: 'sheet', go: 'down' }); });
  head.appendChild(grip);
  parent.appendChild(head);
}

/* TMDB's recommendations are fetched behind the page as it opens
   (helpers/related.prefetch); when the sheet is drawn before they land it
   asks again, quietly, until they are in - at most MORE_PULLS times. */
const MORE_PULLS = 10;
let morePulls = 0;
function pullMore(route, mine, pending) {
  if (!pending) { morePulls = 0; return; }
  if (++morePulls > MORE_PULLS) return;
  setTimeout(function () {
    if (mine !== token || currentRoute() !== route) return;
    const at = page.scrollTop;
    go(route, { quiet: true }).then(function () { page.scrollTop = at; }, function () {});
  }, 1200);
}

/* Up at the top of the sheet, or Escape, slides it back down - the way
   back to the title, as a scroll up is on YouTube. Once per gesture: a
   wheel sends a stream of events and one is the ask. */
let sheetSaidAt = 0;
function sheetDown() {
  const now = performance.now();
  if (now - sheetSaidAt < 500) return;
  sheetSaidAt = now;
  tellHost({ action: 'sheet', go: 'down' });
}
let sheetWheelSaid = 0;
let forwardedWheel = false;
addEventListener('wheel', function (e) {
  if (currentRoute().indexOf('related?') !== 0) return;
  // Said once a second at most: which side the wheel reached is the first
  // question when "scrolling up does not take me back" (9 December 2026).
  const now = performance.now();
  if (now - sheetWheelSaid > 1000) {
    sheetWheelSaid = now;
    tellHost({ action: 'diag', what: 'sheet wheel', dy: Math.round(e.deltaY),
               top: Math.round(page.scrollTop) });
  }
  if (e.deltaY < 0 && page.scrollTop <= SHEET_TOP_SLACK_PX) sheetDown();
}, { passive: true });
/* **"The top" is within a few pixels of it.** His log, 9 December 2026, at
   125%: every notch up at the top of the sheet read top=1, 2, 3 or 4 - the
   glide's last steps round to device pixels and stop short of 0 - and the
   test asked for exactly 0, so the way back never fired ("it does not take
   me up to the original page when I scroll up"). On the rig's 100% monitor
   the glide lands on 0, which is why it passed there. */
const SHEET_TOP_SLACK_PX = 8;
addEventListener('keydown', function (e) {
  if (e.key === 'Escape' && currentRoute().indexOf('related?') === 0) sheetDown();
});

/* An empty grid that will not fill: a cast or genre tab (their `browse`
   is "cast:..." / "genre:...") whose answer is not still `pending`. A
   catalogue page's own sweep fills an empty grid later, so it never is. */
function gridSettledEmpty(data) {
  if ((data.rows || []).length || data.pending) return false;
  const browse = String(data.browse || '');
  return browse.indexOf('cast:') === 0 || browse.indexOf('genre:') === 0;
}

/* **Discover fills in where it stands.** The owner, 6 September 2026:
   "the discover page in the other device is only showing cast" and
   "make the Discover page loads even when I am in the page so that I do
   not need to switch page then come back". Reproduced on the frozen
   build against a copy with no discover cache: the route answers from
   disk, the launch prewarm writes the disk over its first 10-70s, and a
   page drawn in that window showed the cast row alone until a switch
   rebuilt it. While the answer says `pending`, this asks again every
   DISCOVER_PULL_MS and, when more rows have arrived, replaces the
   section blocks in place - the header and the banner stay, the banner
   is added if the first draw had none - bounded by
   DISCOVER_PENDING_BUDGET_MS so a device the catalogue never answers on
   stops asking. */
const DISCOVER_PULL_MS = 2500;
const DISCOVER_PENDING_BUDGET_MS = 180000;

function pullDiscover(page, mine, first) {
  const started = Date.now();
  function countRows(d) {
    return (d.sections || []).reduce(function (n, s) { return n + (s.rows || []).length; }, 0);
  }
  /* **Only the blocks that changed, swapped where they stand.** The
     first version of this threw every section block away and built
     them all again on each batch - and a section block is a strip of
     fixed height, so for one frame the page was a header and nothing
     else, the scroll offset clamped to that, and the wheel glide that
     was running found itself far above where it started. The owner, 6
     September 2026: "the page started to move opposite side when I
     scroll for the first ticks". A strip's height does not depend on
     how many cards it holds, so replacing a block in place moves
     nothing above or below it; a new section is appended, a section
     whose titles have not changed is left alone, and the banner - the
     one thing that does add height - is compensated for in scrollTop
     the moment it is inserted. */
  const keyOf = function (title) {
    return String(title || '').replace(/\s*\(\d+\)\s*$/, '').trim();
  };
  const sigOf = function (section) {
    return (section.rows || []).map(function (r) { return r.title || r.id || ''; }).join('\u001f');
  };
  const blocks = function () {
    const found = {};
    page.querySelectorAll(':scope > .row').forEach(function (b) {
      const h2 = b.querySelector('h2');
      if (h2) found[keyOf(h2.textContent)] = b;
    });
    return found;
  };
  (function stampFirst() {
    const have = blocks();
    (first.sections || []).forEach(function (s) {
      const b = have[keyOf(s.title)];
      if (b) b.dataset.sig = sigOf(s);
    });
  })();
  function apply(fresh) {
    const top = page.scrollTop;
    const have = blocks();
    const empty = page.querySelector(':scope > .empty');
    let changed = 0;
    (fresh.sections || []).forEach(function (s) {
      if (!s.rows || !s.rows.length) return;
      const key = keyOf(s.title), sig = sigOf(s);
      const old = have[key];
      if (old && old.dataset.sig === sig) return;
      const tmp = el('div');
      tmp.dataset.cardstyle = page.dataset.cardstyle || '';
      sectionsInto(tmp, [s]);
      const block = tmp.firstChild;
      if (!block) return;
      block.dataset.sig = sig;
      if (old) page.replaceChild(block, old);
      else if (empty && empty.parentNode === page) page.insertBefore(block, empty);
      else page.appendChild(block);
      changed += 1;
    });
    if (empty && (fresh.sections || []).some(function (s) { return s.rows && s.rows.length; })) {
      empty.remove();
    }
    let grew = 0;
    const heroes = fresh.heroes || (fresh.hero ? [fresh.hero] : []);
    if (heroes.length && !page.querySelector('.herobox')) {
      const box = heroCarousel(heroes);
      page.insertBefore(box, page.firstChild);
      grew = box.offsetHeight;
      changed += 1;
    }
    if (!changed) return;
    refreshGenres(page);
    applyFilter(page);
    const note = page.querySelector('header p');
    if (note) note.textContent = fresh.note || '';
    page.scrollTop = top + grew;
    sayBatch('discover', performance.now() - routeAt, countRows(fresh), 'pending');
  }
  function tick() {
    if (mine !== token || currentRoute() !== 'discover') return;
    if (Date.now() - started > DISCOVER_PENDING_BUDGET_MS) return;
    fetch('/api/discover')
      .then(function (r) { return r.json(); })
      .then(function (fresh) {
        if (mine !== token || currentRoute() !== 'discover') return;
        apply(fresh);
        if (fresh.pending) setTimeout(tick, DISCOVER_PULL_MS);
      })
      .catch(function () { setTimeout(tick, DISCOVER_PULL_MS); });
  }
  setTimeout(tick, DISCOVER_PULL_MS);
}



/* ---- an eased wheel notch, on every page ---------------------------
   The owner, 1 September 2026: "make the mouse wheel tick travels the
   same distance as now but not on a jump, do this only on movies page so
   that I test it." - and, having tested it, 3 September 2026: **"make
   the scrolling on all pages in the app EXACTLY like the movies page it
   is smooth on scrolling on the mouse wheel!"**. So the gate is gone
   and the same curve runs everywhere `#page` scrolls.

   So the distance is untouched - whatever Chromium was about to apply is
   what this applies - and only the delivery changes: instead of landing
   in one frame it is eased over a few. Retargeting rather than
   restarting, which is what widgets._SmoothWheel did on the Qt side: a
   second notch mid-glide moves the destination and the curve re-aims
   from wherever the view is now, so spinning the wheel reads as momentum
   rather than a queue of little animations.

   A touchpad is left alone. Its deltas are already one-to-one with the
   finger and are the smoothest thing in the app - that is the whole
   reason the wheel stood out. A notch arrives as one large delta; a
   finger as a stream of small ones, so the size is what tells them
   apart. */
const NOTCH_MIN_PX = 50;      // below this it is a finger, not a notch
const GLIDE_MS = 130;

/* **The glide moves the page by its distance, never to a position.**
   The owner, 6 September 2026: "the page started to move opposite side
   when I scroll for the first ticks" - on every page. The first version
   wrote an absolute scrollTop each frame from where the notch found the
   view, so anything else that moved the page inside those 130ms - a
   batch that rebuilt Discover's strips (measured: 376px and 164px
   jumps up under a wheel-down, exactly at the two batches), Chromium's
   scroll anchoring when content above the viewport grows, a restore -
   was undone by the next frame, and the undoing is what the eye saw:
   a page going the wrong way for a tick or two. Each frame now applies
   the *increment* of the eased curve to wherever the page is, so a
   move from elsewhere is kept and the notch still travels its full
   distance; a second notch mid-glide re-aims from the current view plus
   what is still owed, which is the retargeting the note above
   describes. One frame chain at a time (glideOn) - a chain per notch
   would apply the increments twice. */
let glideRemain = 0;      // the distance still owed, signed
let glideStart = 0;       // what the current curve set out to travel
let glideApplied = 0;     // how much of it has been applied so far
let glideAt = 0;
/* How far the wheel handler's clock ran ahead of the frames during this
   chain - `glideAt - now` at the moment a frame ran, in ms. It is the
   whole of the free-spin freeze: a frame whose timestamp is older than
   the notch that re-aimed it computes t = 0 and applies nothing. Zero
   on this machine at 165Hz, which is why neither instance of this trap
   could be reproduced here; it goes out on the glide line so his laptop
   says the number rather than being guessed at. */
let glideSkewMax = 0;
let glideOn = false;
/* **The glide reports itself.** Measured 5 September 2026 on the frozen
   build: five notches on Movies were 130 eased frames on a fresh launch
   and five single jumps once the reader had been opened and closed.
   Nothing in the log could say which half of the machinery had stopped
   - the frames, or the handler - so a finished glide writes how many
   frames it got, how far apart they were, and whether the document
   thought it was visible. Rate-limited to one line a second. */
let glideFrames = 0, glideLastNow = 0, glideGapMax = 0, glideTold = 0;

/* What moved the page under the glide, if anything: the frame keeps
   what it last wrote and sums any difference it finds into the glide
   line as `moved` (and the largest single one as `movedMax`), so his log
   says how far and on which page - the increment above keeps it, this
   names it. */
let glideWrote = null, glideMoved = 0, glideMovedMax = 0;
let glideChainFrom = 0, glideChainDelta = 0;
function glideStep(now) {
  if (!glideOn) return;
  glideFrames++;
  if (glideLastNow) glideGapMax = Math.max(glideGapMax, now - glideLastNow);
  glideLastNow = now;
  if (glideWrote !== null) {
    const drift = page.scrollTop - glideWrote;
    if (Math.abs(drift) > 1) {
      glideMoved += drift;
      glideMovedMax = Math.max(glideMovedMax, Math.abs(drift));
    }
  }
  /* **Never before the start.** `now` is the frame's own timestamp, taken
     when the frame began; `glideAt` was taken by the wheel handler that
     ran inside that same frame, so the first frame after a notch can
     find `now` *earlier* than `glideAt`. Unclamped, a negative t makes
     the ease-out negative and the increment below a step backwards -
     one that the old absolute glide overwrote a frame later and this
     one keeps. The owner's laptop log, 1.10.272, 6 September 2026,
     wheeling down on Movies: the positions each notch found were
     1506, 1503, 1500, 1494, 1490, 1478 - a creep upwards of a few
     pixels per notch under a burst - and then 2206 when the burst
     ended. "it is taking me up while I scroll down, so there is not a
     big move in pixels but it feels disgusting". At 60Hz the frame
     timestamp lags the handler by up to a whole frame; at 165Hz here
     the same bursts measured monotonic, which is why it never
     reproduced on this machine. */
  if (glideAt - now > glideSkewMax) glideSkewMax = glideAt - now;
  const t = Math.max(0, Math.min(1, (now - glideAt) / GLIDE_MS));
  // Chromium's own ease-out, the curve its scroll animation uses.
  const eased = 1 - Math.pow(1 - t, 3);
  const target = glideStart * eased;
  page.scrollTop = page.scrollTop + (target - glideApplied);
  glideApplied = target;
  glideRemain = glideStart - glideApplied;
  glideWrote = page.scrollTop;
  if (t < 1) {
    requestAnimationFrame(glideStep);
  } else {
    glideOn = false;
    glideRemain = 0;
    glideWrote = null;
    const went = Math.round(page.scrollTop) - glideChainFrom;
    const reversed = glideChainDelta !== 0 && went !== 0
                     && (went < 0) !== (glideChainDelta < 0);
    if (now - glideTold > 1000 || glideMovedMax > 1 || reversed) {
      glideTold = now;
      tellHost({ action: 'diag', what: 'glide', frames: glideFrames,
                 ms: Math.round(now - glideAt), gapMax: Math.round(glideGapMax),
                 skew: Math.round(glideSkewMax),
                 moved: Math.round(glideMoved), movedMax: Math.round(glideMovedMax),
                 from: glideChainFrom, top: Math.round(page.scrollTop),
                 asked: glideChainDelta, reversed: reversed ? 1 : 0,
                 wheel: trailText(),
                 visible: document.visibilityState, hasFocus: document.hasFocus(),
                 route: location.hash });
    }
    glideFrames = 0; glideLastNow = 0; glideGapMax = 0; glideMoved = 0; glideMovedMax = 0;
    glideChainDelta = 0;
  }
}

/* **A finger is told by its cadence as well as its size.** The owner,
   5 September 2026, on his laptop: "when I scroll using the touch pad
   with 2 fingers the scroll stutters especially while cards are
   loading". A precision touchpad streams wheel events at 60-120Hz and a
   flick's deltas run well past NOTCH_MIN_PX, so the size test alone
   let every larger delta of a fast flick through to the glide - a new
   130ms ease re-aimed on each of them, a few milliseconds apart, on the
   main thread while the cards' pictures were decoding. Chromium's own
   compositor path, which the small deltas were already taking, is what
   the touchpad should have all along. A mouse notch cannot follow a
   finger's stream: it arrives alone, or at 30ms+ from the last notch. */
const FINGER_GAP_MS = 40;
let lastWheelAt = 0, lastWasFinger = false;
function wheelIsFinger(delta, now) {
  const finger = Math.abs(delta) < NOTCH_MIN_PX
                 || (lastWasFinger && now - lastWheelAt < FINGER_GAP_MS);
  lastWheelAt = now; lastWasFinger = finger;
  return finger;
}

/* **Sideways is told by cadence, and only by cadence.** The owner, 8
   September 2026, in two reports an hour apart: first "the horizontal
   scrolling ... with the touchpad does not scroll properly", then -
   once the strip handler stood aside for a finger the way the vertical
   one does - "the touch pad is smooth and perfect, BUT I have a mouse
   that has a horizontal wheel ... it is not scrolling properly".

   Both are the same measurement problem from opposite ends. Vertically
   a mouse notch is ~100px and NOTCH_MIN_PX (50) separates it from a
   finger by size alone; **a horizontal wheel tilt is not that big**, so
   the size test read his tilt ticks as finger events and handed them to
   the browser - where Chromium's own wheel animation is off
   (webview2_host._BROWSER_ARGS) and a tick is one hard jump.

   So this asks the one question that does separate them: a touchpad
   *streams* (60-120 events a second), a wheel tick arrives alone. Size
   is left with one job, rejecting a delta too small to be any tick at
   all. Its state is its own, deliberately: the window handler below
   also runs for every one of these events (deltaY is ~0, so it reads
   them as a finger), and sharing lastWasFinger would let it answer this
   handler's next question. */
const SIDE_STREAM_MS = 40;    // inside this, it is a stream, not a tick
const SIDE_CHAIN_MS = 140;    // ...and a stream stays one this long
const SIDE_MIN_PX = 12;       // below this an isolated blip is not a tick
const SIDE_TRAIL = 4;         // how many deltas the repeat test looks at
const SIDE_GESTURE_MS = 400;  // longer than this and it is a new gesture
let lastSideAt = 0, lastSideWasFinger = false, sideTold = 0, sideSwipe = false;
let sideTrail = [];
function sidewaysIsFinger(delta, now) {
  const gap = now - lastSideAt;
  if (gap > SIDE_GESTURE_MS) sideTrail = [];
  sideTrail.push(Math.abs(Math.round(delta)));
  if (sideTrail.length > SIDE_TRAIL) sideTrail.shift();
  /* **A wheel repeats itself exactly; a hand never does.** Cadence
     alone was not enough: his horizontal wheel was still wrong after
     the tick/stream split, and the shapes it can take all look like a
     stream - a tilt held down auto-repeats every 30-50ms, and a
     free-spinning or high-resolution wheel sends small deltas as fast
     as a touchpad. What no finger does is send the *same* delta four
     times in a row: a driver's tick is one constant, a swipe follows
     the hand and varies every event. So a repeat is a wheel whatever
     its size or spacing, and everything else is judged on cadence. */
  // Two is enough, and measured: at three, the second event of every
  // wheel burst slipped through to the browser while the repeat was
  // still being established (9 of 10 eased, not 10). A touchpad that
  // happens to send one delta twice loses one event to the ease - the
  // same single eased event the first of any swipe already pays.
  const uniform = sideTrail.length >= 2
                  && sideTrail.every(function (d) { return d === sideTrail[0]; });
  /* **A swipe stays a swipe until it ends.** The owner, 21 September
     2026: "when I scroll using the laptop touch pad HORIZONTALLY only, it
     stuck and glitch". His own log of that afternoon, 101 sampled events
     that arrived 6-8ms apart: 10 of them were read as a wheel mid-swipe,
     every one with `uniform=1` - a slow finger sends 4,4,4,4 or 1,1,1,1
     as readily as a wheel does. Each such event was eased (6-12 frames
     writing scrollLeft) while the finger events either side of it
     scrolled natively, and the two fought: the stick and the jump. So
     once a gesture has shown itself a finger - a varied stream, which no
     wheel sends - the rest of it is a finger whatever it repeats, until
     it pauses past SIDE_CHAIN_MS. A tilt held down never gets here: its
     stream is uniform from its second event on. */
  if (gap > SIDE_CHAIN_MS) sideSwipe = false;
  else if (!uniform && gap < SIDE_STREAM_MS) sideSwipe = true;
  const finger = sideSwipe
                 || (!uniform
                     && (gap < SIDE_STREAM_MS
                         || (lastSideWasFinger && gap < SIDE_CHAIN_MS)
                         || Math.abs(delta) < SIDE_MIN_PX));
  lastSideAt = now; lastSideWasFinger = finger;
  return { finger: finger, gap: gap, uniform: uniform,
           trail: sideTrail.join(',') };
}
/* **What the wheel asked for, and what the page did outside a glide.**
   The owner's laptop log of 6 September 2026 (1.10.271): every glide
   line said moved=0, and yet the page went the other way for the first
   ticks, and one line's `top` sat 1600px above the one before it. So
   the glide was not what moved it. Every wheel event goes into a short
   trail (delta, finger or notch, the position it found), a finished
   glide says where the chain started and ended and flags a reversal
   against the deltas it was given, and a scroll that lands while no
   glide is running - the browser's own, a restore, a clamp when the
   document shrank - is written with the page's height and limit at
   that moment and the wheel events just before it. */
const wheelTrail = [];
let trailTop = 0, trailTold = 0;
function trailText() {
  return wheelTrail.map(function (w) { return (w.f ? 'f' : 'n') + w.d + '@' + w.top; }).join(' ');
}
addEventListener('scroll', function () {
  const top = Math.round(page.scrollTop);
  const was = trailTop;
  trailTop = top;
  if (glideOn) return;
  const now = performance.now();
  const recent = wheelTrail.length ? now - wheelTrail[wheelTrail.length - 1].t : 1e9;
  if (Math.abs(top - was) < 2 || recent > 600 || now - trailTold < 250) return;
  trailTold = now;
  tellHost({ action: 'diag', what: 'scroll outside glide', from: was, to: top,
             height: page.scrollHeight, client: page.clientHeight,
             wheel: trailText(), route: location.hash });
}, true);

/* **Quick Apps and Websites own their wheel too.** Each list is its own
   `.tiles` scroller (app.css, "make separate scrollable frames to apps
   and websites") with `overscroll-behavior: contain` so it never hands a
   scroll on to the page - but the global glide below used to take every
   non-finger wheel event before the browser ever saw it, so a notch over
   either box scrolled the whole Home page instead.

   **A fast burst of notches must not restart the ease.** The first cut
   (below `began = performance.now()` on every call, exactly `.strip`'s
   `sideScroller`) reproduced the owner's report: "when I scroll it seems
   super slow but when I scroll slowly it seems good". A single notch
   showed the full curve and looked fine; a real spin sends several
   notches inside one `GLIDE_MS` (130ms) window, and restarting `began`
   each time re-entered the ease at t=0 on every one of them - with
   `EASE` an ease-*in*-out curve, t=0 is its slowest instant, so a burst
   never left the slow opening for as long as it kept arriving. The
   page's own glide (`glideStep`, "A chained notch keeps the frames' own
   clock", 8 September 2026) solved exactly this for the whole-page case
   by never resetting its clock while already running; `tilesGlide` is
   that same shape, generalised off one element's scrollTop instead of
   `page`'s, with the page's ease-out curve (fast start, no restart
   penalty) rather than the ease-in-out one `.strip` uses. */
function tilesGlide(node) {
  let on = false, remain = 0, start = 0, applied = 0, at = 0, lastNow = 0;
  function step(now) {
    if (!on) return;
    lastNow = now;
    const t = Math.max(0, Math.min(1, (now - at) / GLIDE_MS));
    const eased = 1 - Math.pow(1 - t, 3);        // page glideStep's own curve
    const target = start * eased;
    node.scrollTop = node.scrollTop + (target - applied);
    applied = target;
    remain = start - applied;
    if (t < 1) {
      requestAnimationFrame(step);
    } else {
      on = false; remain = 0;
    }
  }
  return function (delta) {
    const limit = node.scrollHeight - node.clientHeight;
    const here = node.scrollTop;
    const want = Math.max(0, Math.min(limit, here + remain + delta));
    start = want - here; applied = 0; remain = start;
    at = (on && lastNow) ? lastNow : performance.now();
    if (!on) { on = true; requestAnimationFrame(step); }
  };
}
addEventListener('wheel', function (e) {
  if (e.ctrlKey || e.shiftKey || e.deltaMode !== 0) return;
  const now = performance.now();
  // A notch the host forwarded is a wheel's notch by construction, and a
  // synthetic event the browser would not scroll by itself - never a finger.
  const finger = !forwardedWheel && wheelIsFinger(e.deltaY, now);
  wheelTrail.push({ t: now, d: Math.round(e.deltaY), f: finger ? 1 : 0,
                    top: Math.round(page.scrollTop) });
  if (wheelTrail.length > 12) wheelTrail.shift();
  if (finger) return;                                   // the browser's own
  const tiles = e.target.closest ? e.target.closest('.row.quick .tiles') : null;
  if (tiles && tiles.scrollHeight > tiles.clientHeight + 1) {
    e.preventDefault();
    if (!tiles._vert) tiles._vert = tilesGlide(tiles);
    tiles._vert(e.deltaY);
    return;
  }
  /* **The reader too - 5 September 2026.** It used to be the one
     surface this did not take, on the note that its scrolling was
     "already the browser's own and already smooth"; with Chromium's
     wheel animation off (webview2_host._BROWSER_ARGS) the browser's own
     is one 100px jump per notch, and that is what the owner measured
     against Movies: "make the scrolling in the reader smooth exactly
     like the scrolling in movies page". Sampled at 240Hz on the frozen
     build: Movies 33 eased frames a notch, the reader one frame of
     125px. Same page element scrolls in both, same curve now. */
  e.preventDefault();
  const limit = page.scrollHeight - page.clientHeight;
  const here = page.scrollTop;
  const want = Math.max(0, Math.min(limit, here + glideRemain + e.deltaY));
  glideStart = want - here;
  glideApplied = 0;
  glideRemain = glideStart;
  /* **A chained notch keeps the frames' own clock.** The owner, 8
     September 2026: "the mouse I have has a wheel that keeps spinning
     like a tire, so when I go fast ... the screen does not scroll, it
     freezes, and when the wheel stops it takes me where the wheel
     scrolling should take me".

     This is the other half of the trap glideStep documents. `now` in an
     animation frame is the *frame's* timestamp, taken before the frame's
     work; `performance.now()` here is later, so the next frame can find
     a time earlier than this one and t clamps to 0 - a frame that
     applies nothing. One notch pays that once and the frame after it
     moves. A free-spinning wheel sends a notch before nearly every
     frame, so *every* frame found t = 0 and applied nothing, while
     glideStart went on accumulating; when the spin stopped, the last
     curve ran with the whole distance in it - the freeze and then the
     jump, exactly as described.

     So while a glide is already running, the curve starts from the last
     frame's own timestamp rather than from a moment that has not
     happened yet. Every frame then has a real t (a frame's interval
     over GLIDE_MS, ~0.12 at 60Hz - about a third of the distance still
     owed on the ease-out below), so a spin scrolls continuously and
     accelerates with itself, and the curve completes 130ms after the
     last notch. An isolated notch is unchanged: no glide is running, so
     it still starts from now. */
  glideAt = (glideOn && glideLastNow) ? glideLastNow : performance.now();
  if (glideFrames === 0) { glideLastNow = 0; glideGapMax = 0; glideSkewMax = 0; }
  glideChainDelta += Math.round(e.deltaY);
  if (!glideOn) {
    glideOn = true;
    glideWrote = null;
    glideChainFrom = Math.round(here);
    requestAnimationFrame(glideStep);
  }
}, { passive: false });


/* ---- Saved / History / Schedule -----------------------------------
   The Qt tabs' own shape: a Watch/Read pair of pills, then either cards
   that carry the status and the number under the title, or - on
   Schedule - a list of rows with the slot and the countdown at the
   right. Photographed from the Qt build before this was written. */
let sideTab = 'watch';

function tabsInto(parent, data, route) {
  const head = el('div', 'tabrow');
  head.appendChild(el('span', 'ptitle', data.title || ''));
  (data.tabs || []).forEach(function (tab) {
    const pill = el('button', 'pill2' + (tab.key === data.tab ? ' on' : ''),
                    tab.label);
    pill.addEventListener('click', function () {
      sideTab = tab.key;
      go(route);
    });
    head.appendChild(pill);
  });
  parent.appendChild(head);
  if (data.note) {
    const note = el('p', 'tabnote', data.note);
    parent.appendChild(note);
  }
}

/* ---- Movies | Collections (9 December 2026) -----------------------
   The owner: a second tab on Movies for "Movies as to be watched as
   series, like Harry Potter, Guardians of the Galaxy", the two tabs "on
   the top center". Approved on a mockup the same day, with the started
   collections and their progress bars moved to Home (server
   _continue_collections) and every collection on this tab. The data and
   its measurements are helpers/film_collections. */

/* Where the collection page was opened from, so its door goes back there
   - the Collections tab, or Home's row. */
let collectionFrom = 'collections';
// ...and how far down that page was, so the way back lands where he was
// (Home's row sits below the banner and Watching).
let collectionFromAt = 0;

let scrollBack = null;

function collectionBack() {
  const target = collectionFrom || 'collections';
  scrollBack = { route: target, at: collectionFromAt };
  go(target);
}

function movieTabs(data) {
  const bar = el('div', 'mtabs');
  (data.movietabs || []).forEach(function (t) {
    const pill = el('button', 'pill2' + (t.key === data.movietab ? ' on' : ''), t.label);
    pill.addEventListener('click', function () {
      if (t.key !== data.movietab) go(t.key);
    });
    bar.appendChild(pill);
  });
  return bar;
}

function openCollection(id) {
  const here = currentRoute();
  if (here.indexOf('collection?') !== 0) {
    collectionFrom = here;
    collectionFromAt = page.scrollTop;
  }
  go('collection?id=' + encodeURIComponent(id));
}

function playFilm(film) {
  /* The ring and the page's Continue play the film the same way a
     Watching card's ring resumes a saved one (web_pages._continue): a
     film he has not saved is opened as a transient entry from what this
     message carries. */
  tellHost({ action: 'open', mode: 'continue', kind: 'title', id: '',
             title: film.title || '', type: 'Movie', url: '',
             poster: film.art || '', imdb: film.imdb || '' });
}

/* A collection as a card: three posters fanned from the left (the
   collection's own, then its first films), the name, how many films and
   when, and - once he has started it - the next film and a bar. On Home
   the front poster carries the Continue ring, which plays the next film.

   **Keyed like a catalogue card** (title, genres, order, year, rating,
   status), so the tab's Filter and Sort are the other pages' own -
   applyFilter and applySort read nothing else. `psite` is what keeps
   progressInto off it: that walk rewrites the meta line of any titled card
   from the History marks, and a collection is not a title History knows. */
function collectionCard(row, home) {
  const card = el('div', 'cc');
  card.dataset.ptitle = (row.title || '').trim().toLowerCase();
  card.dataset.psite = '1';
  card.dataset.pord = String(row.order || 0);
  if ((row.genres || []).length) card.dataset.pgenres = row.genres.join('');
  if (row.year) card.dataset.pyear = String(row.year);
  if (row.rating) card.dataset.prating = String(row.rating);
  if (row.status) card.dataset.pstatus = row.status;
  const stack = el('div', 'cstack');
  (row.posters || []).slice(0, 3).forEach(function (src, i) {
    const img = el('img', 'c' + i);
    img.width = 160; img.height = 216;
    img.alt = '';
    lazyArt(img, src, cardArtCss());
    stack.appendChild(img);
  });
  if (home && row.next) {
    const ring = el('div', 'ring');
    ring.title = 'Continue · ' + row.next.title;
    ring.addEventListener('click', function (e) {
      e.stopPropagation();
      playFilm(row.next);
    });
    stack.appendChild(ring);
  }
  card.appendChild(stack);
  const body = el('div', 'cbody');
  body.appendChild(el('div', 't', row.title || ''));
  body.appendChild(el('div', 'm', row.meta || ''));
  if (row.progress) {
    const p = row.progress;
    const line = (row.next ? 'Film ' + row.next.no + ' next  ·  ' : '') +
                 p.watched + ' of ' + p.total + ' watched';
    body.appendChild(el('div', 'cnext', line));
    const bar = el('div', 'cbar');
    const fill = el('i');
    fill.style.width = p.pct + '%';
    bar.appendChild(fill);
    body.appendChild(bar);
  }
  card.appendChild(body);
  card.addEventListener('click', function () { openCollection(row.id); });
  return card;
}

function collectionsInto(parent, data) {
  /* **The other pages' Filter and Sort** - the owner, 9 December 2026:
     "make it has the same filters and sort as the other pages (add
     categories to all collections)". filterInto is the catalogue's own
     (name box, genre ticks, Clear All, Sort); the pills are Started / Not
     Started where a catalogue has Saved / Not saved, since a collection is
     not saved, and the ticks are server.WATCH_GENRES over each
     collection's genres (film_collections.genres). */
  filterInto(parent, data, [{key: 'all', label: 'All'},
                            {key: 'started', label: 'Started'},
                            {key: 'not started', label: 'Not Started'}]);
  const grid = el('div', 'grid cgrid');
  (data.rows || []).forEach(function (row) {
    grid.appendChild(reveal(collectionCard(row, false), 'new'));
  });
  parent.appendChild(grid);
  refreshGenres(parent);
  applySort(parent, true);
  applyFilter(parent);
}

/* One collection, listed the way a series' episodes are: numbered in
   release order, each with its year and runtime, a tick for watched, and
   one button that plays the next film. A row opens that film's own page. */
/* **Save to My List, the same three faces as everywhere else** - the
   owner, 9 December 2026: "where is the Save To My List button in the
   collection page??????". Discover's banner button's words and glyphs
   (Add; a tick at rest once saved; the bin under the pointer), relabelled
   the moment it is pressed rather than after the redraw. The list itself
   is film_collections.saved, and Saved's Watch tab groups the collections
   on it by how far he is. */
/* **Every Save button on a page, in one place** (1 January 2027). The
   owner: "all save buttons in the app when pressed should show 2 options" -
   Watch List or Read List, and the lists he made himself. The press asks the
   window for that menu (web_pages._list_action, windows/save_menu) under the
   button, and the menu does the writing. So the button says only what is: a
   plus, or a tick once the title is in any list. It no longer turns into a
   red bin under the pointer, because the press removes nothing by itself.

   The face follows the files, not the press: after any change anywhere
   (hostMessage `marks`) each button on screen asks /api/listed again, so an
   undo, or a save made on the details page over it, is shown too. */
const listButtons = new Set();

function saveButtonFace(btn, saved, what) {
  const icon = el('span', 'gi');
  const words = el('span');
  btn.appendChild(icon); btn.appendChild(words);
  const label = function (on) {
    icon.textContent = on ? '' : '';
    words.textContent = on ? 'Saved to My List' : 'Save to My List';
    btn.classList.toggle(btn.classList.contains('csave') ? 'on' : 'quiet', on);
    if (btn.classList.contains('act')) btn.classList.toggle('go', !on);
  };
  label(saved);
  btn._listed = function () {
    fetch('/api/listed?title=' + encodeURIComponent(what.title || '') +
          '&type=' + encodeURIComponent(what.type || '') +
          '&imdb=' + encodeURIComponent(what.imdb || '') +
          '&coll=' + encodeURIComponent(what.coll || ''))
      .then(function (r) { return r.json(); })
      .then(function (answer) { label(!!answer.on); })
      .catch(function () { /* the next change asks again */ });
  };
  listButtons.add(btn);
  btn.addEventListener('click', function (e) {
    e.stopPropagation();
    const box = btn.getBoundingClientRect();
    tellHost(Object.assign({ action: 'list', x: Math.round(box.left),
                             y: Math.round(box.bottom + 4) }, what));
  });
}

function refreshListButtons() {
  listButtons.forEach(function (btn) {
    if (btn.isConnected) btn._listed(); else listButtons.delete(btn);
  });
}

function collectionSaveButton(data) {
  const btn = el('button', 'rbtn csave');
  saveButtonFace(btn, !!data.saved, { coll: data.id || '', title: data.title || '' });
  return btn;
}

function collectionInto(parent, data) {
  const head = el('header', 'chero');
  if (data.backdrop) {
    const ground = el('div', 'cground');
    ground.style.backgroundImage = 'url("' + data.backdrop + '")';
    head.appendChild(ground);
  }
  const door = el('button', 'pback', '');
  door.title = 'Back';
  door.addEventListener('click', collectionBack);
  head.appendChild(door);
  if (data.error) {
    head.appendChild(el('p', 'empty', data.error));
    parent.appendChild(head);
    return;
  }
  const info = el('div', 'cinfo');
  if (data.poster) {
    const img = el('img');
    img.width = 150; img.height = 216;
    img.alt = '';
    lazyArt(img, data.poster, 150);
    info.appendChild(img);
  }
  const words = el('div', 'cwords');
  words.appendChild(el('div', 'ceyebrow', 'Collection'));
  words.appendChild(el('h1', 'ctitle', data.title || ''));
  words.appendChild(el('div', 'cmeta', data.meta || ''));
  const acts = el('div', 'cacts');
  if (data.next && data.cta) {
    const play = el('button', 'rbtn go cplay', '▶  ' + data.cta);
    play.addEventListener('click', function () { playFilm(data.next); });
    acts.appendChild(play);
  }
  acts.appendChild(collectionSaveButton(data));
  words.appendChild(acts);
  info.appendChild(words);
  head.appendChild(info);
  parent.appendChild(head);

  const list = el('div', 'cfilms');
  (data.films || []).forEach(function (film) {
    const row = reveal(el('div', 'cfilm' + (film.next ? ' next' : '')
                                + (film.coming ? ' coming' : '')), 'arrive');
    row.appendChild(el('span', 'n', film.no));
    const img = el('img');
    img.width = 46; img.height = 68;
    img.alt = '';
    lazyArt(img, film.cover, 46);
    row.appendChild(img);
    const words = el('div', 'fw');
    words.appendChild(el('div', 'ft', film.title));
    words.appendChild(el('div', 'fs', [film.year, film.runtime].filter(Boolean).join('  ·  ')));
    row.appendChild(words);
    const right = el('div', 'fr');
    if (film.coming) {
      right.appendChild(el('span', 'flabel', film.coming));
    } else {
      if (film.next) right.appendChild(el('span', 'flabel', 'Up Next'));
      const tick = el('button', 'pill2 ftick' + (film.watched ? ' on' : ''),
                      film.watched ? '✓  Watched' : 'Mark as Watched');
      tick.addEventListener('click', function (e) {
        e.stopPropagation();
        tick.disabled = true;
        fetch('/api/collection_mark?imdb=' + encodeURIComponent(film.imdb) +
              '&title=' + encodeURIComponent(film.title) +
              '&on=' + (film.watched ? '0' : '1'))
          .then(function () {
            const at = page.scrollTop;
            return go(currentRoute(), { quiet: true }).then(function () {
              page.scrollTop = at;
            });
          })
          .catch(function () { tick.disabled = false; });
      });
      right.appendChild(tick);
    }
    row.appendChild(right);
    if (!film.coming) {
      row.addEventListener('click', function () {
        tellHost({ action: 'open', kind: 'title', id: '', title: film.title,
                   type: 'Movie', url: '', poster: film.art || '',
                   imdb: film.imdb || '' });
      });
    }
    list.appendChild(row);
  });
  parent.appendChild(list);
}

function statusCard(row) {
  const card = cardFor(row);
  if (savedState.selecting) {
    /* **A sheet over the card, not a copy of it.** cardFor has already
       wired the body to open and the ring to continue, and while picking
       neither should fire. Cloning the node drops those listeners but
       drops the picture with them: `lazyArt` fills each `<img>` when the
       observer reaches it, so a clone taken before that is an empty box -
       measured, every cover on the page blank the moment Select was
       pressed.
       So the card is left exactly as it is and a transparent child is
       laid over it. The click lands on the sheet, which is the target,
       and stopPropagation keeps it from reaching the card underneath. */
    card.classList.add('picking');
    const picked = savedState.picked.has(row.id);
    if (picked) card.classList.add('picked');
    const sheet = el('div', 'spickover');
    const mark = el('div', 'spick' + (picked ? ' on' : ''));
    sheet.appendChild(mark);
    /* **Picked in place, never redrawn.** The owner, 4 September 2026:
       "when I select a card or unselect it in the selection mode in
       saved it takes me to the top of the page". `go()` rebuilds the
       page element, so the scroll position went with it - on a library
       that is two screens deep, every tick threw him back to the top.
       A pick changes two classes and the bar's three numbers; nothing
       else on the page moves, so nothing else is touched. */
    sheet.addEventListener('click', function (e) {
      e.stopPropagation();
      const on = savedState.picked.has(row.id);
      if (on) savedState.picked.delete(row.id);
      else savedState.picked.add(row.id);
      card.classList.toggle('picked', !on);
      mark.classList.toggle('on', !on);
      if (page && page._savedSync) page._savedSync();
    });
    card.appendChild(sheet);
  } else {
    /* **Right-click sets the status.** The owner, 4 September 2026:
       "add some way to change from watching to other status like right
       click on the card in the saved page, then change status or
       something."

       Qt owns the menu, as it does for a shelf card (shelfCard): the
       statuses differ by side, the write is storage's, and a native
       menu is what the Qt page offered. Not while picking - a click
       there means "pick this one" and a menu over it would be a second
       meaning for the same card. */
    card.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      tellHost({ action: 'saved', do: 'menu', id: row.id || '',
                 title: row.title || '', status: row.status || '',
                 x: Math.round(e.clientX), y: Math.round(e.clientY) });
    });
  }
  // The status under the title and the number under that, in accent -
  // the only colour on a tracker card and the thing being looked for.
  const meta = card.querySelector('.m');
  if (meta) meta.textContent = row.status || '';
  // **Always the node, even with nothing in it yet.** progressInto
  // writes the number into `.cnum`, and a card that was drawn before
  // anything was marked had no `.cnum` to write into - so the first
  // mark on a title showed nothing until the page was rebuilt. `:empty`
  // in app.css takes it out of the layout, so an unmarked card looks
  // exactly as it did.
  card.appendChild(el('div', 'cnum', row.progress || ''));
  return card;
}

/* ---- History -------------------------------------------------------
   tracker._build_history, row for row: the count and Clear History
   opposite each other, then a list - 46x62 cover, the title with its
   progress under it, and on the right when it was opened over an
   "In Saved" / "Not saved" tag.

   The owner, 2 September 2026: "the history is not showing like it was
   in the Qt, make it the same design with keeping the WebView2". What
   was here drew the sideways strip of poster cards every other section
   uses, which lost the three things this page is *for* - when, whether
   it is saved, and how far in he got. */
function historyInto(parent, data) {
  const rows = data.rows || [];
  if (!rows.length) return;      // tabsInto has already printed the note
  // The count is the note tabsInto drew a line above; only the button
  // belongs here, or the page says "28 titles" twice (it did).
  const head = el('div', 'histhead');
  const clear = el('button', 'histclear', 'Clear History');
  clear.addEventListener('click', function () {
    tellHost({ action: 'history', do: 'clear', tab: data.tab || 'watch' });
  });
  head.appendChild(clear);
  parent.appendChild(head);

  const list = el('div', 'histlist');
  rows.forEach(function (row) {
    const line = reveal(el('div', 'histrow'), 'arrive');
    const art = el('img', 'histart');
    art.alt = '';
    lazyArt(art, row.cover, 60);
    // A row whose cover fails asks for a better one, exactly as a grid
    // card does - see askForCover for the blank rows this is for.
    askForCover(art, row, 60);
    line.appendChild(art);

    const body = el('div', 'histbody');
    body.appendChild(el('div', 'histname', row.title || ''));
    // Always drawn, `:empty` when there is nothing to say - see
    // statusCard for why the node has to exist before the first mark.
    body.appendChild(el('div', 'histmeta', row.meta || ''));
    line.appendChild(body);

    const right = el('div', 'histwhen');
    right.appendChild(el('div', null, row.when || ''));
    right.appendChild(el('div', 'histtag' + (row.saved ? ' in' : ''),
                         row.saved ? 'In Saved' : 'Not saved'));
    line.appendChild(right);

    line.addEventListener('click', function () {
      tellHost({ action: 'open', kind: 'title', id: row.id || '',
                 title: row.title || '', type: row.type || '',
                 url: row.url || '', imdb: row.imdb || '',
                 poster: row.art || row.cover || '' });
    });
    /* **Right-click forgets this one title.** The owner, 4 September
       2026: "make when I right click on any item in the history show a
       Remove from History button and make it in red, and make it remove
       it from history immediately!"

       Drawn here rather than handed to Qt the way a shelf card's menu
       is (app.js shelfCard -> web_pages._open_menu): a shelf menu opens
       an Edit dialog and needs storage's rules, and this is one item
       with one action. The row goes the moment it is pressed - the
       write is the host's and the page does not wait for it, which is
       the same answer Clear History got on 3 September ("it immediately
       clears not when I change pages"). */
    line.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      histMenu(e, row, line, list, parent);
    });
    list.appendChild(markProgress(line, row));
  });
  parent.appendChild(list);
}

/* The one-item menu a history row opens, and the only floating menu in
   this page - so it is built and torn down here rather than becoming a
   framework. Closed by anything: a press elsewhere, a scroll, Escape,
   or the route changing under it. */
function histMenu(e, row, line, list, parent) {
  closeHistMenu();
  const menu = el('div', 'histmenu');
  const go = el('button', 'histforget', 'Remove from History');
  menu.appendChild(go);
  document.body.appendChild(menu);
  // Placed off the pointer and pulled back inside the window - a row
  // near the bottom or the right edge would otherwise open a menu that
  // is half off screen.
  const box = menu.getBoundingClientRect();
  const x = Math.min(e.clientX, window.innerWidth - box.width - 8);
  const y = Math.min(e.clientY, window.innerHeight - box.height - 8);
  menu.style.left = Math.max(8, x) + 'px';
  menu.style.top = Math.max(8, y) + 'px';
  /* **On pointerdown, not click** - and the dismisser below has to let
     this one through. Measured on the frozen build, 4 September 2026:
     the first version closed the menu from a document `pointerdown` and
     put the action on the button's `click`, so pressing the button
     removed the button between down and up and no click ever fired -
     42 history rows before the press and 42 after. */
  go.addEventListener('pointerdown', function (ev) {
    ev.preventDefault();
    ev.stopPropagation();
    closeHistMenu();
    // Gone now, written after: history.forget is a file read, a filter
    // and a write, and he asked for the row to go immediately.
    line.remove();
    if (!list.querySelector('.histrow')) {
      parent.appendChild(el('div', 'empty', 'Nothing here yet.'));
    }
    // row.hkey is History's own key (server._history_page); row.id is the
    // saved entry's id for a saved title, which History does not know.
    tellHost({ action: 'history', do: 'forget', key: row.hkey || row.id || '',
               title: row.title || '' });
  });
  window._histMenu = menu;
  // Not `{once: true}`: a press *inside* the menu would consume the
  // listener without closing anything, and the next press outside would
  // then leave the menu up.
  const away = function (ev) {
    if (ev && ev.target && menu.contains(ev.target)) return;
    closeHistMenu();
  };
  window._histAway = away;
  setTimeout(function () {
    document.addEventListener('pointerdown', away);
    document.addEventListener('scroll', away, true);
  }, 0);
}

function closeHistMenu() {
  if (window._histAway) {
    document.removeEventListener('pointerdown', window._histAway);
    document.removeEventListener('scroll', window._histAway, true);
    window._histAway = null;
  }
  if (window._histMenu) {
    window._histMenu.remove();
    window._histMenu = null;
  }
}

function scheduleInto(parent, data) {
  (data.blocks || []).forEach(function (block) {
    const wrap = el('div', 'schedblock');
    wrap.appendChild(el('h2', null, block.title));
    if (block.note) wrap.appendChild(el('p', 'tabnote', block.note));
    let day = null;
    block.rows.forEach(function (row) {
      // A Read row has landed rather than being due, so it carries no
      // day at all - tracker's own note: nobody announces a scanlation.
      if (row.day && row.day !== day) {
        day = row.day;
        wrap.appendChild(el('div', 'schedday', day));
      }
      const line = reveal(el('div', 'schedrow'), 'arrive');
      const art = el('img', 'schedart');
      art.alt = '';
      lazyArt(art, row.cover, 56);
      askForCover(art, row, 56);
      line.appendChild(art);
      const body = el('div', 'schedbody');
      const top = el('div', 'schedname');
      top.appendChild(el('span', null, row.title || ''));
      if (row.saved) top.appendChild(el('span', 'savedtag', 'Saved'));
      body.appendChild(top);
      body.appendChild(el('div', 'schednum', row.progress || ''));
      line.appendChild(body);
      if (row.slot || row.countdown) {
        const when = el('div', 'schedwhen');
        when.appendChild(el('div', null, row.slot || ''));
        const left = el('div', 'schedleft', row.countdown || '');
        if (row.at) { left.dataset.countdownAt = row.at; left.dataset.countdownStyle = 'short'; }
        when.appendChild(left);
        line.appendChild(when);
      }
      line.addEventListener('click', function () {
        // The picture and the id travel with the click here too - see
        // cardFor, and the details page that opened on flat black with
        // "no matched title" when they did not.
        tellHost({ action: 'open', kind: 'title', id: row.id || '',
                   title: row.title || '', type: row.type || '',
                   titles: row.titles || [],
                   url: row.url || '',
                   poster: row.art || row.cover || '', imdb: row.imdb || '' });
      });
      wrap.appendChild(markProgress(line, row));
    });
    parent.appendChild(wrap);
  });
  if (!(data.blocks || []).length) {
    parent.appendChild(el('div', 'empty', 'Nothing scheduled.'));
  }
}

/* ---- the shelves: Games, Apps, Websites ---------------------------
   windows/games.py's layout, in order: the title with the two 40x40
   buttons opposite it, the Sort row with Select opposite it, the
   selection bar (hidden until the mode is on), then the centred grid. */
/* **Saved's own select mode.** The owner, 4 September 2026: "add a
   select button in saved to select multi then delete!". Separate from
   shelfState because the two pages share nothing else - a shelf card is
   an icon with a name, a Saved card is a poster with a status - and one
   object for both meant leaving a page mid-selection carried the picks
   onto the other. Both are cleared by go(). */
let savedState = { selecting: false, picked: new Set() };

/* ---- Saved as numbered lists (10 December 2026) -------------------
   The owner: "change the whole saved page design I want it to be like the
   collection page as a list and numbered, I want you to make it draggable
   to re-sort and always when added to list make it on the bottom of the
   list, and add on the Watch tab on the saved page more inside tabs on the
   mid like the collection and movies tabs on the movies page".

   One list per inner tab (server SAVED_SUBTABS), drawn in the collection
   page's row (.cfilm), in the file's own order - a save appends, so a new
   title is the bottom row. A drag moves the row live under the pointer and
   the drop writes the move (server _saved_move: storage.move_entry, or
   film_collections.move_saved), then renumbers in place: nothing is
   redrawn, so the list does not jump. The Filter's status ticks and Select
   work on these rows as they did on the cards (data-pid, data-ptitle,
   data-pstatus, .spick). */
let savedSub = { watch: '', read: '', custom: '' };
let savedHomeOpen = false;
const HOME_SVG = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none"' +
  ' stroke="currentColor" stroke-width="1.9" stroke-linecap="round"' +
  ' stroke-linejoin="round" aria-hidden="true"><path d="M3 11.5 12 4l9 7.5"/>' +
  '<path d="M5 10.5V20h14v-9.5"/><path d="M9.5 20v-6h5v6"/></svg>';

/* **Show on Home, per tab, by status** - the owner, 10 December 2026: "add
   a check box to show at home page the options should be same as the right
   click list, and when let us say the Watching is checked it means that
   anything on the movies or anime or Manga or whatever page the user is on
   should be showed on home page". One tick per status of this tab (the
   right-click menu's list); each tick writes at once (server
   _home_statuses_set) and Home follows through helpers.changes. */
function savedHomePanel(data) {
  const panel = el('div', 'homepick');
  panel.appendChild(el('span', 'hlabel', 'Show on Home:'));
  // A custom list ticks its groups ("Watching / Reading"), not one side's
  // words (server.CUSTOM_GROUPS).
  const choices = data.homechoices || data.statuses || [];
  const on = new Set(data.homestatuses || choices);
  choices.forEach(function (status) {
    const label = el('label', 'htick');
    const box = el('input');
    box.type = 'checkbox';
    box.checked = on.has(status);
    box.addEventListener('change', function () {
      if (box.checked) on.add(status); else on.delete(status);
      const keep = choices.filter(function (x) { return on.has(x); });
      fetch('/api/home_statuses?sub=' + encodeURIComponent(data.sub) +
            '&statuses=' + encodeURIComponent(keep.join('|')));
    });
    label.appendChild(box);
    label.appendChild(el('span', null, status));
    panel.appendChild(label);
  });
  return panel;
}

function savedSubTabs(data) {
  const own = data.tab === 'custom';
  const bar = el('div', 'mtabs subtabs' + (own ? ' own' : ''));
  (data.subtabs || []).forEach(function (t) {
    const pill = el('button', 'pill2' + (t.key === data.sub ? ' on' : ''), t.label);
    pill.addEventListener('click', function () {
      if (t.key === data.sub) return;
      savedSub[data.tab] = t.key;
      go('saved');
    });
    bar.appendChild(pill);
  });
  if (own) {
    bar.appendChild(customListButton('+  New List', 'new', ''));
  }
  return bar;
}

/* The Custom tab's own three (1 January 2027): the window asks for the name
   and writes it (web_pages._custom_list_action). */
function customListButton(words, what, id) {
  const pill = el('button', 'pill2', words);
  pill.addEventListener('click', function () {
    tellHost({ action: 'customlist', do: what, id: id });
  });
  return pill;
}

/* Show on Home's button and the ticks it opens, put in the filter row just
   before `before`. */
function savedHomeButton(bar, data, before) {
  const homeBtn = el('button', 'pill2 homebtn' + (savedHomeOpen ? ' on' : ''));
  // The sidebar's own Home house (rail_anim "home"), not the ⌂ glyph -
  // the owner, 10 December 2026: "change the home icon on the Show on
  // Home button!".
  homeBtn.innerHTML = HOME_SVG;
  homeBtn.appendChild(el('span', null, 'Show on Home'));
  homeBtn.title = "Which of this tab's statuses Home shows";
  const panel = savedHomePanel(data);
  panel.hidden = !savedHomeOpen;
  homeBtn.addEventListener('click', function () {
    savedHomeOpen = !savedHomeOpen;
    homeBtn.classList.toggle('on', savedHomeOpen);
    panel.hidden = !savedHomeOpen;
  });
  bar.insertBefore(homeBtn, before || null);
  bar.parentNode.insertBefore(panel, bar.nextSibling);
}

function savedListInto(parent, data) {
  savedSub[data.tab] = data.sub;
  /* The inner tabs sit on the Filter button's line - the owner, 10
     December 2026: "make the tabs lower (on the filter button level)". */
  const bar = parent.querySelector('.filterrow');
  const own = data.tab === 'custom';
  if (bar && own) {
    // In the row's flow rather than centred over it: he makes as many of
    // these as he likes, and they wrap instead of running under Select.
    const pick = bar.querySelector('.selbtn');
    bar.insertBefore(savedSubTabs(data), pick || null);
    if (data.sub) {
      bar.insertBefore(customListButton('Rename', 'rename', data.sub), pick || null);
      bar.insertBefore(customListButton('Delete List', 'delete', data.sub), pick || null);
      savedHomeButton(bar, data, pick);
    } else if (pick) {
      pick.hidden = true;
    }
  } else if (bar && (data.subtabs || []).length) {
    bar.classList.add('withsub');
    bar.appendChild(savedSubTabs(data));
    savedHomeButton(bar, data, bar.querySelector('.selbtn'));
  }
  const list = el('div', 'cfilms slist');
  const rows = data.rows || [];
  if (!rows.length) {
    parent.appendChild(el('div', 'empty', own && !data.sub
      ? 'No lists yet.' : 'Nothing saved here yet.'));
    return;
  }
  /* **A bold line, named, before every status** - the owner, 11 December
     2026: first "put a bold separator between the completed on the saved
     and the other things", then "add a separator for each Plan to Watch,
     Watching and all modes on the saved page". The server sorts the rows by
     status in the order he gave (server._saved, SAVED_STATUSES), so a line
     goes wherever the status changes. savedRenumber counts .srow only, so
     the numbers run on through them. */
  // `group` is the Custom tab's: one line for both sides' word for a status
  // (server.CUSTOM_GROUPS).
  const statusOf = function (row) { return String(row.group || row.status || '').trim(); };
  rows.forEach(function (row, i) {
    if (i === 0 || statusOf(row).toLowerCase() !== statusOf(rows[i - 1]).toLowerCase()) {
      const line = el('div', 'sgroup');
      line.appendChild(el('span', null, statusOf(row) || 'No Status'));
      list.appendChild(line);
    }
    list.appendChild(savedRow(row, data, list));
  });
  parent.appendChild(list);
}

/* A status line on Saved stands only over a row of its group that shows,
   and the group's first and last showing rows are marked, because a hidden
   neighbour no longer tells the CSS where the group's border and cover line
   stop (app.css .sfirst / .slast). Run by applyFilter, and by savedRenumber
   as a drag moves a row through its group. */
function savedGroupMarks(host) {
  let top = true;
  host.querySelectorAll('.sgroup').forEach(function (line) {
    const showing = [];
    for (let at = line.nextElementSibling; at && !at.classList.contains('sgroup');
         at = at.nextElementSibling) {
      if (at.classList.contains('srow')) {
        at.classList.remove('sfirst', 'slast');
        if (!at.hidden) showing.push(at);
      }
    }
    line.hidden = !showing.length;
    // The first line showing sits where the list starts, as :first-child
    // does when nothing is filtered out.
    line.classList.toggle('sgtop', top && !line.hidden);
    if (!line.hidden) top = false;
    if (showing.length) {
      showing[0].classList.add('sfirst');
      showing[showing.length - 1].classList.add('slast');
    }
  });
}

function savedRenumber(list) {
  let i = 0;
  list.querySelectorAll('.srow').forEach(function (r) {
    i += 1;
    const n = r.querySelector('.n');
    if (n) n.textContent = (i < 10 ? '0' : '') + i;
  });
  savedGroupMarks(list);
}

function savedRow(row, data, list) {
  const coll = row.kind === 'collection';
  const own = data.tab === 'custom';
  // What picks, drags and removes this row. On the Custom tab that is its
  // place in the list; `row.id` there is only ever the library's.
  const key = (own ? row.key : row.id) || '';
  const item = reveal(el('div', 'cfilm srow'), 'arrive');
  item.dataset.pid = key;
  item.dataset.ptitle = (row.title || '').trim().toLowerCase();
  item.dataset.psite = '1';
  if (row.status) item.dataset.pstatus = row.status;
  item.dataset.pgroup = (row.group || row.status || '').toLowerCase();
  /* **Left of the number is the handle, and a click there opens nothing**
     - the owner, 10 December 2026: "increase the hitbox of the drag button
     and any click left of the number should not enter the ep/ch list at
     all". The grip is iPhone's three dashes, and its zone is the row's
     whole height from the edge to the number. */
  const left = el('div', 'sleft');
  const grip = el('span', 'sgrip', '');
  left.title = 'Drag to move';
  left.appendChild(grip);
  left.appendChild(el('span', 'n', row.no || ''));
  item.appendChild(left);
  // The cover sits in a holder that draws the line down to the next
  // row's cover (app.css .scov::after) - his "a line between each cover
  // image on each row connected to the next row".
  const cov = el('span', 'scov');
  const img = el('img');
  img.width = 46; img.height = 68;
  img.alt = '';
  lazyArt(img, row.cover || '', 46);
  if (!coll) askForCover(img, row);
  cov.appendChild(img);
  item.appendChild(cov);
  const words = el('div', 'fw');
  words.appendChild(el('div', 'ft', row.title || ''));
  let sub;
  if (coll) {
    sub = [row.meta, row.progress ? (row.next ? 'Film ' + row.next.no + ' next' : '') : '',
           row.progress ? row.progress.watched + ' of ' + row.progress.total + ' watched' : '']
      .filter(Boolean).join('  ·  ');
  } else {
    // The row's meta already leads with the number when it has one
    // (server _row), so it is said once: "Ch 311", not "Ch 311 · Ch 311".
    sub = (row.meta && row.progress && row.meta.indexOf(row.progress) >= 0)
      ? row.meta : [row.progress, row.meta].filter(Boolean).join('  ·  ');
  }
  // One list holds films beside chapters, so each row says which it is.
  if (own) sub = [row.word, sub].filter(Boolean).join('  ·  ');
  words.appendChild(el('div', 'fs', sub));
  item.appendChild(words);
  const right = el('div', 'fr');
  if (row.status) right.appendChild(el('span', 'flabel', row.status));
  const canPlay = coll ? !!row.next : !!row.resume;
  if (canPlay && !savedState.selecting) {
    const go2 = el('button', 'pill2 ftick', '▶  Continue');
    go2.addEventListener('click', function (e) {
      e.stopPropagation();
      if (coll) playFilm(row.next);
      else tellHost({ action: 'open', mode: 'continue', kind: row.kind || 'title',
                      id: row.id || '', title: row.title || '',
                      type: row.type || '', url: row.url || '',
                      poster: row.art || '', imdb: row.imdb || '' });
    });
    right.appendChild(go2);
  }
  item.appendChild(right);

  if (savedState.selecting) {
    const picked = savedState.picked.has(key);
    item.classList.add('picking');
    if (picked) item.classList.add('picked');
    const mark = el('div', 'spick' + (picked ? ' on' : ''));
    left.insertBefore(mark, left.firstChild);
    grip.remove();
    left.title = '';
    item.addEventListener('click', function () {
      const on = savedState.picked.has(key);
      if (on) savedState.picked.delete(key);
      else savedState.picked.add(key);
      item.classList.toggle('picked', !on);
      mark.classList.toggle('on', !on);
      if (page && page._savedSync) page._savedSync();
    });
    return item;
  }

  left.addEventListener('click', function (e) { e.stopPropagation(); });
  item.addEventListener('click', function () {
    if (coll) { openCollection(row.id); return; }
    tellHost({ action: 'open', kind: row.kind || 'title',
               id: row.id || '', title: row.title || '',
               type: row.type || '', url: row.url || '',
               poster: row.art || row.cover || '', imdb: row.imdb || '' });
  });
  /* A collection's row has the menu too (the owner, 12 December 2026: "why
     cant I right click on the collection on the saved page"). Its status is
     read off its films, so its menu is Remove alone (web_pages
     _collection_menu); `coll` tells the host which file the id is in. */
  item.addEventListener('contextmenu', function (e) {
    e.preventDefault();
    tellHost({ action: 'saved', do: 'menu', id: row.id || '',
               coll: coll ? (own ? row.id : 1) : 0, list: own ? data.sub : '',
               title: row.title || '', status: row.status || '',
               type: row.type || '', url: row.url || '',
               poster: row.art || '', imdb: row.imdb || '',
               x: Math.round(e.clientX), y: Math.round(e.clientY) });
  });

  /* The drag. The row follows the pointer through the list (upper half of
     a row: before it, lower half: after it), and the drop sends where it
     landed as storage's "onto" - the id that held that place before the
     drag, which move_in_list turns back into exactly this position. */
  item.draggable = true;
  item.addEventListener('dragstart', function (e) {
    e.dataTransfer.setData('text/plain', key);
    e.dataTransfer.effectAllowed = 'move';
    list._dragFrom = Array.prototype.map.call(list.querySelectorAll('.srow'),
                                              function (r) { return r.dataset.pid; });
    list._dragging = item;
    setTimeout(function () { item.classList.add('dragging'); }, 0);
  });
  item.addEventListener('dragover', function (e) {
    const moving = list._dragging;
    if (!moving || moving === item) return;
    // Within its own status group only: the list is sorted by status
    // (server._saved), so a row dropped among another status's rows would
    // jump back on the next draw.
    if (item.dataset.pgroup !== moving.dataset.pgroup) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    const box = item.getBoundingClientRect();
    const after = e.clientY > box.top + box.height / 2;
    const at = after ? item.nextSibling : item;
    if (at !== moving && moving.nextSibling !== at) {
      list.insertBefore(moving, at);
      // The numbers follow the slot as it moves, so the dashed frame reads
      // the place it will take (measured mid-drag: it still said 01 at the
      // fourth row until the drop).
      savedRenumber(list);
    }
  });
  item.addEventListener('drop', function (e) { e.preventDefault(); });
  item.addEventListener('dragend', function () {
    item.classList.remove('dragging');
    const before = list._dragFrom || [];
    list._dragging = null;
    list._dragFrom = null;
    const now = Array.prototype.map.call(list.querySelectorAll('.srow'),
                                         function (r) { return r.dataset.pid; });
    const at = now.indexOf(key);
    const from = before.indexOf(key);
    if (at < 0 || from < 0 || at === from) return;
    savedRenumber(list);
    fetch('/api/saved_move?tab=' + encodeURIComponent(data.tab) +
          '&sub=' + encodeURIComponent(data.sub) +
          '&moved=' + encodeURIComponent(key) +
          '&target=' + encodeURIComponent(before[at]))
      .then(function (r) { return r.json(); })
      .then(function (answer) {
        tellHost({ action: 'diag', what: 'saved moved', sub: data.sub,
                   from: from + 1, to: at + 1, ok: !!(answer && answer.ok) });
        if (!answer || !answer.ok) go(currentRoute(), { quiet: true });
      })
      .catch(function () { go(currentRoute(), { quiet: true }); });
  });
  return item;
}
let shelfState = { sort: '', selecting: false, picked: new Set() };

/* **A sort he picks is kept.** The owner, 8 October 2026: "the order I
   selected in the games, apps and websites pages is not being saved,
   when I go to other page then go back it is always on Custom Order!!!!"
   Every visit is a new document, so shelfState cannot carry it; the
   host writes it to settings.json and the shelf's answer brings it
   back as `data.sort`. */
function keepShelfSort(shelf, sort) {
  shelfState.sort = sort;
  tellHost({ action: 'sort', shelf: shelf, sort: sort });
}

function shelfCard(row, shelf) {
  const card = reveal(el('div', 'sc' + (row.shape === 'square' ? ' square' : '')),
                      'arrive');
  // Its id on the node, so Select All can repaint the marks without
  // redrawing the grid - see the tick's handler in shelfInto.
  card.dataset.pid = row.id || '';
  card.title = row.missing_paths
    ? 'No longer on disk:\n' + row.missing_paths.join('\n')
    : (row.name || '');
  const art = el('img', 'sart');
  art.alt = '';
  lazyArt(art, row.cover, cardArtCss());
  // Dimmed rather than swapped for a warning glyph: the icon is how a
  // card is picked out of a grid at a glance, and losing it would make
  // the card harder to read, not clearer (link_grid's own note). The
  // badge below is what states the verdict.
  if (row.missing) art.classList.add('gone');
  card.appendChild(art);
  card.appendChild(el('div', 'sname', row.name || ''));
  // Comics only: "Arabic · Free" (server _shelf_row).
  if (row.meta) card.appendChild(el('div', 'snote', row.meta));
  if (row.missing) card.appendChild(el('div', 'smissing', row.missing));

  if (shelfState.selecting) {
    const picked = shelfState.picked.has(row.id);
    const mark = el('div', 'spick' + (picked ? ' on' : ''));
    if (picked) card.classList.add('picked');
    card.appendChild(mark);
    /* **The marks change, the page does not.** The owner, 4 September
       2026, about Saved and "any page that has selection": `go()`
       rebuilds the page element and the scroll goes with it, so every
       tick threw him back to the top of the grid. A pick is two classes
       and the bar's three numbers. */
    card.addEventListener('click', function () {
      const on = shelfState.picked.has(row.id);
      if (on) shelfState.picked.delete(row.id);
      else shelfState.picked.add(row.id);
      card.classList.toggle('picked', !on);
      mark.classList.toggle('on', !on);
      if (page && page._shelfSync) page._shelfSync();
    });
  } else {
    card.addEventListener('click', function () {
      tellHost({ action: 'open', kind: row.kind, id: row.id,
                 title: row.name || '' });
    });
    card.addEventListener('contextmenu', function (e) {
      e.preventDefault();
      // Qt owns the menu: Edit opens a dialog and Delete writes a file,
      // and both belong on the side that has storage's rules.
      tellHost({ action: 'menu', shelf: shelf, id: row.id,
                 title: row.name || '',
                 x: Math.round(e.clientX), y: Math.round(e.clientY) });
    });
    /* **Drag to reorder, in any sort - the drop switches to Custom
       Order.** The owner, 4 September 2026: "in the games, apps and webs
       pages allow dragging the cards to sort them, and make the sort
       type auto change to custom order like in the Qt before!!"

       It was removed earlier the same day at his word and is back on
       his word, with the one change he asked for. The old version was
       `draggable` *only* while the sort already said Custom Order -
       games._begin_custom_order's rule, because a drop from a
       re-sorted grid would write the order that happens to be on
       screen. Switching the sort as part of the drop answers that
       properly: the order on screen becomes the order in the file,
       which is what Custom Order means, and it is what the Qt page did.

       The Qt side's `reorder` handler was deleted with the first
       change; it is restored with this one (web_pages._shelf_action). */
    card.draggable = true;
    card.addEventListener('dragstart', function (e) {
      e.dataTransfer.setData('text/plain', row.id);
      e.dataTransfer.effectAllowed = 'move';
      card.classList.add('dragging');
    });
    card.addEventListener('dragend', function () {
      card.classList.remove('dragging');
    });
    card.addEventListener('dragover', function (e) {
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      card.classList.add('dropinto');
    });
    card.addEventListener('dragleave', function () {
      card.classList.remove('dropinto');
    });
    card.addEventListener('drop', function (e) {
      e.preventDefault();
      card.classList.remove('dropinto');
      const moved = e.dataTransfer.getData('text/plain');
      if (!moved || moved === row.id) return;
      // The order on screen is about to become the file's, so the sort
      // has to say so before the redraw reads it.
      keepShelfSort(shelf, 'Custom Order');
      tellHost({ action: 'reorder', shelf: shelf,
                 moved: moved, target: row.id });
    });
  }
  return card;
}

function sortShelf(rows) {
  const by = shelfState.sort;
  const copy = rows.slice();
  if (by === 'Name (A-Z)') {
    copy.sort(function (a, b) {
      return (a.name || '').toLowerCase() < (b.name || '').toLowerCase() ? -1 : 1;
    });
  } else if (by === 'Date Added (Newest)') {
    copy.sort(function (a, b) { return (b.added_at || '') < (a.added_at || '') ? -1 : 1; });
  } else if (by === 'Last Played' || by === 'Last Used') {
    copy.sort(function (a, b) { return (b.used_at || '') < (a.used_at || '') ? -1 : 1; });
  }
  return copy;                          // Custom Order is the file's own
}

function shelfInto(parent, data) {
  const shelf = data.shelf;
  if (!shelfState.sort) shelfState.sort = data.sort || 'Custom Order';
  const head = el('div', 'shelfhead');
  head.appendChild(el('h1', 'paneltitle', data.title || ''));
  // Comics | Sites, where the catalogue has it.
  if ((data.movietabs || []).length) head.appendChild(movieTabs(data));
  parent.appendChild(head);

  const sortRow = el('div', 'sortrow');
  sortRow.appendChild(el('span', 'sortlabel', 'Sort:'));
  const box = el('select', 'sortbox');
  (data.sorts || []).forEach(function (name) {
    const opt = el('option', null, name);
    if (name === shelfState.sort) opt.selected = true;
    box.appendChild(opt);
  });
  box.addEventListener('change', function () {
    keepShelfSort(shelf, box.value);
    go(shelf);
  });
  sortRow.appendChild(box);
  const pick = el('button', 'selbtn' + (shelfState.selecting ? ' on' : ''),
                  shelfState.selecting ? 'Done' : 'Select');
  pick.addEventListener('click', function () {
    shelfState.selecting = !shelfState.selecting;
    shelfState.picked.clear();
    go(shelf);
  });
  sortRow.appendChild(pick);
  // **+ sits right after Select, as a rounded square** - the owner, 19
  // October 2026: "make the + button same square with round corners and
  // make it next right to the Select button". It was a white disc up in
  // the title row beside Refresh (app.css .addsq).
  const add = el('button', 'roundbtn accent addsq', '+');
  add.title = 'Add ' + (data.noun ? data.noun[0] : 'item');
  add.addEventListener('click', function () {
    tellHost({ action: 'add', shelf: shelf });
  });
  sortRow.appendChild(add);
  // Games' Refresh (import from the launchers) after it, the same
  // rounded square - his next ask the same day: "make also the refresh
  // button same and next right to the + btn".
  if (shelf === 'games') {
    const scan = el('button', 'roundbtn addsq scansq', '\ue72c');       // Refresh
    scan.title = 'Import from Launchers';
    scan.addEventListener('click', function () {
      tellHost({ action: 'import', shelf: shelf });
    });
    sortRow.appendChild(scan);
  }
  parent.appendChild(sortRow);

  const rows = sortShelf(data.rows || []);
  if (shelfState.selecting) {
    const bar = el('div', 'selbar');
    const noun = data.noun || ['item', 'items'];
    const n = shelfState.picked.size;
    const count = el('span', 'selcount',
                     n + ' ' + (n === 1 ? noun[0] : noun[1]));
    bar.appendChild(count);
    const all = el('label', 'selall');
    const tick = el('input');
    tick.type = 'checkbox';
    tick.checked = n > 0 && n === rows.length;
    const sync = function () {
      const size = shelfState.picked.size;
      count.textContent = size + ' ' + (size === 1 ? noun[0] : noun[1]);
      bin.disabled = size === 0;
      tick.checked = size > 0 && size === rows.length;
    };
    parent._shelfSync = sync;
    tick.addEventListener('change', function () {
      shelfState.picked = tick.checked
        ? new Set(rows.map(function (r) { return r.id; })) : new Set();
      parent.querySelectorAll('.sc').forEach(function (card) {
        const on = shelfState.picked.has(card.dataset.pid);
        card.classList.toggle('picked', on);
        const box = card.querySelector('.spick');
        if (box) box.classList.toggle('on', on);
      });
      sync();
    });
    all.appendChild(tick);
    all.appendChild(el('span', null, 'Select All'));
    bar.appendChild(all);
    const bin = el('button', 'binbtn', '\ue74d');          // Delete
    bin.title = 'Delete the picked ' + noun[1];
    bin.disabled = n === 0;
    bin.addEventListener('click', function () {
      tellHost({ action: 'delete', shelf: shelf,
                 ids: Array.from(shelfState.picked) });
    });
    bar.appendChild(bin);
    parent.appendChild(bar);
  }

  const panel = el('div', 'shelfpanel');
  const grid = el('div', 'shelfgrid');
  rows.forEach(function (row) { grid.appendChild(shelfCard(row, shelf)); });
  if (!rows.length) grid.appendChild(el('div', 'empty', 'Nothing here yet.'));
  panel.appendChild(grid);
  parent.appendChild(panel);
}

/* ---- Downloads ----------------------------------------------------
   windows/downloads_page.py: the queue newest first, "Clear Finished"
   opposite the title, the folder row under it, and a row per job with
   its state, a bar while it is running, and the buttons that state
   allows. Asked for again every second, which is what that page's own
   QTimer does - a download has no event to listen to. */
let downloadsTimer = null;

function downloadsInto(parent, data) {
  const head = el('div', 'shelfhead');
  head.appendChild(el('h1', 'paneltitle', data.title || 'Downloads'));
  /* **Pause All / Resume All / Cancel All** - the owner, 7 September
     2026: "add cancel all and pause all buttons in downloads page". Each
     is drawn only when it has something to act on, so the row never
     offers a press that does nothing. Cancel All asks first, on the
     Qt side (web_pages._queue_action). */
  if (data.any_running) {
    const pauseAll = el('button', 'plainbtn', 'Pause All');
    pauseAll.title = 'Hold every download that is queued or running';
    pauseAll.addEventListener('click', function () {
      tellHost({ action: 'dl', do: 'pause_all' });
      setTimeout(redrawDownloads, 150);
    });
    head.appendChild(pauseAll);
  }
  if (data.any_paused) {
    const resumeAll = el('button', 'plainbtn', 'Resume All');
    resumeAll.title = 'Start every paused download again where it stood';
    resumeAll.addEventListener('click', function () {
      tellHost({ action: 'dl', do: 'resume_all' });
      setTimeout(redrawDownloads, 150);
    });
    head.appendChild(resumeAll);
  }
  if (data.any_active) {
    const cancelAll = el('button', 'plainbtn', 'Cancel All');
    cancelAll.title = 'Stop every download that is queued, running or paused';
    cancelAll.addEventListener('click', function () {
      tellHost({ action: 'dl', do: 'cancel_all' });
      setTimeout(redrawDownloads, 400);
    });
    head.appendChild(cancelAll);
  }
  const clear = el('button', 'plainbtn', 'Clear Finished');
  clear.title = 'Remove everything that has finished, failed or been cancelled';
  clear.addEventListener('click', function () {
    tellHost({ action: 'dl', do: 'clear' });
    setTimeout(redrawDownloads, 150);
  });
  head.appendChild(clear);
  parent.appendChild(head);

  const folder = el('div', 'dlfolder');
  folder.appendChild(el('span', 'sortlabel', 'Save to:'));
  folder.appendChild(el('span', 'dlpath', data.folder || ''));
  const pickFolder = el('button', 'plainbtn small', 'Change');
  pickFolder.addEventListener('click', function () {
    tellHost({ action: 'dl', do: 'folder' });
  });
  folder.appendChild(pickFolder);
  parent.appendChild(folder);

  const panel = el('div', 'shelfpanel');
  const list = el('div', 'dllist');
  (data.rows || []).forEach(function (job) {
    const row = el('div', 'dlrow');
    row.dataset.dlid = String(job.id || '');
    const text = el('div', 'dlmain');
    text.appendChild(el('div', 'dltitle', job.title || ''));
    text.appendChild(el('div', 'dldetail', dlWords(job)));
    if (job.active) {
      const track = el('div', 'dlbar');
      const fill = el('div', 'dlfill');
      fill.style.width = Math.max(0, Math.min(100, job.percent)) + '%';
      track.appendChild(fill);
      text.appendChild(track);
    }
    row.appendChild(text);

    const acts = el('div', 'dlacts');
    if (job.can_pause) acts.appendChild(dlButton('Pause', job.id, 'pause'));
    if (job.can_resume) acts.appendChild(dlButton('Resume', job.id, 'resume'));
    if (job.active) acts.appendChild(dlButton('Cancel', job.id, 'cancel'));
    // What downloadsPatch compares against, so a state change that adds
    // or removes a button is noticed without reading the DOM back.
    acts.dataset.acts = [job.can_pause ? 'Pause' : '',
                         job.can_resume ? 'Resume' : '',
                         job.active ? 'Cancel' : ''].filter(Boolean).join(',');
    row.appendChild(acts);
    list.appendChild(row);
  });
  if (!(data.rows || []).length) {
    // In the middle of the page - the owner, 19 October 2026, with a
    // picture of it sitting at the top left (app.css .dlempty).
    list.appendChild(el('div', 'empty dlempty', 'Nothing downloading.'));
  }
  panel.appendChild(list);
  parent.appendChild(panel);
}

/* Write a fresh answer into the rows already on screen. Returns false
   when the set of jobs has changed, which is the one case that needs the
   page built again. */
function downloadsPatch(data) {
  const list = page.querySelector('.dllist');
  if (!list) return false;
  const rows = Array.prototype.slice.call(list.querySelectorAll('.dlrow'));
  const jobs = data.rows || [];
  if (rows.length !== jobs.length) { redrawDownloads(); return false; }
  for (let i = 0; i < jobs.length; i += 1) {
    const job = jobs[i], row = rows[i];
    if (row.dataset.dlid !== String(job.id || '')) { redrawDownloads(); return false; }
    const title = row.querySelector('.dltitle');
    if (title && title.textContent !== (job.title || '')) {
      title.textContent = job.title || '';
    }
    const detail = row.querySelector('.dldetail');
    const words = dlWords(job);
    if (detail && detail.textContent !== words) detail.textContent = words;
    // The bar exists only while a job is running, so its arrival or
    // departure is a change of shape rather than of text.
    const fill = row.querySelector('.dlfill');
    if (!!fill !== !!job.active) { redrawDownloads(); return false; }
    if (fill) {
      const want = Math.max(0, Math.min(100, job.percent)) + '%';
      if (fill.style.width !== want) fill.style.width = want;
    }
    // Which buttons a state offers is part of that state.
    const acts = row.querySelector('.dlacts');
    const wanted = [job.can_pause ? 'Pause' : '', job.can_resume ? 'Resume' : '',
                    job.active ? 'Cancel' : ''].filter(Boolean).join(',');
    if (acts && acts.dataset.acts !== wanted) { redrawDownloads(); return false; }
  }
  const folder = page.querySelector('.dlpath');
  if (folder && folder.textContent !== (data.folder || '')) {
    folder.textContent = data.folder || '';
  }
  return true;
}

/* The state, the worker's own line, and how much of the file is here
   ("123 MB / 456 MB · 27%", server._size_text) - the owner, 7 September
   2026: "add (how much loaded MBs/total MBs), also a %". */
function dlWords(job) {
  let words = job.state_text || '';
  if (job.detail) words += '  \u00b7  ' + job.detail;
  if (job.size_text) words += '  \u00b7  ' + job.size_text;
  return words;
}

function dlButton(label, id, what) {
  const button = el('button', 'plainbtn small', label);
  button.addEventListener('click', function () {
    tellHost({ action: 'dl', do: what, id: id });
    setTimeout(redrawDownloads, 150);
  });
  return button;
}

/* **Drawn again where it stood.** The owner, 7 September 2026: "when I
   press cancel or pause or the ep load finish in the download page, do
   not make it take me to the page top when it reloads!!!" Every one of
   those went through go('downloads'), which empties the page and builds
   it from nothing at scrollTop 0. The offset is read before and put back
   after a frame, the way the host's redraw message already does. */
function redrawDownloads() {
  const at = page.scrollTop;
  go('downloads').then(function () {
    requestAnimationFrame(function () {
      page.scrollTop = at;
      // Where it stood and where it is - the line that proves the claim
      // on his machine, not only on the rig's.
      tellHost({ action: 'diag', what: 'downloads redrawn', at: at, now: page.scrollTop });
    });
  }, function () { /* the route failed; nothing to restore into */ });
}

/* ---- the catalogue grid -------------------------------------------
   One card, shaped exactly as helpers/web_grid.py builds it: cover,
   title, meta, and the meta in ACCENT when the title is already his. */
function gridCard(row) {
  const card = reveal(el('div', 'gc'), 'new');
  const img = el('img', 'p');
  img.width = 160; img.height = 216;
  img.alt = '';
  // Decoded off the thread that scrolls - web_grid's note: a cover
  // arriving mid-scroll can otherwise decode inline and cost the frame
  // it lands on. Deferred through lazyArt for the reason written there.
  lazyArt(img, row.cover, cardArtCss());
  askForCover(img, row);
  card.appendChild(img);
  card.appendChild(el('div', 't', row.title || ''));
  card.appendChild(el('div', 'm' + (row.saved ? ' s' : ''), row.meta || ''));
  card.addEventListener('click', function () {
    tellHost({ action: 'open', kind: row.kind || 'title', id: row.id || '',
               title: row.title || '', type: row.type || '',
               url: row.url || '', poster: row.art || row.cover || '',
               imdb: row.imdb || '' });
  });
  markProgress(card, row);
  // Only a catalogue card carries the saved colour - progressInto reads
  // this to know it may touch the class.
  card.dataset.pgrid = '1';
  // What applySort orders by: the source's own position (so "Most
  // Watched" can be put back exactly), the year and the rating. Numbers
  // the server already had - reading them off the meta line instead
  // would be parsing a display string.
  card.dataset.pord = String(gridOrder++);
  if (row.year) card.dataset.pyear = String(row.year);
  if (row.rating) card.dataset.prating = String(row.rating);
  return card;
}

/* The position a card was handed to the page in, counted across the
   whole session: a batch appended by a scroll or by pullGenre has to
   sort *after* what is already there when the order is the source's
   own, and a per-render counter would restart and interleave them. */
let gridOrder = 1;


/* Rewrite every card's number from /api/progress, in place.

   Cheap enough to run on every mark: the answer is one dictionary of
   short strings (one entry per marked title, 28 of them on his data)
   and the walk is over the cards actually in the document. It touches
   only `.m`, `.cnum`, `.histmeta` and `.schednum` - the four places a
   number is drawn - and only when the text it would write differs, so
   a page whose numbers are already right is not re-laid out at all.

   Fired by the window when history.json moves (hostMessage `marks`,
   which is web_pages._check_covered's own 150ms stat). Standalone, with
   no window to tell it, it is fired on a slow timer instead so the page
   can still be compared side by side in a browser. */
/* **Every route says how long it took, and every later append says
   when it landed.** Written 3 September 2026 while chasing the owner's
   "in manhwa and movies pages the cards transition is a bit delayed":
   three different screen metrics were tried and all three were
   dominated by when the network answered rather than by anything the
   page did - a control run of the *same* build put Manhwa's settle at
   2.59s and then 3.58s. A screen measurement cannot separate those; a
   line saying "manhwa drawn in 41ms, batch of 6 at 2956ms" can, and it
   keeps saying it on his machine rather than only on a test rig.

   Two lines per route at most, so the log stays readable: the render,
   and each append with its size and its distance from the render. */
function sayRender(route, ms, rows) {
  tellHost({ action: 'diag', what: 'route drawn', route: route,
             ms: Math.round(ms), rows: rows });
}

function sayBatch(route, ms, rows, from) {
  tellHost({ action: 'diag', what: 'batch appended', route: route,
             ms: Math.round(ms), rows: rows, from: from });
}

let progressAt = -1;

function progressInto() {
  fetch('/api/progress').then(function (r) { return r.json(); })
    .then(function (live) {
      const stamp = (live.stamp || []).join(',');
      if (stamp === progressAt) return;
      progressAt = stamp;
      const savedWatch = new Set(live.saved || []);
      const savedRead = new Set(live.saved_read || []);
      const cards = page.querySelectorAll('[data-ptitle]');
      cards.forEach(function (card) {
        const id = card.dataset.pid || '';
        const title = card.dataset.ptitle || '';
        // **The card's own side decides which table it reads.** A key
        // can name two works - "one piece" is a manga he reads and an
        // anime he does not - so the answer carries the episode form
        // and the chapter form separately (server._progress_now) and
        // the card takes the one its type asks for. Reading the wrong
        // one is how a Discover anime card came to wear "Ch 1191".
        // **The saved colour, off the same answer.** A catalogue card
        // writes its meta line in accent when the title is already in
        // the library (server._grid_row's `saved`), and that is the one
        // mark on the card saying "you have this" - so it moves here
        // too rather than waiting for the page to be rebuilt.
        const reading = READING_KINDS.indexOf(
          (card.dataset.ptype || '').toLowerCase()) >= 0;
        const meta = card.querySelector('.m');
        if (meta && card.dataset.pgrid) {
          // Its own side of the split, for the reason in
          // server._saved_titles: the manga One Piece was putting the
          // accent on the anime's card.
          const has = (reading ? savedRead : savedWatch).has(title);
          if (meta.classList.contains('s') !== has) meta.classList.toggle('s', has);
        }
        if (card.dataset.psite) return;   // the site's name stays
        const marks = (reading ? live.read : live.marks) || {};
        let now = '';
        if (id && Object.prototype.hasOwnProperty.call(marks, id)) now = marks[id];
        else if (title && Object.prototype.hasOwnProperty.call(marks, title)) now = marks[title];
        else return;                 // nothing marked for this one
        const base = card.dataset.pbase || '';
        const sep = card.dataset.psep || '  ';
        // A status card keeps the number on its own line (.cnum) and
        // its .m is the status - so the two are written separately and
        // never into each other.
        const num = card.querySelector('.cnum, .schednum');
        if (num) {
          if (num.textContent !== now) num.textContent = now;
          return;
        }
        const line = card.querySelector('.histmeta') || card.querySelector('.m');
        if (!line) return;
        const text = [now, base].filter(Boolean).join(sep);
        if (line.textContent !== text) line.textContent = text;
      });
    })
    .catch(function () { /* the numbers on screen stay */ });
}


/* ---- the filter, back on the Watch and Read pages ------------------
   **The owner, 3 September 2026: "re-add the filter button and
   functionality to the watch and reading pages".**

   windows/tracker.py's own shape, in its own words: a button opening a
   choice of *All* plus the ticks that make sense for the page, beside a
   text field that narrows by name. Its ticks were type and status,
   because the Qt page listed the library; these pages list a catalogue,
   where the two facts a card carries are its name and whether it is
   already in the library - so those are the ticks, and Saved is the one
   that reads off the same accent the card already wears.

   The Saved page keeps the statuses, because there it is the library
   being listed and status is what its sections are grouped by.

   Filtering is done here, over the cards that are already drawn, and
   re-applied to every batch the scroll brings in - never as a request.
   A filter that went to the server would re-run a site sweep for a
   narrowing the page can do in a millisecond, and would lose the depth
   already scrolled in. */
let pageFilter = {open: false, text: '', pick: 'all', genres: [], sort: ''};

/* **How a catalogue may be ordered.** The owner, 4 September 2026: "in
   the watch, and read pages, add a list button on the right that change
   the sort, like last released, most watched, highest rate and so on
   and make the sort changes accordingly!"

   The empty key is the source's own order and stays the default: for a
   video medium that *is* "most watched" (Cinemeta's `top` catalog, which
   is what the page heading already calls it), and for a reading medium
   it is the site sweep's own ranking. Sorting happens over the cards in
   the document rather than by asking again, so it costs no request and
   applies to everything scrolled in as well.

   A row with nothing to sort on keeps its place behind the ones that
   have: the reading catalogues carry no year and no rating, so those two
   orders quietly do nothing there rather than shuffling the page into
   an arbitrary shape. */
const SORTS = [
  {key: '', label: 'Most Watched'},
  {key: 'released', label: 'Last Released'},
  {key: 'rating', label: 'Highest Rated'},
  {key: 'title', label: 'Name (A-Z)'},
];

function resetFilter() {
  pageFilter = {open: false, text: '', pick: 'all', genres: [], sort: ''};
}

function applyFilter(host) {
  const text = (pageFilter.text || '').trim().toLowerCase();
  const pick = pageFilter.pick || 'all';
  let shown = 0, total = 0;
  (host || page).querySelectorAll('[data-ptitle]').forEach(function (card) {
    total += 1;
    const name = card.dataset.ptitle || '';
    let ok = !text || name.indexOf(text) >= 0;
    /* **Any of the ticked genres, not all of them.** The Qt filter's
       groups worked this way too (tracker._toggle_filter builds a set
       and a row passes when its value is in it): ticking Romance and
       Comedy asks for either, which is what a reader means by it.
       Ticking none asks for everything. */
    if (ok && pageFilter.genres.length) {
      const mine = (card.dataset.pgenres || '').split('');
      ok = pageFilter.genres.some(function (g) { return mine.indexOf(g) >= 0; });
    }
    if (ok && pick !== 'all') {
      const meta = card.querySelector('.m');
      const saved = !!(meta && meta.classList.contains('s'));
      const status = (card.dataset.pstatus || '').toLowerCase();
      if (pick === 'saved') ok = saved;
      else if (pick === 'unsaved') ok = !saved;
      else ok = status === pick;
    }
    card.hidden = !ok;
    if (ok) shown += 1;
  });
  // Saved's Select All box means "everything showing", so what is
  // showing has just changed under it - see savedSelectInto.
  const settle = (host || page)._savedTick;
  if (settle) settle();
  savedGroupMarks(host || page);
  // A section whose every row is hidden goes with them, or the page is
  // a column of headings over nothing.
  (host || page).querySelectorAll('.row, .schedblock').forEach(function (block) {
    const rows = block.querySelectorAll('[data-ptitle]');
    block.hidden = rows.length > 0 &&
      Array.prototype.every.call(rows, function (c) { return c.hidden; });
  });
  /* **A filter brings cards into view, so their pictures are asked for.**
     lazyArt fills a picture when the sweep finds it near the viewport, and
     the sweep runs on scroll and resize - a tick that hides the first rows
     moves later ones up without either. Measured on the Collections tab, 9
     December 2026: Animation ticked, 57 of 262 shown, and every poster but
     the one already on screen stayed an empty frame 4s later. */
  queueLazySweep();
  const count = (host || page).querySelector('.fcount');
  if (count) {
    const narrowed = text || pick !== 'all' || pageFilter.genres.length;
    // **And whether more is still on its way.** A ticked genre the page
    // is short of goes and asks for more (pullGenre), which takes
    // seconds - and a count that reads "1 of 60" for eight of them
    // while the answer is in flight is the owner's report of 4
    // September 2026 about Romance on the Anime page.
    const pulling = count.dataset.pulling || '';
    count.textContent = narrowed
      ? shown + ' of ' + total + (pulling ? '  ·  ' + pulling : '')
      : (pulling || '');
  }
}

/* Order the cards in the grid. Stable, and by the card's own dataset -
   the numbers the server put there (server._grid_row) rather than by
   re-parsing the meta line, which is a display string.

   **A batch is added at the bottom, under every sort** - the owner, 9
   December 2026: "make all sorting types load the cards exactly same as
   Most Watched (Default)". This used to re-sort the whole grid on every
   batch, so under any order but the source's the new cards were slotted
   in above the one being looked at, and every node was moved, which
   denies Chromium's scroll anchoring the card it holds. Measured on
   Movies, one batch at a time: the card in view went down 1,517-3,219px
   (Last Released) and 1,959-3,234px (Name A-Z), two to four screens back
   up the page; Most Watched moved it -29 to -75px. So only `full` (a sort
   picked, the first draw) orders the whole grid; a batch orders only its
   own cards, among themselves, after the ones already drawn - which is
   all Most Watched ever did, since a new batch's `pord` is always the
   highest. `psorted` marks a card already placed. */
function applySort(host, full) {
  const grid = (host || page).querySelector('.grid');
  if (!grid) return;
  const key = pageFilter.sort || '';
  let cards = Array.prototype.slice.call(grid.children);
  if (!full) {
    cards = cards.filter(function (c) { return !c.dataset.psorted; });
  }
  if (!cards.length) return;
  cards.forEach(function (c) { c.dataset.psorted = '1'; });
  if (!key) {
    // Back to the order the source gave, which every card remembers.
    cards.sort(function (a, b) {
      return (+a.dataset.pord || 0) - (+b.dataset.pord || 0);
    });
  } else if (key === 'title') {
    cards.sort(function (a, b) {
      return (a.dataset.ptitle || '').localeCompare(b.dataset.ptitle || '');
    });
  } else {
    const field = key === 'released' ? 'pyear' : 'prating';
    cards.sort(function (a, b) {
      const x = +a.dataset[field] || 0, y = +b.dataset[field] || 0;
      // Rows with no number at all sit behind the ones that have one,
      // in their original order, rather than being flung to the top.
      if (!x && !y) return (+a.dataset.pord || 0) - (+b.dataset.pord || 0);
      if (!x) return 1;
      if (!y) return -1;
      return y - x || (+a.dataset.pord || 0) - (+b.dataset.pord || 0);
    });
  }
  const frag = document.createDocumentFragment();
  cards.forEach(function (c) { frag.appendChild(c); });
  grid.appendChild(frag);
  queueLazySweep();      // a sort moves other cards into view - see applyFilter
}

/* **Select, and delete what is picked** - the owner, 4 September 2026:
   "add a select button in saved to select multi then delete!".

   The shelves have had this since they were written (shelfInto), and it
   is deliberately the same thing here: Select on the right of the row
   the Filter button is on, a bar under it with the count, Select All and
   the bin, and a tick in the corner of every picked card. What differs
   is only where the rows live - a shelf has one flat grid, Saved is
   grouped by status and medium, so the ids are gathered across sections.

   The bar goes *after* the filter row and before the first section, so
   turning selection on does not move the grid sideways or reflow it. */
function savedSelectInto(parent, data) {
  const bar = parent.querySelector('.filterrow');
  if (!bar) return;
  /* **What Select All means is what is on screen.** The owner, 4
     September 2026: "when I put a filter on Watching in the saved page
     and check the select all box make it only select all appearing on
     the filter (Watching)."

     Read from the DOM at the moment the box is ticked, not from the
     payload: the filter hides cards with `hidden` (applyFilter) and the
     payload knows nothing about it, so ticking the box picked every
     saved title including the ones the filter had just taken off the
     page. The cards are drawn after this runs, which is why it is a
     function rather than a list. */
  const onScreen = function () {
    const out = [];
    parent.querySelectorAll('[data-pid]:not([hidden])').forEach(function (card) {
      if (card.dataset.pid) out.push(card.dataset.pid);
    });
    return out;
  };
  const pick = el('button', 'selbtn' + (savedState.selecting ? ' on' : ''),
                  savedState.selecting ? 'Done' : 'Select');
  pick.title = 'Pick several titles to remove';
  pick.addEventListener('click', function () {
    savedState.selecting = !savedState.selecting;
    savedState.picked.clear();
    go(currentRoute());
  });
  bar.appendChild(pick);
  if (!savedState.selecting) return;

  const strip = el('div', 'selbar');
  const n = savedState.picked.size;
  const count = el('span', 'selcount',
                   n + ' ' + (n === 1 ? 'title' : 'titles'));
  strip.appendChild(count);
  const all = el('label', 'selall');
  const tick = el('input');
  tick.type = 'checkbox';
  /* Ticked only when everything *showing* is picked - the same rule the
     box acts on, so it cannot say "all" about a page it did not fill.
     Read after this turn: the sections are drawn after this bar is, and
     applyFilter sets `hidden` after that again, so asking now would ask
     an empty page. */
  const settle = function () {
    const showing = onScreen();
    const size = savedState.picked.size;
    count.textContent = size + ' ' + (size === 1 ? 'title' : 'titles');
    bin.disabled = size === 0;
    tick.checked = showing.length > 0
      && showing.every(function (id) { return savedState.picked.has(id); });
  };
  parent._savedTick = settle;      // applyFilter calls it when the page changes
  parent._savedSync = settle;      // and every pick, which redraws nothing
  setTimeout(settle, 0);
  tick.addEventListener('change', function () {
    savedState.picked = tick.checked ? new Set(onScreen()) : new Set();
    // Same reason as a single pick: repaint the marks, keep the scroll.
    parent.querySelectorAll('[data-pid]').forEach(function (card) {
      const on = savedState.picked.has(card.dataset.pid);
      card.classList.toggle('picked', on);
      const box = card.querySelector('.spick');
      if (box) box.classList.toggle('on', on);
    });
    settle();
  });
  all.appendChild(tick);
  all.appendChild(el('span', null, 'Select All'));
  strip.appendChild(all);
  const bin = el('button', 'binbtn', '');            // Delete
  bin.title = 'Remove the picked titles from Saved';
  /* **Change Status for everything picked** - the owner, 10 December
     2026: "when selected add change status to make it watching or to be
     watched or whatever". The side's statuses, the right-click menu's
     list. Collections too since 12 December 2026 ("there is no change status
     on select mode on the saved page on collections"): a status set by hand
     is stored beside the saved collection (film_collections.set_status). */
  if (data.kind === 'saved' && data.tab !== 'custom') {
    const change = el('select', 'statusbox');
    change.appendChild(el('option', null, 'Change Status'));
    change.options[0].value = '';
    (data.statuses || []).forEach(function (st) {
      const opt = el('option', null, st);
      opt.value = st;
      change.appendChild(opt);
    });
    change.addEventListener('change', function () {
      const status = change.value;
      const ids = Array.from(savedState.picked);
      if (!status || !ids.length) { change.value = ''; return; }
      fetch('/api/saved_status?tab=' + encodeURIComponent(data.tab || 'watch') +
            '&sub=' + encodeURIComponent(data.sub || '') +
            '&status=' + encodeURIComponent(status) +
            '&ids=' + encodeURIComponent(ids.join('|')))
        .then(function () {
          savedState.selecting = false;
          savedState.picked.clear();
          go(currentRoute(), { quiet: true });
        });
    });
    strip.appendChild(change);
  }
  bin.disabled = n === 0;
  bin.addEventListener('click', function () {
    // Qt owns the question and the write - it is several entries out of
    // a file, which is storage's rules, not the page's.
    tellHost({ action: 'saved', do: 'delete', tab: data.tab || 'watch', sub: data.sub || '',
               ids: Array.from(savedState.picked) });
    /* **And selection ends here, not when the answer comes back.**
       The host asks its question and then redraws this page; measured on
       the frozen build, the redraw landed while `selecting` was still on
       and drew a bar counting two titles that were already gone. Leaving
       select mode as the request goes is both honest - there is nothing
       picked any more - and the state the page comes back in whether the
       question is answered yes or no. */
    savedState.selecting = false;
    savedState.picked.clear();
  });
  strip.appendChild(bin);
  parent.appendChild(strip);
}

function filterInto(parent, data, picks) {
  const bar = el('div', 'filterrow');
  const button = el('button', 'pill2' + (pageFilter.open ? ' on' : ''),
                    '☷  Filter');
  button.title = 'Filter this page';
  const box = el('div', 'filterrow');
  box.style.display = pageFilter.open ? 'flex' : 'none';
  const field = el('input');
  field.type = 'search';
  field.placeholder = 'Filter by name';
  field.value = pageFilter.text || '';
  field.addEventListener('input', function () {
    pageFilter.text = field.value;
    applyFilter(parent);
  });
  box.appendChild(field);
  picks.forEach(function (p) {
    const pill = el('button', 'pill2' + (p.key === pageFilter.pick ? ' on' : ''),
                    p.label);
    pill.addEventListener('click', function () {
      pageFilter.pick = p.key;
      box.querySelectorAll('.pill2').forEach(function (n) {
        n.classList.toggle('on', n === pill);
      });
      applyFilter(parent);
    });
    box.appendChild(pill);
  });
  box.appendChild(el('span', 'fcount', ''));
  /* **Sort and Clear All live on the always-visible row, and Sort is
     the one on the end.** The owner, 4 September 2026: "make the sort
     list in watch/read pages appear even when I did not press the
     filter button, and exchange its place with the Clear All button!"

     They were inside `box`, which is the panel the Filter button opens -
     so changing the order of a page meant opening a filter first, and
     the sort is not a filter. `bar` is the row the Filter button itself
     sits on and is never hidden. Clear All keeps its place beside the
     button whose ticks it clears; Sort goes to the right-hand end. */
  if (data.kind === 'grid' || data.kind === 'collections') {
    const sortWrap = el('label', 'sortpick');
    sortWrap.appendChild(el('span', null, 'Sort:'));
    const sel = el('select');
    SORTS.forEach(function (s) {
      const opt = el('option', null, s.label);
      opt.value = s.key;
      if (s.key === (pageFilter.sort || '')) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener('change', function () {
      pageFilter.sort = sel.value;
      applySort(parent, true);
      applyFilter(parent);
    });
    sortWrap.appendChild(sel);
    parent._sortWrap = sortWrap;
  }
  /* **And a way out of every tick at once.** The owner, 4 September
     2026: "add a button Clear All to clear (uncheck) all filters
     checked." Clears the ticks, the name box and the Saved/Not-saved
     pill together - "all filters checked" is all of them, and leaving
     one of the three behind is the surprise this exists to avoid.

     **Named in full, shown with the ticks, and on the left**, all three
     the same day: "make the Clear All Filters button only appears when
     Filter is pressed like the checkboxes, and change its position to
     be on the left side not the right side!". So it lives in `box` -
     the panel the Filter button opens - at the head of it, while Sort
     stays on the always-visible row, because a sort is not a filter. */
  const clear = el('button', 'pill2 clearall', 'Clear All Filters');
  clear.title = 'Clear every filter on this page';
  clear.addEventListener('click', function () {
    pageFilter.text = '';
    pageFilter.pick = 'all';
    pageFilter.genres = [];
    field.value = '';
    box.querySelectorAll('.pill2').forEach(function (n) {
      n.classList.toggle('on', n.textContent === 'All');
    });
    const gbox = parent._genreBox;
    if (gbox) {
      gbox.querySelectorAll('input').forEach(function (t) { t.checked = false; });
      gbox.querySelectorAll('.gpick').forEach(function (t) {
        t.classList.remove('on');
      });
    }
    applyFilter(parent);
  });
  box.insertBefore(clear, box.firstChild);
  if (parent._sortWrap) { bar.appendChild(parent._sortWrap); parent._sortWrap = null; }
  parent.appendChild(bar);
  parent.appendChild(box);

  /* The genres this page actually holds, as checkboxes. Built from the
     cards rather than from a fixed list, so a page only ever offers a
     tick that can match something - and rebuilt when a scroll batch
     brings a genre the page did not have (see refreshGenres). */
  const genreBox = el('div', 'genrebox');
  genreBox.style.display = pageFilter.open ? 'flex' : 'none';
  parent.appendChild(genreBox);
  parent._genreBox = genreBox;
  parent._filterData = data;
  refreshGenres(parent);

  button.addEventListener('click', function () {
    pageFilter.open = !pageFilter.open;
    button.classList.toggle('on', pageFilter.open);
    box.style.display = pageFilter.open ? 'flex' : 'none';
    genreBox.style.display = pageFilter.open ? 'flex' : 'none';
    if (pageFilter.open) field.focus();
  });
  // First on the row, whatever was appended to it above: the handler
  // needs `box` and `genreBox`, which are built after Clear All and
  // Sort, so the button is made early and put in its place here.
  bar.insertBefore(button, bar.firstChild);
}

function refreshGenres(host) {
  host = host || page;
  const box = host._genreBox;
  if (!box) return;
  const seen = {};
  host.querySelectorAll('[data-pgenres]').forEach(function (card) {
    (card.dataset.pgenres || '').split('').forEach(function (g) {
      if (g) seen[g] = (seen[g] || 0) + 1;
    });
  });
  /* **The medium's own genre list, not only what happens to be
     loaded.** The owner, 4 September 2026: "add to the watch and read
     pages genres in the filter, like add to anime filter: Romance and
     other genres." Built from the rows alone, Anime offered the six its
     thirty cached rows named and Romance was not one of them.
     `genrechoices` is the vocabulary the app browses by
     (server.WATCH_GENRES / READ_GENRES); the rows can still add a tag
     the list does not carry, which is how a reading page keeps Isekai. */
  const offered = ((host._filterData || {}).genrechoices || []);
  offered.forEach(function (g) { if (!(g in seen)) seen[g] = 0; });
  /* **A fixed order, so the ticks stop moving under the pointer.** The
     owner, 4 September 2026: "whenever while I am selecting Romance or
     any in filter and more cards load, the filters checkbox move
     around!!!". This sorted by how many cards carried each genre, and a
     ticked genre goes and fetches more of itself (pullGenre) - so every
     batch that landed re-ranked the row and the box he was aiming at
     was somewhere else. Popularity is not worth a moving target.

     The medium's own vocabulary first, in the order the server lists it
     (server.WATCH_GENRES / READ_GENRES), then anything the rows added
     that the list does not carry, alphabetically. Neither of those
     changes as cards arrive, so the `dataset.names` check below now
     really does mean "nothing new" and the boxes are not rebuilt at
     all - which is also what stops a half-clicked tick being replaced
     mid-click. */
  const extra = Object.keys(seen).filter(function (g) {
    return offered.indexOf(g) < 0;
  }).sort(function (a, b) { return a.localeCompare(b); });
  const names = offered.concat(extra).slice(0, offered.length ? 40 : 24);
  if (box.dataset.names === names.join('|')) return;   // nothing new
  box.dataset.names = names.join('|');
  box.innerHTML = '';
  names.forEach(function (name) {
    const tag = el('label', 'gpick' + (pageFilter.genres.indexOf(name) >= 0 ? ' on' : ''));
    const tick = el('input');
    tick.type = 'checkbox';
    tick.checked = pageFilter.genres.indexOf(name) >= 0;
    tick.addEventListener('change', function () {
      const at = pageFilter.genres.indexOf(name);
      if (tick.checked && at < 0) pageFilter.genres.push(name);
      else if (!tick.checked && at >= 0) pageFilter.genres.splice(at, 1);
      tag.classList.toggle('on', tick.checked);
      applyFilter(host);
      if (tick.checked) pullGenre(host, name);
    });
    tag.appendChild(tick);
    tag.appendChild(el('span', null, name));
    box.appendChild(tag);
  });
}


/* **A ticked genre the page has little of asks for it.** The tick list
   offers the whole vocabulary, so most of it matches nothing on a page
   holding thirty cached rows - and a tick that can only ever answer
   "nothing" is worse than no tick. The genre route is the same source
   the genre page uses, so this is that page's rows merged into this
   one, deduped by title, and the filter re-applied over the result.

   Once per genre per page, and only when the page is genuinely short of
   it: a catalogue scrolled deep already has plenty and does not need a
   request to prove it. */
/* How many rows of a ticked genre are worth showing before the walk
   stops, how many batches it may take to get there, and how long it may
   spend trying. A tick is a press he is watching, so all three are
   deliberately small - the point is that the count grows past "1" while
   he looks at it, not that the catalog is exhausted. Measured 4
   September 2026: one /api/genre page of Romance answers 14 anime out
   of 73 rows in 2.3s, and each further /api/more batch is 0.5-3s. */
const GENRE_WANT = 30;
const GENRE_PULL_BATCHES = 4;
const GENRE_PULL_BUDGET_MS = 14000;
const GENRE_PENDING_BUDGET_MS = 20000;
const GENRE_PENDING_POLL_MS = 700;

function pullGenre(host, name) {
  const data = host._filterData || {};
  const grid = host.querySelector('.grid');
  if (!grid || !data.genrechoices) return;
  // The Collections tab filters its own cards; a genre page's films
  // merged into it would be films among collections.
  if (data.kind === 'collections') return;
  host._pulled = host._pulled || {};
  if (host._pulled[name]) return;

  function matching() {
    let n = 0;
    host.querySelectorAll('[data-pgenres]').forEach(function (c) {
      if ((c.dataset.pgenres || '').split('').indexOf(name) >= 0) n += 1;
    });
    return n;
  }
  if (matching() >= GENRE_WANT) return;
  host._pulled[name] = true;
  const stamp = token;
  /* **Asked of the document, every time, not of a set taken once.** The
     owner, 4 September 2026, with a picture of the Romance filter: Ouran
     High School Host Club, Blue Box, Hi Score Girl, Lovely Complex,
     Orange and Takagi-san each on screen **twice**.

     This walk ran against a snapshot of the titles that were on the page
     when the tick was pressed - and while it runs, the page's own
     scroll top-up (moreOnScroll) and the catalogue's live batch
     (liveBrowse) are appending as well. Neither knew about the other's
     rows, so the same title arrived down two paths and both let it in.
     Reading the grid at the moment of the append is the only answer
     that cannot go stale, and it costs one walk of the cards per batch
     against a request that took seconds. */
  const known = function () { return drawnTitles(host); };
  const medium = 'genre:' + name + ':' + (data.genrereading ? '1' : '0')
                 + ':' + (data.genrekind || 'all');

  /* **Say it is still looking.** The owner, 4 September 2026: "in the
     anime page, when I select Romance in the filter it does show only 1
     anime, while there are more as romance!". Photographed on the
     frozen build that day: two seconds after the tick the count read
     **"1 of 60"** with a single card under it, and ten seconds after it
     read "14 of 73" - so the answer was coming and nothing on screen
     said so. A count that is quietly wrong for eight seconds is the
     thing he reported, not the count it settles on. */
  const count = host.querySelector('.fcount');
  const say = function (text) { if (count) count.dataset.pulling = text; };
  say('looking for more ' + name + '...');
  applyFilter(host);

  function absorb(rows) {
    const seen = known();
    const fresh = (rows || []).filter(function (r) {
      const key = (r.title || '').trim().toLowerCase();
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    if (fresh.length) {
      const frag = document.createDocumentFragment();
      fresh.forEach(function (r) { frag.appendChild(gridCard(r)); });
      grid.appendChild(frag);
      refreshGenres(host);
      applySort(host);
    }
    applyFilter(host);
    return fresh.length;
  }

  /* **And keep asking until there are enough of them.** One
     `/api/genre` page answered 14 Romance anime out of 73 rows, because
     Cinemeta files anime as *series with genre=Anime* and the wanted
     genre has to be applied to the rows afterwards
     (rules/integrations.md) - so a page of 50 holds a handful of any one
     genre. The route already hands back its own cursor and `/api/more`
     continues from it, which is what the genre page's own scroll uses;
     this is that walk, run until the tick has something worth showing.

     Bounded three ways, because this is a tick he just pressed: a
     target count, a batch cap, and a wall clock. A dry batch stops it
     for good - the catalog has run out and asking again cannot help. */
  /* **The clock starts when the walk does.** Measured on the frozen
     build, 4 September 2026: the first /api/genre for Romance is 2s
     warm and **10s cold**, and starting the budget at the tick meant a
     cold page had already spent it before the first continuation could
     run - so the count stopped at 14 exactly as it had before. There is
     nothing to protect against here anyway: rows are on screen and the
     count says it is still looking, which is what rule 7 asks for. */
  let until = 0;
  let batches = 0;
  function step(skip) {
    if (!until) until = Date.now() + GENRE_PULL_BUDGET_MS;
    fetch('/api/more?medium=' + encodeURIComponent(medium) +
          '&have=0&skip=' + skip)
      .then(function (r) { return r.json(); })
      .then(function (found) {
        if (stamp !== token || !grid.isConnected) return;
        const added = absorb(found.rows);
        batches += 1;
        const next = found.skip || 0;
        /* **A batch of nothing new is not the end.** Measured 4
           September 2026: consecutive Romance batches overlapped almost
           completely until the server's cursor was fixed, and even now
           a batch can be all duplicates while the next one is not. What
           says "there is no more" is the source answering *no rows at
           all*, or its cursor refusing to advance - both of which stop
           this loop below. */
        /* **A reading batch still classifying is not dry either.** The
           genre sweep answers early now (discover.reading_genre_sites,
           the same budget the medium sweep has) and says how many
           titles are still being asked about; while that is above zero
           an empty batch, a stalled cursor and the batch cap all mean
           "not yet", and only the wall clock - a longer one, since the
           verdicts arrive at MangaDex's pace - ends the walk. */
        const pending = found.pending || 0;
        if (pending) until = Math.max(until, Date.now() + GENRE_PENDING_BUDGET_MS);
        if (matching() < GENRE_WANT && Date.now() < until
            && (pending || ((found.rows || []).length
                            && batches < GENRE_PULL_BATCHES && next > skip))) {
          say('looking for more ' + name + '...');
          // A kind still running on the server answers "not yet" in a
          // few milliseconds; asking again at once was a busy loop.
          const later = Math.max(next, skip);
          if (pending && !added) setTimeout(function () { step(later); }, GENRE_PENDING_POLL_MS);
          else step(later);
          return;
        }
        say('');
        applyFilter(host);
      })
      .catch(function () { say(''); applyFilter(host); });
  }

  fetch('/api/genre?name=' + encodeURIComponent(name) +
        '&reading=' + (data.genrereading ? '1' : '0') +
        '&tab=' + encodeURIComponent(data.genrekind || 'all'))
    .then(function (r) { return r.json(); })
    .then(function (found) {
      if (stamp !== token || !grid.isConnected) return;
      absorb(found.rows);
      if (matching() < GENRE_WANT && (found.skip || 0) > 0) {
        step(found.skip);
      } else {
        say('');
        applyFilter(host);
      }
    })
    .catch(function () { say(''); applyFilter(host); });
}



/* Every title already drawn on this page, read at the moment of the
   append. Three things append to one grid - the scroll top-up, the
   catalogue's live batch, and a ticked genre's own walk - and each used
   to keep a private set built when it started, so a title reaching two
   of them landed twice. That is the doubled Ouran / Blue Box / Hi Score
   Girl / Lovely Complex / Orange / Takagi-san the owner photographed on
   4 September 2026. */
function drawnTitles(host) {
  const out = new Set();
  (host || page).querySelectorAll('[data-ptitle]').forEach(function (c) {
    out.add(c.dataset.ptitle);
  });
  return out;
}

/* **Load more, as the Qt page does it.** The owner, 22 August 2026:
   "make it always load more when the user scrolls down" - and these
   pages never had it, so a medium showed whatever the cache held and
   stopped. tracker._maybe_load_more_category is the same idea on the
   other side of the same server call.

   One batch at a time, and stopped for good once two batches in a row
   bring nothing new: the video catalogues page for hundreds of rows but
   the reading sweeps genuinely run out, and asking a dry source on every
   wheel notch would be a request per scroll for ever. Two rather than
   one because a single Cinemeta timeout answers [] and that is not the
   same as being finished (tracker's own note). */
const MORE_MARGIN_PX = 900;

/* **A page opening is not a page being scrolled, and the top-up used to
   land in the middle of it.** The owner, 3 September 2026: "in manhwa
   and movies pages the cards transition is a bit delayed than the other
   watch and read pages, fix it."

   Measured that day on the build he tested, driving the frozen exe from
   outside and scoring a band of screen against where the run ends up
   (scratchpad/repro2.py): the first cards are inked at 0.26-0.31s on
   every one of the six medium rows, and then the picture goes on
   changing - Movies 0.30s, Series 0.26s, Anime 0.30s, Manga 0.30s,
   Manhua 0.57s and **Manhwa 3.56s**.

   The 3.5s is this function. The cached catalogue is 30-41 rows, which
   is shorter than the viewport plus MORE_MARGIN_PX, so `pull()` fired
   the instant the page was drawn - and one `/api/more` batch for a
   reading medium is a whole-sites sweep: measured on his own sites,
   Manhwa's first batch is **13.08s and 60 rows**, then 94 rows every
   2.5-4.8s; Movies' is 30 rows every 0.7-5.8s. So sixty cards were
   appended into a grid the eye was still arriving at, and the batch
   after it 60ms later.

   Nothing about the fetch is wrong - the depth is wanted, and rule 7
   says show what there is and fill the rest in. What was wrong is
   *when*: the fill has to start after the opening has landed, not
   inside it. So the first pull waits for the page to be quiet, and the
   re-arm after a batch is a fifth of a second rather than 60ms. A page
   the user is actually scrolling never sees either delay: `settling()`
   is false the moment the route has been on screen for SETTLE_MS.

   Quiet is measured, not assumed: the route's own age. A transition is
   180-300ms of animation plus the first paint, and a batch that lands
   after it is an append below the fold like any other. */
const SETTLE_MS = 450;
let routeAt = 0;

function settling() {
  return performance.now() - routeAt < SETTLE_MS;
}

// `stamp`, not `token`: the parameter used to be called `token` and so
// shadowed the module-level counter of that name, while the body tested
// `mine !== token` - and `mine` is a const local to go(). That is a
// ReferenceError on the first line of pull(), thrown before a single
// batch was ever asked for, which is why these pages loaded nothing more
// however far they were scrolled.
function moreOnScroll(data, host, grid, stamp) {
  if (!data.browse) return;
  // The source's own cursor when the server states one: a video genre
  // page is two Cinemeta catalogs (series and movies) paged from one
  // skip, so its first page of 100 rows sits at cursor 50, not 100 -
  // taking the row count there skipped the second fifty of each.
  let skip = (typeof data.skip === 'number') ? data.skip
                                             : (data.rows || []).length;
  let busy = false;
  // **A kind still running on the server is pulled without a scroll.**
  // A video genre answers with series and movies while the anime kind
  // walks its pages (server._genre_video), and says so in `pending`;
  // the walk's rows then arrive here, on their own timer, wherever the
  // page is scrolled to.
  let pending = data.pending || 0;

  /* **A ticked genre pulls its own route, not the medium's.** The
     owner, 8 September 2026: "the first grid load when applied the
     filter is good but when I scroll down to load more, it loads super
     slow". The tick's first screenful comes from the genre route, which
     answers out of the catalogue index and walks LOCAL_GENRE_PAGES
     catalogue pages at a time - but the *scroll* went on asking the
     medium for its next thirty unfiltered rows, of which a sparse genre
     matches one or two. Measured on his data: the Anime page's Sport
     tick has 5 rows in the whole first walk, so filling a screen that
     way costs a Cinemeta page per card. Scrolling now continues the
     same route the tick opened.

     A cursor and a dry count per route, because the two are different
     walks: unticking must not resume the genre's cursor on the medium,
     and a genre that has run out must not stop the medium's own
     scrolling when the tick comes off. */
  const skips = {};
  const dries = {};

  function routeNow() {
    const ticked = (data.genrechoices && pageFilter.genres.length)
                   ? pageFilter.genres[0] : '';
    if (!ticked) return { key: data.browse, medium: data.browse };
    return { key: 'genre:' + ticked,
             medium: 'genre:' + ticked + ':'
                     + (data.genrereading ? '1' : '0') + ':'
                     + (data.genrekind || 'all') };
  }

  function pull() {
    if (busy || stamp !== token) return;
    const route = routeNow();
    if (!(route.key in skips)) {
      skips[route.key] = route.key === data.browse ? skip : 0;
    }
    if ((dries[route.key] || 0) >= 2) return;
    if (!pending
        && host.scrollHeight - host.scrollTop - host.clientHeight > MORE_MARGIN_PX) return;
    if (settling()) { setTimeout(pull, SETTLE_MS); return; }
    busy = true;
    // `have` is what the page is already showing, counted now - the
    // reading branch of _more_browse widens its sweep by it, and a
    // count taken when the page opened goes stale the moment anything
    // else appends (see drawnTitles).
    fetch('/api/more?medium=' + encodeURIComponent(route.medium) +
          '&have=' + drawnTitles(host).size + '&skip=' + skips[route.key])
      .then(function (r) { return r.json(); })
      .then(function (batch) {
        if (stamp !== token) return;
        skips[route.key] = batch.skip || skips[route.key];
        if (route.key === data.browse) skip = skips[route.key];
        pending = batch.pending || 0;
        const seen = drawnTitles(host);
        const fresh = (batch.rows || []).filter(function (r) {
          const key = (r.title || '').trim().toLowerCase();
          if (!key || seen.has(key)) return false;
          seen.add(key);
          return true;
        });
        // A reading sweep answers before every title has a medium and
        // says how many are still being classified (server._more
        // `pending`); a batch with nothing new is only "dry" once that
        // count is zero, or a cold device's page would stop asking two
        // batches into a minute-long classification.
        if (!fresh.length) {
          if (!batch.pending) dries[route.key] = (dries[route.key] || 0) + 1;
          return;
        }
        dries[route.key] = 0;
        const frag = document.createDocumentFragment();
        fresh.forEach(function (r) { frag.appendChild(gridCard(r)); });
        grid.appendChild(frag);
        sayBatch(currentRoute(), performance.now() - routeAt, fresh.length,
                 'more');
        refreshGenres(host);
        applySort(host);
        applyFilter(host);
      })
      .catch(function () { dries[route.key] = (dries[route.key] || 0) + 1; })
      .then(function () {
        busy = false;
        // The batch may not have filled the viewport - ask again rather
        // than waiting for a scroll that will not come. A fifth of a
        // second, not 60ms: a reading batch is 94 cards and appending
        // them sixteen times a second is a grid re-laid out under the
        // pointer for as long as the sweep keeps answering (see
        // SETTLE_MS above for the measurement). Slower while a kind is
        // still running on the server: its rows land when they land.
        setTimeout(pull, pending ? 700 : 200);
      });
  }

  // One listener per host, not one per visit: the previous page's pull
  // stays attached otherwise (its stamp check makes it a no-op, but a
  // session of catalogue visits stacked them up).
  if (host._morePull) host.removeEventListener('scroll', host._morePull);
  host._morePull = pull;
  host.addEventListener('scroll', pull, { passive: true });
  pull();
}

/* A medium's catalogue is a whole-sites sweep - measured 3.5s on a good
   day and 36.4s on a bad one - so the cache is drawn first and this
   fills in behind it, which is rule 7's "show what there is".

   **It may only append.** tracker._on_category_results pays for this
   lesson twice over: the sweep's row order depends on which sites
   answered this minute, so a refresh that redraws the grid swaps the
   titles under the cards the user is looking at, and one that replaces
   it wholesale cut a live grid from 60 cards to 30 and clamped the
   scroll position mid-scroll. Nothing already on screen moves; the grid
   only grows at the bottom. */
function liveBrowse(data, page, grid, stamp) {
  if (!data.browse) return;
  fetch('/api/browse?medium=' + encodeURIComponent(data.browse))
    .then(function (r) { return r.json(); })
    .then(function (live) {
      if (stamp !== token) return;              // a later click won
      const key = function (r) { return (r.title || '').trim().toLowerCase(); };
      let fresh = (live.rows || []).filter(function (r) { return !!r.title; });
      if (!fresh.length) return;
      // Held until the opening has landed, for the reason written above
      // SETTLE_MS: Movies' sweep answers in about a second, which is
      // inside the transition, and thirty cards appended there is the
      // grid re-laying out while it is being looked at.
      const apply = function () {
        if (stamp !== token || !grid.isConnected) return;
        // Read here rather than above: this call is held for SETTLE_MS
        // and the scroll top-up can append inside that wait.
        const have = drawnTitles(page);
        fresh = fresh.filter(function (r) { return !have.has(key(r)); });
        if (!fresh.length) return;
        const frag = document.createDocumentFragment();
        fresh.forEach(function (r) { frag.appendChild(gridCard(r)); });
        grid.appendChild(frag);
        sayBatch(currentRoute(), performance.now() - routeAt, fresh.length,
                 'live');
        refreshGenres(page);
        applySort(page);
        applyFilter(page);
        const note = page.querySelector('header p.pnote');
        if (note) note.textContent = data.note;
        const empty = page.querySelector('.empty');
        if (empty) empty.remove();
      };
      if (settling()) setTimeout(apply, SETTLE_MS);
      else apply();
    })
    .catch(function () { /* the cached catalogue stays */ });
}

/* ---- sideways gestures on a row -----------------------------------
   Chromium's own curve, so a row moves the way the page does:
   cc::ScrollOffsetAnimationCurve times a scroll as
   clamp(14 - |delta| / 60, 6, 12) sixtieths of a second and eases it
   with cubic-bezier(0.42, 0, 0.58, 1). */
function bezier(x1, y1, x2, y2) {
  const ax = 3 * x1 - 3 * x2 + 1, bx = 3 * x2 - 6 * x1, cx = 3 * x1;
  const ay = 3 * y1 - 3 * y2 + 1, by = 3 * y2 - 6 * y1, cy = 3 * y1;
  const atX = t => ((ax * t + bx) * t + cx) * t;
  const slope = t => (3 * ax * t + 2 * bx) * t + cx;
  return function (x) {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let t = x;
    for (let i = 0; i < 5; i++) {
      const d = slope(t);
      if (Math.abs(d) < 1e-6) break;
      const err = atX(t) - x;
      if (Math.abs(err) < 1e-6) break;
      t -= err / d;
    }
    t = Math.min(1, Math.max(0, t));
    return ((ay * t + by) * t + cy) * t;
  };
}

const EASE = bezier(0.42, 0, 0.58, 1);

function sideScroller(node) {
  let raf = 0, from = 0, to = 0, began = 0, span = 0;
  function step(now) {
    const done = Math.min(1, (now - began) / span);
    node.scrollLeft = from + (to - from) * EASE(done);
    raf = done < 1 ? requestAnimationFrame(step) : 0;
  }
  const ease = function (delta) {
    const base = raf ? to : node.scrollLeft;
    const limit = node.scrollWidth - node.clientWidth;
    const wanted = Math.max(0, Math.min(limit, base + delta));
    if (wanted === node.scrollLeft && !raf) return false;
    span = Math.min(12, Math.max(6, 14 - Math.abs(wanted - node.scrollLeft) / 60))
           / 60 * 1000;
    from = node.scrollLeft; to = wanted; began = performance.now();
    if (!raf) raf = requestAnimationFrame(step);
    return true;
  };
  /* A finger takes the row from wherever the ease has it. `step` writes
     an absolute scrollLeft every frame, so left running it undoes each
     native scroll the finger makes under it - the first event of every
     swipe starts one (it arrives alone, so it reads as a tick). */
  ease.stop = function () {
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
  };
  return ease;
}

page.addEventListener('wheel', function (e) {
  if (e.ctrlKey) return;
  const strip = e.target.closest ? e.target.closest('.strip') : null;
  const sideways = e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY);
  if (!strip || !sideways) return;         // the page's wheel is the browser's
  if (strip.scrollWidth <= strip.clientWidth + 1) return;
  /* **A finger scrolls the row itself; the ease is for a wheel.**
     sideScroller eases 6-12 frames toward a target, which is exactly
     what one wheel tick needs and exactly wrong for a stream of small
     ones - a touchpad's swipe re-aimed it every ~10ms and the row
     lagged the finger and drifted after it. `.strip` is `overflow-x:
     auto`, so simply not taking the event hands the row to Chromium's
     own compositor. Which of the two this is, is a question about
     cadence and not size - see sidewaysIsFinger. A line-mode wheel
     (deltaMode) is left to the browser for the same reason it is there
     in the vertical handler. */
  if (e.deltaMode !== 0) return;
  const delta = e.shiftKey ? e.deltaY : e.deltaX;
  const now = performance.now();
  const verdict = sidewaysIsFinger(delta, now);
  let took = false;
  if (!verdict.finger) {
    if (!strip._side) strip._side = sideScroller(strip);
    if (strip._side(delta)) { e.preventDefault(); took = true; }
  } else if (strip._side) {
    strip._side.stop();
  }
  /* **The page says what it was handed.** Neither of his two reports
     could be reproduced on this machine - it has no precision touchpad
     and no tilt wheel - and a rule about cadence cannot be tuned
     against a device nobody here has. This line is the instrument:
     dx, the gap since the last sideways event, and what was done with
     it. Throttled like the glide's own trail, and only while a strip is
     actually under the pointer, so ordinary use writes nothing. */
  if (now - sideTold > 250) {
    sideTold = now;
    tellHost({ action: 'diag', what: 'side wheel', dx: Math.round(delta),
               gap: Math.round(verdict.gap), finger: verdict.finger ? 1 : 0,
               uniform: verdict.uniform ? 1 : 0, trail: verdict.trail,
               mode: e.deltaMode, dy: Math.round(e.deltaY),
               took: took ? 1 : 0, shift: e.shiftKey ? 1 : 0,
               left: Math.round(strip.scrollLeft),
               width: strip.scrollWidth, client: strip.clientWidth,
               route: location.hash });
  }
}, { passive: false });

/* ---- the scrollbar -------------------------------------------------
   **The browser's own, deliberately.** This file used to draw one and
   ease the content toward the pointer, because his mouse reports at
   ~125Hz against 238Hz of frames and snapping straight to it stepped.
   Every version of that follower traded stepping for lag or lag for
   stepping, and the last one the owner described as "a bad delay in the
   dragging scrollbar method".

   Chromium has already solved this and drags with no interpolation at
   all. `::-webkit-scrollbar` in app.css gives it the app's colours, so
   nothing is lost but the code - and with it the pointer-pace estimate,
   the frame-length estimate and the thumb layout that had to be kept in
   step with the page. */

/* ---- start -------------------------------------------------------- */
if (EMBED) document.body.classList.add('embed');
else {
  // Standalone, the page draws its own two rows so it can be opened in a
  // browser and compared side by side. Embedded, Qt owns the sidebar.
  const brand = el('div'); brand.id = 'brand';
  brand.appendChild(el('span', null, '▲'));
  brand.appendChild(el('b', null, 'Atomic'));
  rail.appendChild(brand);
  [['home', 'Home'], ['discover', 'Discover']].forEach(function (row) {
    const item = el('div', 'nav');
    item.dataset.route = row[0];
    item.appendChild(el('span', null, row[1]));
    item.addEventListener('click', function () {
      rail.querySelectorAll('.nav').forEach(function (n) {
        n.classList.toggle('on', n === item);
      });
      go(row[0]);
    });
    rail.appendChild(item);
  });
}
// **The hash is how the host changes pages.** WebTrackerPage points the
// view at #movies, #manhwa and so on, and a URL that differs only in its
// fragment is a *same-document* navigation - Chromium fires hashchange
// and never reloads, so without this the router runs once and the page
// stays on whatever it first drew. That is what left a converted
// watch/read page blank while the view itself reported loaded, visible
// and uncovered.
function currentRoute() {
  return (location.hash || '#home').slice(1) || 'home';
}

addEventListener('hashchange', function () { go(currentRoute()); });
/* Full screen, as the page can tell it: the document is exactly the
   screen. A maximised window is shorter by the taskbar. Read on every
   resize, so the reader's drag region (app.css .rbar) switches off and
   on with F11. */
function markFullscreen() {
  const fs = Math.abs(innerWidth - screen.width) < 2 && Math.abs(innerHeight - screen.height) < 2;
  document.body.classList.toggle('fs', fs);
}
addEventListener('resize', markFullscreen);
markFullscreen();
go(currentRoute());

/* Embedded, the window says when the marks moved - it is already
   stat()ing history.json every 150ms to decide whether this view may
   paint (web_pages._check_covered), so there is nothing to poll.
   Standalone, there is no window, and the page is opened in a browser
   to be compared with the app side by side - so it asks for itself, at
   a rate that is a comparison aid rather than a mechanism. */
if (!EMBED) setInterval(progressInto, 1500);

/* ---- Every dropdown is ours, not Chromium's (19 October 2026) --------
   The owner, with a picture of the Sort list: "change all lists to
   rounded edges instead of the sharp and make the cursor hover finger
   pointing, do that to all lists in the app". A <select>'s popup is drawn
   by the browser outside the page - no CSS reaches its corners or its
   cursor - so the native popup is never let open: a press (or the keys
   that open one) is taken here and this list is drawn instead. The
   <select> stays the source of truth; a pick sets its value and fires
   the same `change` the code that built it already listens for, so no
   builder of a select needed to change - sort boxes, the reader's
   chapter and font pickers, every one. */
let dropMenu = null;

function closeDrop() {
  if (!dropMenu) return;
  const menu = dropMenu;
  dropMenu = null;
  menu.classList.remove('open');
  setTimeout(function () { menu.remove(); }, 140);
}

function openDrop(sel) {
  closeDrop();
  const box = sel.getBoundingClientRect();
  const menu = el('div', 'dropmenu');
  Array.prototype.forEach.call(sel.options, function (opt, i) {
    if (opt.hidden) return;
    const item = el('div', 'dropitem' + (i === sel.selectedIndex ? ' on' : '')
                    + (opt.disabled ? ' off' : ''), opt.textContent);
    if (!opt.disabled) {
      item.addEventListener('click', function (e) {
        e.stopPropagation();
        closeDrop();
        if (sel.selectedIndex !== i) {
          sel.selectedIndex = i;
          sel.dispatchEvent(new Event('input', { bubbles: true }));
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
      });
    }
    menu.appendChild(item);
  });
  /* The list scrolls itself. The page's wheel glide (above) takes every
     wheel event on the window and would scroll the page behind an open
     list - the reader's chapter picker is hundreds of rows. */
  menu.addEventListener('wheel', function (e) {
    e.preventDefault();
    e.stopPropagation();
    menu.scrollTop += e.deltaY;
  }, { passive: false });
  menu.addEventListener('mousedown', function (e) { e.stopPropagation(); });
  document.body.appendChild(menu);
  // Under the select, or above it when there is no room below; never
  // narrower than the select, never off the right edge.
  const width = Math.max(box.width, menu.offsetWidth);
  menu.style.minWidth = box.width + 'px';
  const below = innerHeight - box.bottom - 12;
  const above = box.top - 12;
  // offsetHeight, not scrollHeight: the box is border-box, and the 2px of
  // border scrollHeight leaves out put a scrollbar on a list that fits
  // (photographed on the frozen build's Sort list).
  const natural = menu.offsetHeight;
  const tall = Math.min(natural, Math.max(below, above, 160));
  menu.style.maxHeight = tall + 'px';
  const up = below < Math.min(natural, 240) && above > below;
  menu.style.top = (up ? box.top - tall - 6 : box.bottom + 6) + 'px';
  menu.style.left = Math.max(8, Math.min(box.left, innerWidth - width - 8)) + 'px';
  menu.classList.toggle('up', up);
  const on = menu.querySelector('.dropitem.on');
  if (on) menu.scrollTop = on.offsetTop - (tall - on.offsetHeight) / 2;
  dropMenu = menu;
  requestAnimationFrame(function () { menu.classList.add('open'); });
}

document.addEventListener('mousedown', function (e) {
  const sel = e.target && e.target.closest ? e.target.closest('select') : null;
  if (sel && e.button === 0 && !sel.disabled) {
    e.preventDefault();               // the native popup never opens
    if (dropMenu && dropMenu._for === sel) { closeDrop(); return; }
    openDrop(sel);
    dropMenu._for = sel;
    return;
  }
  if (dropMenu && !(e.target.closest && e.target.closest('.dropmenu'))) closeDrop();
}, true);
document.addEventListener('keydown', function (e) {
  if (dropMenu && e.key === 'Escape') {
    e.stopPropagation(); e.preventDefault(); closeDrop(); return;
  }
  const sel = e.target && e.target.tagName === 'SELECT' ? e.target : null;
  if (sel && (e.key === 'Enter' || e.key === ' ' || e.key === 'F4'
              || (e.altKey && (e.key === 'ArrowDown' || e.key === 'ArrowUp')))) {
    e.preventDefault();
    openDrop(sel);
    dropMenu._for = sel;
  }
}, true);
addEventListener('resize', closeDrop);
addEventListener('blur', closeDrop);
addEventListener('hashchange', closeDrop);
