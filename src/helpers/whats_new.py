"""The "what's new" summary shown once after an in-app update.

Updating from Settings replaces the executable and relaunches, which
otherwise gives no sign of what actually changed - the app just reopens
looking identical. This holds a short, plain-language line per change
per version, and the dialog that shows them.

Written for the person using the app, not for the person who wrote it:
no module names, no version-control wording, no "fixed a race in
EntryForm._save". If a line can't be explained in terms of something
the user would notice, it doesn't belong here - internal work that
changes nothing visible is deliberately absent rather than padded in.

Notes are keyed by the version they shipped in, and a jump that skips
versions (1.1 straight to 1.4) shows every version in between, so
nothing is silently missed.
"""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from . import updater, widgets

# Set by _sections_to_show when this launch followed an update that did
# not land - main says so with a toast instead of coming back silent.
update_did_not_install = False

# version -> what changed, in the user's terms. Newest first is not
# required; they get sorted by version when shown.
NOTES = {
    "3.59": [
        "A new Comics page with over 100 comics to read inside Atomic: Marvel "
        "and DC series from WEBTOON, and 1940s-50s classics from the Internet "
        "Archive. Its Sites tab links to more, in English and Arabic.",
        "Your own lists: Saved has a new Custom tab where you can make as many "
        "lists as you like and mix things to watch and read. Every Save button "
        "asks which list to use.",
        "A custom list can have its own row on Home. Choose what it shows with "
        "Show on Home.",
        "Deleting a list asks first, and every delete, clear and remove "
        "question has the same red outlined button.",
        "Alerts have smooth corners with no grey frame.",
        "The player's episode list is no longer cut off above its bottom "
        "corner after full screen.",
    ],
    "3.58": [
        "Skip Intro no longer comes up over the story when its time belongs to "
        "another version of the episode, such as a longer Director's Cut.",
        "Skip Intro and Next Episode can appear on new episodes nobody has "
        "timed yet: Atomic recognises the songs from another episode of the "
        "season.",
        "Changing the source while watching gives you the skip times of the "
        "new video.",
        "A season in two parts no longer plays an episode from the wrong part.",
        "Motion smoothing keeps black captions whole, and small characters no "
        "longer break up when the camera moves fast.",
        "The player's windows have clean round corners on more screens.",
    ],
    "3.57": [
        "Arabic subtitles from TheSubtitleDB, with no key needed. They are "
        "tried before SubDL, so its daily downloads last longer.",
        "When SubDL has no downloads left for the day, its page opens in your "
        "browser. Press Download there and Atomic loads the file into the video.",
        "A subtitle you have downloaded is kept until you watch the episode, so "
        "opening it again does not spend another download.",
        "Subtitles of watched episodes no longer take up space: Atomic deletes "
        "its copies, and moves the file you downloaded from SubDL's page to the "
        "Recycle Bin.",
        "Skip Intro and Next Episode come up when the song starts, not before "
        "or after it.",
        "Motion smoothing keeps names, titles and signs whole over a moving "
        "picture, and stays on in more scenes.",
    ],
    "3.56": [
        "Motion smoothing can be turned on and off inside the player: press the "
        "new Motion Smoothing button next to the speed button. Your choice is "
        "kept for everything you watch.",
        "Turning it on while the video is paused keeps the picture on screen.",
    ],
    "3.55": [
        "A different show can no longer play in place of the one you picked "
        "when a source lists it under the wrong title.",
        "When no subtitle fits what is playing, Atomic now tells you it may be "
        "the wrong show, so you can try another source.",
        "Skip Intro starts at the right moment when the places it asks "
        "disagree. It could come up almost a minute late.",
        "In anime, Skip Intro now covers the whole song when the video marks "
        "only part of it.",
    ],
    "3.54": [
        "A saved collection stays in the status you choose, such as Plan to "
        "Watch, even when you have already watched some of its films.",
        "Episodes nobody has announced yet stay in the list without a date, "
        "instead of showing a guessed one.",
    ],
    "3.53": [
        "Release dates of the shows you have saved are checked far more often: "
        "every half hour in the last two days before an episode, and every "
        "few hours before that. It used to be twice a day.",
        "Dates now stay up to date while Atomic is simply left open, without "
        "going back to Home.",
        "When the camera follows a person, smooth motion no longer tears "
        "pieces out of them.",
        "Scenes with words printed into the picture glide from their first "
        "frame, without dots around the letters.",
    ],
    "3.52": [
        "When a fast camera follows something, like a snowmobile racing over "
        "the snow, it stays steady and whole while the scene behind it glides. "
        "It used to shake and lose small pieces.",
        "Fixed small specks that could appear around things while the camera "
        "was moving.",
    ],
    "3.51": [
        "Titles and credits shown over a moving camera now stay still and sharp "
        "while the scene behind them glides, and a scene no longer drops back to "
        "stepping when text appears on it.",
        "Camera moves over scenes with depth, such as a harbour with a ship in "
        "front of the town, now glide all the way through.",
        "Patterns that repeat, like roof tiles and a ship's rigging, no longer "
        "break up while the camera moves over them.",
        "A camera move that starts right after a cross-fade glides from its "
        "first moments instead of stuttering at the start.",
        "Smooth motion is now always on, and its setting has been removed.",
        "Holding Space or the left mouse button for 2x speed no longer freezes "
        "the picture for a moment when you press or let go.",
        "The player's top bar shows the title's full name and always shows the "
        "season and episode.",
    ],
    "3.50": [
        "Smooth motion keeps fast camera pans and tilts gliding. It used to "
        "give up on the fastest ones and show the video's own steps, which is "
        "where they stuttered most.",
        "Shots with depth, such as a camera tilting over a town while the "
        "clouds and the trees move at slightly different speeds, now glide "
        "all the way through instead of jolting partway.",
    ],
    "3.49": [
        "Arabic subtitles from SubSource: paste its free key in Settings > "
        "API Keys and its translations appear in the player. Where one file "
        "holds a whole season, Atomic takes out the episode you are on.",
        "SubtitleCat finds Arabic subtitles again, with no key needed. Many "
        "are machine translated, and the list says which.",
        "Among subtitles that fit the video, one translated by a person is "
        "picked before a machine translation.",
    ],
    "3.48": [
        "Point at the seek bar and a small picture of that moment appears "
        "above it, with the time. It follows the pointer, works while you "
        "drag, and settles on the exact second when you rest.",
        "The pictures are collected across the whole film or episode while it "
        "plays, so most are ready before you point at them. A title you come "
        "back to has them as soon as it opens.",
        "On a torrent with few peers the pictures take longer to arrive, and "
        "until then you see the time alone: what you are watching always "
        "comes first.",
    ],
    "3.47": [
        "Skip Intro now works on many ordinary series too, not only anime, "
        "wherever an intro is known for the episode.",
        "Skip Intro checks several sources and the video's own chapters "
        "before it shows, so it should no longer appear over the story when "
        "an episode has no intro.",
        "Skip Intro goes to the end of the intro instead of stopping halfway "
        "through it, as it could on Family Guy.",
        "With Smooth motion on, rolling credits no longer flicker, and camera "
        "moves hold their glide instead of dropping out for a moment.",
    ],
    "3.46": [
        "Camera moves and rolling credits now glide at your screen's own "
        "refresh rate instead of stepping 24 times a second, and people stay "
        "as they were filmed. It is on by default: Settings > Watching > "
        "Smooth motion.",
        "Leaving a chapter while the reading music plays now asks whether to "
        "keep it on, with the seconds left shown as it counts down. Keep it, "
        "and the next chapter of anything carries on with the same music.",
        "Choose how long that question waits in Settings > Reading, from 5 to "
        "60 seconds, or 0 to close the music at once without asking.",
        "Leaving a chapter and coming straight back no longer opens the "
        "reading music twice.",
        "The Reading row on Home now starts with what you read last, the way "
        "Watching does.",
        "A title opened from the Schedule shows its suggestions when you "
        "scroll down, instead of getting stuck.",
    ],
    "3.45": [
        "Subtitle lines that scroll across the screen now glide instead of "
        "jumping and doubling: they are redrawn at your screen's own "
        "refresh rate, and the video itself is untouched.",
        "Video motion could be locked to a less even mode by one skip in "
        "the first second of playback. That no longer happens, and a wrong "
        "lock already saved is dropped the next time you play something.",
        "Subtitle timing no longer throws the opening and ending songs "
        "minutes away when the subtitle translates them and the video's "
        "own tracks do not, and it no longer accepts a subtitle made for "
        "another film or episode by cutting it into many pieces.",
        "The player and its Subtitles window no longer freeze while a "
        "subtitle is being matched.",
        "Windows inside the player close together with their rounded "
        "corners, and messages are no longer cut off at the edge.",
        "In the player, P and N alone do nothing now; Ctrl+P and Ctrl+N "
        "change the episode.",
    ],
    "3.44": [
        "Subtitle timing no longer goes wrong on Blu-ray anime whose own "
        "English track is full of signs and song lyrics: the Arabic is "
        "now lined up against the spoken lines only, so a subtitle that "
        "was right is no longer thrown minutes off or swapped for "
        "another one.",
        "The player no longer freezes for seconds while a subtitle's "
        "timing is being checked.",
        "A timing the app set for one subtitle no longer sticks to the "
        "next subtitle or to the video's own tracks; a delay you set by "
        "hand is still kept.",
    ],
    "3.43": [
        "Arabic subtitles made for the version you are playing are found "
        "for you: the list shows them first, marked \"made for this "
        "video\", numbered from 1, and the best one loads by itself unless "
        "you picked one or the file has its own Arabic.",
        "A subtitle timed for another cut of a film (theatrical against "
        "extended) or for a TV broadcast is retimed part by part, and a "
        "subtitle that matches but runs early or late is moved to the "
        "file's own timing - debrid links and MP4 files included.",
        "When the file's own English is itself off from the voices, the "
        "Arabic is moved to the voices instead.",
        "Fast pans could judder on some machines because of a wrong timing "
        "verdict saved months ago; it is now recognised and dropped.",
    ],
    "3.42": [
        "The filter on the Saved page works again: picking a status or "
        "typing a name hides everything else, and a group with nothing "
        "left in it goes too.",
    ],
    "3.41": [
        "Right-click a saved collection to change its status or remove it, "
        "and Select mode's Change Status works on Collections too - with "
        "On Hold and Dropped as well.",
        "Home shows only the collections you saved. Watching a film no "
        "longer brings its collection to Home on its own.",
        "A collection's next film is the one after the furthest film you "
        "watched, so a film you skipped on purpose stays skipped.",
    ],
    "3.40": [
        "Anime and series are told apart the same way on every page - "
        "Home, Discover, the Anime and Series pages, Saved, search and "
        "the cast pages. Anime made outside Japan counts too: Castlevania, "
        "Link Click and Lookism are Anime, The Simpsons and Arcane are not.",
        "Search finds anime from part of a word (\"haik\" finds "
        "Haikyuu!!), and a title saved from the wrong row is moved to the "
        "right tab by itself.",
        "Saved is grouped by status - Watching, Plan to Watch, On Hold, "
        "Dropped, Completed - with a bold line naming each group, and the "
        "right-click menu lists them in the same order.",
        "Right-click a saved title for Remove, in red, with Undo on the "
        "message that follows.",
        "A new save starts as Plan to Watch or Plan to Read, and moves to "
        "Watching or Reading the first time you play or read it. Something "
        "you had already started is saved as Watching or Reading, and a "
        "film or show you had already finished is saved as Completed.",
        "A film counts as watched at 80%. Reading is never marked "
        "Completed by itself.",
        "In full screen, a film with thin black bars above and below now "
        "fills the screen, so the controls no longer look cut off.",
        "Removing a title from History works for saved titles too - they "
        "no longer come back when you return to the page.",
    ],
    "3.39": [
        "The pages are now a bar along the bottom, like the taskbar. "
        "Each icon plays its animation on hover with the page's name "
        "under it, and the mark under the page you are on sweeps to the "
        "next one. Settings > Preferences can put the sidebar back, and "
        "can move Saved, Schedule and History into the bar one by one.",
        "Changing pages slides the old page out and the new one in, in "
        "the direction you moved along the bar - smoothly, and without "
        "the dark pause there used to be between them.",
        "Bigger collections on Movies, each in the order to watch it: "
        "the Marvel Cinematic Universe, Spider-Man, X-Men, Star Wars, "
        "the Wizarding World, Middle-earth, DC, the MonsterVerse, the "
        "Conjuring, Fast & Furious, Alien, Rocky & Creed and Despicable "
        "Me. A film counts in every collection it is in.",
        "Saved is a numbered list now, with Movies, Series, Anime and "
        "Collections (Manga, Manhwa, Manhua and Novels on Read) as tabs. "
        "Drag a row by its handle to reorder; new saves go to the "
        "bottom and Completed titles stay at the bottom.",
        "In Saved, Select can change the status of everything picked, "
        "and Show on Home chooses which statuses of each tab appear on "
        "Home.",
        "A saved title is marked Completed by itself when you finish it: "
        "a film once watched, a show once its last episode is watched "
        "and it has ended, a manga once its last chapter is read and it "
        "is complete.",
    ],
    "3.38": [
        "A collection's page has Save to My List. Saved collections "
        "appear in Saved > Watch under Plan to Watch, Watching or "
        "Completed, and on Home even before you watch one of the films.",
        "Continue Collections is now the first row on Home.",
        "The film you are on in a collection now has its own slide in "
        "Home's banner, like your other titles - Continue picks it up "
        "where you stopped, or starts the next film.",
        "The episode and chapter list's corners are no longer cut off.",
    ],
    "3.37": [
        "Movies has a Collections tab: Harry Potter, Guardians of the "
        "Galaxy, John Wick and over 250 more film series, each opening "
        "to its films in order with a Continue button and a tick for "
        "every film you have watched. The collections you have started "
        "appear on Home with how far you are.",
        "Scroll down on any title's page for more: its collection, More "
        "Like This and You Might Also Like, as tabs of cards - for "
        "films, series, anime, manga, manhwa, manhua and novels.",
        "Discover opens with the top film collections, the search finds "
        "collections too, and the search's rows now follow Discover's "
        "order with Cast at the bottom.",
        "The search shows its first results in about half a second "
        "instead of a second and a half, and Discover in the sidebar "
        "now takes you back from a search.",
        "A card with no cover shows the Atomic mark instead of an empty "
        "frame, and sorting a page keeps new cards loading at the bottom.",
    ],
    "3.36": [
        "Export Data (Settings > Data) now shows a page of tick boxes - "
        "Anime, Series, Movies, Manga, Manhwa, Manhua, Novels, Games, "
        "Apps, Websites, History, Resume Positions, Settings and more - "
        "so a file can carry only what you want to move.",
        "Import Data shows what the file holds and lets you choose: "
        "Merge adds what this PC doesn't have and changes nothing saved "
        "here; Replace makes the ticked kinds exactly what the file "
        "holds and leaves everything else alone.",
    ],
    "3.35": [
        "IMDb ratings now show on every season, including shows IMDb "
        "files differently - My Hero Academia, Naruto, Naruto "
        "Shippuden, One Piece and Demon Slayer had them on their first "
        "season or two only.",
        "IMDb ratings now refresh daily, like the TMDB ones: a new "
        "episode gets its rating the day IMDb has one, and an open "
        "episode list updates itself when fresh ratings arrive.",
    ],
    "3.34": [
        "Every episode in the episode list and in the player's episode "
        "panel now shows its IMDb rating beside the TMDB one, IMDb on "
        "the left. The ratings come from IMDb itself and refresh weekly; "
        "the first time, they appear about twenty seconds after the "
        "list opens.",
        "Cards are no longer smaller on 2K and 4K screens: posters take "
        "the same share of the screen as on a 1080p monitor, with "
        "sharper covers to match.",
    ],
    "3.33": [
        "Cards keep the same size on every screen: on a smaller or "
        "scaled display, such as a laptop at 125% or 150%, posters "
        "and their titles take the same share of the screen as on a "
        "1080p monitor at 100%, so more fit on each row.",
    ],
    "3.32": [
        "Fan re-edits of a show (\"Chronologically Lost\", recuts, "
        "supercuts) are no longer offered as an episode's source - Lost "
        "season 2 was playing a story-order re-edit instead of the "
        "episode.",
        "Sources broadcast as 1080i TV recordings get their own group "
        "below 720p, so they are no longer picked as if they were "
        "1080p.",
        "A source that failed during a connection drop is tried normally "
        "again once it has played, instead of staying at the back of "
        "the list for a day.",
        "The player's statistics show what size the picture is drawn at "
        "when that differs from the video's own size.",
    ],
    "3.31": [
        "App, game and website icons stay sharp when you hover them and "
        "when the pointer leaves - on Home, in the reader and in the "
        "video player, at any display scale.",
        "Home's apps and websites slide a little to the right on hover, "
        "as they do in the reader, and no longer flicker back when the "
        "pointer rests near a tile's edge.",
        "In the reader, the Apps, Websites and Games tabs show their "
        "icons at once instead of loading them again every time.",
    ],
    "3.30": [
        "The reading music closes when you leave a chapter with the back "
        "button or the mouse's back button - it used to keep playing.",
        "Azora search works, and Azora covers show their real art "
        "everywhere, including titles you already saved.",
        "Azora titles list every chapter, and chapters the site sells are "
        "marked LOCKED - opening one says so instead of showing the cover "
        "as a page.",
        "TeamX is removed: the site now blocks the app. Titles you saved "
        "from it read their chapters from your other sites.",
        "When a title's own site doesn't answer, its chapters are borrowed "
        "from another site only briefly, and its own site is asked again "
        "soon after.",
    ],
    "3.29": [
        "F11 switches in and out of full screen in one clean step - no more "
        "flash of the old Windows title bar or a jumping top bar - and "
        "faster than before.",
        "The search icon and the window buttons in the top bar are sharp on "
        "screens with a different scale from your main one, like a laptop "
        "at 125%.",
        "Reading covers on the Home and Discover banners are sharp - 3asq's "
        "were shrunk so far by the page that they looked grainy.",
        "Streams start faster and hold their peers, and the loaded part of "
        "the seek bar shows what is really there.",
    ],
    "3.28": [
        "Fixed a crash that could close the app while it was drawing - most "
        "often right after folding or unfolding the sidebar.",
    ],
    "3.27": [
        "Kolnovel novels list their chapters again - the site changed its "
        "design and every title showed none. Long novels show their whole "
        "list in about a second and fill in the rest while you read.",
        "Kolnovel search finds titles again, and a novel's page shows its "
        "real cover, genres and story instead of the site's logo.",
        "Novel Fire chapters no longer fail to open right after their "
        "chapter list loads.",
        "The reader's top bar no longer flickers when the pointer rests on "
        "an empty part of it, and the word count stays fully in view when "
        "the bar is folded.",
    ],
    "3.26": [
        "Going back from a chapter now lands straight on the chapter "
        "list - no flash of the main page first, and the list no longer "
        "blinks empty for a moment.",
        "The left and right arrows in the player move at once: each press "
        "used to wait about a tenth of a second before the video jumped.",
        "On a slow torrent, skipping ahead no longer waits half a minute "
        "or more: the source being watched is never put on hold while "
        "you watch it.",
    ],
    "3.25": [
        "A source that stops sending when an episode first opens is no "
        "longer waited on forever: the player moves to the next source "
        "by itself, and a slow season pack that is still downloading is "
        "still given its time.",
        "While an episode loads, the player shows how fast the source is "
        "actually sending instead of a \"Buffering 100%\" that never "
        "moved.",
    ],
    "3.24": [
        "Outside subtitles now line up with the video by themselves: when "
        "you pick one, Atomic compares it with the subtitles inside the "
        "episode and sets the Delay for you - an Arabic file that ran 50 "
        "seconds late is on time now.",
        "A subtitle made for a different version of the episode says so "
        "instead of quietly showing at the wrong moments.",
        "The same OpenSubtitles file is no longer listed twice in the "
        "Subtitles panel.",
        "Fixed the crash when choosing an embedded subtitle, changing the "
        "source or changing the subtitle while watching.",
        "Fixed the panel corners that could stay stuck on the video after "
        "picking a source.",
        "Closing Atomic no longer crashes.",
    ],
    "3.23": [
        "Clicking ahead on the seek bar no longer jumps to the end of an "
        "episode that is still downloading.",
        "In the player's statistics, Completed only goes up now: it shows "
        "how much of the episode is downloaded, and 100% once it is all "
        "there - for Real-Debrid links too.",
        "The light part of the seek bar shows everything already "
        "downloaded ahead of you, not just the next couple of minutes.",
        "The statistics name the source you are actually playing from - "
        "Torrent, Debrid, On disk or Direct link - instead of saying "
        "Connecting... while a debrid link plays.",
    ],
    "3.22": [
        "Uninstall now removes Atomic completely: the app, its data folder, "
        "the shortcuts and taskbar pin, the Windows startup entry and its "
        "temporary files. Your downloaded episodes and chapters stay.",
        "The buttons in Settings and its questions have smooth corners, and "
        "the red Uninstall and Yes buttons light up under the pointer.",
        "The notifications bell counts unread chapters from the one after "
        "the last you read.",
        "If Atomic ever crashes, it now leaves a record of what happened, so "
        "the cause can be found.",
    ],
    "3.21": [
        "A notifications bell left of the search bar: new episodes and "
        "chapters of the shows and readings you saved, with the count on "
        "the bell. Each one shows its cover and how many episodes or "
        "chapters are waiting, and opens the title when you press it.",
        "Turn notifications on or off for each title with the bell beside "
        "Save on its episode or chapter list, and in Settings > "
        "Notifications for new episodes and chapters and for new versions.",
        "One Piece and other long anime get their Arabic subtitles from "
        "OpenSubtitles and Anime Tosho again, matched to the right episode.",
        "SubDL no longer lists subtitles from other episodes, and Anime "
        "Tosho is back as a source for anime streams.",
    ],
    "3.20": [
        "Hold Space in the video player to play at 2x, like YouTube - let go "
        "and it goes back to the speed you had. A quick tap still pauses.",
        "Holding the left mouse button on the video does the same: 2x while "
        "you hold, a click still pauses.",
        "The Apps and Websites button in the video player has the reader's "
        "icon now, with every line the same weight.",
    ],
    "3.19": [
        "MangaDar's chapters open their own pages, even for a title you read "
        "on another site.",
        "3asq lists every chapter of a title again, not only the newest "
        "forty - One Piece shows 565 instead of 43.",
        "Chapters like 1155.5 on 3asq are in the chapter list now.",
        "A reading site that answers slowly no longer disappears from your "
        "searches for hours.",
        "Reading cards on Discover and in search results show the site's name "
        "under the title instead of a chapter number.",
    ],
    "3.18": [
        "Changing the source while an episode is stuck loading no longer "
        "freezes the app.",
        "The windows inside the video player keep the same colour at their "
        "corners while a video loads, from the moment they open.",
        "The line beside the next-season arrow in the player's episode list "
        "is gone.",
    ],
    "3.17": [
        "MangaDar is a new reading source, for manga, manhwa and manhua.",
        "Search results show Manga, Manhwa, Manhua and Novels each in its "
        "own row. A title nobody can name the type of goes under Other "
        "Readings.",
        "The search box in the episode and chapter lists takes typing again, "
        "and Escape works on that page without a click.",
        "A chapter is marked as read only when you reach its end, not when "
        "you open it.",
        "A reading card opens the site it names, even when you read that "
        "title on another site before.",
        "A reading site that has nothing for one search no longer disappears "
        "from your next searches.",
    ],
    "3.16": [
        "Continue always opens at the moment you stopped, in episodes and "
        "movies, and sooner: it no longer plays from the start first.",
        "Stopping saves your exact place, even a few seconds in, and a title "
        "you removed from your list keeps its place from now on.",
        "Reading banners on Home show the type, the genres when the title "
        "has them, and the Last Released Chapter, and no longer show a next "
        "chapter.",
        "Banners show a title's logo when it has one, like The Eternal "
        "Supreme.",
        "A next chapter that has already come out is no longer shown.",
        "Refreshing a title on some reading sites no longer cuts its chapter "
        "list down to the newest ones.",
        "The sidebar's right corners are square.",
    ],
    "3.15": [
        "Folding and unfolding the sidebar is smooth: the banner pictures on "
        "Home and Discover, and every page's cards, glide with it instead of "
        "moving in steps.",
    ],
    "3.14": [
        "The volume window in the video player has rounded corners and "
        "shows the picture through it while an episode is still loading, "
        "not only once it plays.",
    ],
    "3.13": [
        "Open your apps, websites and games from inside the video player "
        "and the reader: a new button lists them in Apps, Websites and "
        "Games tabs, the ones you used last at the top.",
        "AION2, Phantom Blade Zero and other new Steam games show their "
        "Steam library poster instead of a wide banner.",
        "The video player's panels and episode list look and move like the "
        "Apps and Websites list, its buttons and hovers match the rest of "
        "the app, and the playback speed buttons look like tabs.",
        "The player's panels and episode list turn solid while the video "
        "is paused.",
        "The corners of the player's windows are smooth curves.",
        "Round buttons are squares with rounded corners, except the "
        "continue button on covers.",
        "Arabic names in the apps and websites list sit next to their "
        "icons, like English ones.",
        "The player's buttons look the same while a video loads as while "
        "it plays.",
    ],
    "3.12": [
        "Novel Fire chapters open with their text again - they had "
        "started opening blank.",
    ],
    "3.11": [
        "A redesigned sidebar: the page you are on is a white box that "
        "slides to the next page you open, the rows are grouped under "
        "Watch, Read and Library, and the sidebar is one matte colour.",
        "Saved, Schedule and History light up the same way when open, and "
        "their icons animate when you point at them.",
        "Buttons, filters and dropdown lists have rounded corners instead "
        "of pill shapes, and every dropdown list shows a pointing hand.",
        "On Games, Apps and Websites the + and Refresh buttons sit next to "
        "Select. On Downloads, Change sits right next to the folder.",
        "An empty tab on an actor's page says so in the middle of the "
        "page instead of looking around forever.",
        "Ctrl+1 to Ctrl+9 no longer switch pages. Settings > Keybinds now "
        "lists Ctrl+N and Ctrl+P for the next and previous episode.",
        "The startup screen is matte.",
    ],
    "3.10": [
        "Continue opens the exact spot where you stopped reading a "
        "chapter, and goes on to the next chapter once you have reached "
        "the end of one.",
        "Continue plays the episode you last opened, even if you pressed "
        "Next and left within a few seconds - and once you finish an "
        "episode it moves on to the next one.",
        "Highlight text in novels: select it, right-click and choose "
        "Highlight. Select it again and right-click to Unhighlight. "
        "Highlights stay in the chapter until you remove them.",
        "Searching a number in an episode or chapter list, like 11, shows "
        "only episode or chapter 11 - not 110 or 211.",
        "Leaving a chapter quickly, with mouse button 4 or otherwise, now "
        "always closes the reading music.",
    ],
    "3.9": [
        "Episode ratings stay up to date: ratings saved more than a week "
        "ago are refreshed in the background when you open a show or the "
        "player's episode list, instead of staying as they were first "
        "fetched.",
    ],
    "3.8": [
        "Genre filters on the Anime page now show their cards right away "
        "instead of loading slowly, and War, Crime, History, Western and "
        "Family find many more anime.",
        "Anime genres are more accurate: each anime's page shows the genres "
        "of that exact show, and the genre filters use them too.",
        "Opening a movie or show for the first time no longer gets stuck "
        "loading its information and episode list until you press refresh.",
    ],
    "3.7": [
        "New Novels section in the sidebar, with novels from two Arabic "
        "sites (Kolnovel, Rewayat Club) and two English ones "
        "(ReadNovelFull, Novel Fire). Search finds them too, and Discover "
        "has a Top 10 Novels row in place of Other Readings.",
        "Novels open in the reader as text, right to left for Arabic. Pick "
        "the font from the reader's top bar and change the size with the "
        "- and + buttons; both are remembered.",
        "A novel's page shows its summary, genres you can click and the "
        "website it comes from, and Continue starts at chapter 1 or where "
        "you stopped.",
        "Previous Chapter and Next Chapter buttons now wait at the end of "
        "every chapter, in novels, manga, manhwa and manhua.",
        "Manga, manhwa and manhua cards show their website under the "
        "title, and reading pages show the reading language above the "
        "source.",
        "The Cast row has been removed from Discover.",
    ],
    "3.6": [
        "Epic Games titles like The Witcher 3 now start when you click "
        "them, including when Atomic was opened at Windows startup.",
        "Opening a game, app or website from the main page no longer "
        "makes the cards and the banner flicker.",
        "The Games, Apps and Websites pages remember the sort you picked "
        "instead of going back to Custom Order.",
        "A game, app or website you open moves to the front of its row a "
        "moment after you click it, instead of jumping away at once.",
        "Each reading title's chapter page shows which website its "
        "chapters come from, under the genres.",
        "The reading websites list has been removed from Settings.",
    ],
    "3.5": [
        "New seasons and episodes show up as soon as they air - Black "
        "Clover's Season 2 is there now - and seasons that have a "
        "release date appear as Upcoming. Your shows' episode lists "
        "keep themselves up to date in the background, and a title's "
        "list checks for new episodes every time you open it.",
        "The Save to My List button has the new look of the buttons "
        "beside it.",
        "Atomic reopens on the monitor you last used it on, whether you "
        "closed it in a window, maximised or full screen.",
    ],
    "3.4": [
        "\"Launch on Windows startup\" now sets Atomic up through Windows' "
        "own Task Scheduler, which should stop Windows Security flagging "
        "and removing Atomic when the box is ticked. Startup stays just "
        "as fast.",
    ],
    "3.3": [
        "Pick the subtitle font: the Subtitles panel in the player has a "
        "new Font row, with the Arabic-friendly fonts on your computer. "
        "It works on styled Arabic subtitles too and is remembered for "
        "everything you watch.",
        "Titles that share a name no longer get mixed up - opening a "
        "series called the same as a film (like What Women Want) now "
        "opens that series, with its own episodes and artwork.",
        "Skip Intro, Skip Recap and Next Episode have a new look, with "
        "smooth rounded corners, and sit further in from the edge when "
        "Atomic is not full screen. The episode list button in the player "
        "is new too.",
        "Games from Epic now get their proper cover picture - The Witcher "
        "3 used to show its small icon.",
    ],
    "3.2": [
        "Atomic no longer opens with the search bar selected - typing "
        "right after launch, in a window or full screen, no longer lands "
        "in it. Click the bar or press Ctrl+F to search.",
        "A season that has only been announced no longer shows up. An "
        "episode with no air date yet is not offered to play, and the "
        "player no longer moves on into a season that has not aired.",
    ],
    "3.1": [
        "The new Atomic icon now shows on your Desktop, Start menu and "
        "taskbar right after updating - Windows used to keep showing the "
        "old one.",
    ],
    "3.0": [
        "A whole new look. Atomic is now black and white, in the style of "
        "Netflix: a big banner at the top of Home and Discover, cards that "
        "grow and tilt toward your mouse, and rows you can page through "
        "with the arrows at their ends.",
        "Discover shows Top 10 rows for every kind - Anime, Series, Movies, "
        "Manga, Manhwa, Manhua and Other Readings - with big numbers beside "
        "each poster.",
        "Pages fade into each other, things slide gently into place as you "
        "scroll, and the search bar shrinks into a rounded pill when you "
        "scroll down.",
        "The episode and chapter page, the player's controls and episode "
        "list, and the Settings window all have the new design, and the "
        "app has a new icon.",
        "Pressing Resume on a reading card checks the site for a new "
        "chapter first, and reading cards show the last chapter you read.",
        "Leaving an episode or chapter list no longer sends your typing "
        "into the search bar.",
        "New setting: \"Hide them from Discover page too\" keeps hidden "
        "sections off Discover.",
    ],
    "2.13": [
        "Videos no longer play too fast on some computers. On a few "
        "Windows 10 machines the picture ran at about double speed while "
        "the sound stayed normal, and changing the playback speed did not "
        "help. The player now checks this in the first moment of playback "
        "and, if the screen cannot keep up, remembers it and plays "
        "normally from then on.",
        "The playback speed button now shows the whole number - \"0.25x\" "
        "used to be cut off.",
    ],
    "2.12": [
        "Subtitle files you add from your own computer load even when "
        "they are very large - some fansub .ass files with lots of on-screen "
        "effects are tens of megabytes and used to be refused as "
        "\"could not be read\".",
    ],
    "2.11": [
        "Reading a chapter now moves the chapter number on its Home "
        "card straight away - before, only marking it as read did.",
        "Atomic no longer checks its Windows startup entry every time it "
        "opens. Windows Security had started treating that check as "
        "suspicious and removing the app. If \"Launch on Windows "
        "startup\" stopped working, tick it again in Settings.",
    ],
    "2.10": [
        "Skipping forward with the arrow keys while an episode is still "
        "downloading no longer freezes the picture while the sound carries "
        "on ahead of it - the video used to catch up several seconds "
        "later, with broken frames in between.",
    ],
    "2.9": [
        "Videos no longer skip ahead, refuse to seek back, or show broken "
        "frames when you move on to the next episode of a season pack - "
        "no refresh needed any more.",
        "If a video ever does play badly, the app's log now records why, "
        "so it can be tracked down.",
    ],
    "2.8": [
        "Scrolling the mouse wheel over the Quick Apps or Websites list "
        "on the Home page now scrolls just that list, instead of "
        "scrolling the whole page.",
        "Scrolling those lists quickly is smooth now too - it used to "
        "feel sluggish compared to scrolling slowly.",
    ],
    "2.7": [
        "Atomic opens about three times faster - around two seconds to "
        "the home page instead of six or seven, and much sooner when "
        "Windows starts it at sign-in. It is now installed as a folder "
        "in your apps, with a shortcut on your Desktop and in the Start "
        "menu, instead of one file that had to unpack itself every time.",
        "Filtering by genre finds far more: Romance on the Anime page "
        "went from about 90 titles to over 350, the Series, Movies and "
        "reading pages load more straight away, and scrolling keeps "
        "bringing more instead of stopping.",
        "Opening a title from the home page, and going back, no longer "
        "shows a blank or leftover screen for a moment.",
        "Arabic subtitles are found for many more shows and films - "
        "Atomic now searches OpenSubtitles.org itself as well, so "
        "subtitles like the ones on its website show up in the player's "
        "list (Dagashi Kashi, for one, had none before).",
        "Scrolling the Discover page is smooth, including while its "
        "covers are still loading.",
        "Swiping sideways on a touchpad scrolls rows smoothly, and a "
        "row's scrollbar no longer jumps up partway along.",
        "The \"Most watched\" line under the page name is gone from the "
        "Watch and Read pages.",
    ],
    "2.6": [
        "Marking an episode as watched or unwatched from the episode "
        "list inside the player now works the same way it does on the "
        "title's own page: marking one as watched marks everything "
        "before it, and marking one as unwatched clears it and "
        "everything after it.",
        "What you mark inside the player shows on the title's page "
        "straight away, and the other way round - the two lists no "
        "longer disagree about what you have seen.",
        "The first episode of a season can be marked as unwatched from "
        "the player, and a title you have not saved can be marked there "
        "too.",
        "From this version on, updating from Settings works on a PC "
        "where Windows will not let the old file be replaced - before, "
        "Atomic closed, stayed closed, and was still the old version "
        "when opened again. And if an update ever cannot be installed, "
        "Atomic reopens as it was and says so.",
    ],
    "2.5": [
        "Atomic starts much sooner when Windows signs you in. It no "
        "longer waits its turn at the back of the list of programs "
        "Windows launches at startup - it starts alongside them "
        "instead.",
        "Opening an app, website or game from the home page no longer "
        "makes all the cards flicker. The page stays as it is and just "
        "moves what you opened to the front, without jumping.",
    ],
    "2.4": [
        "A cast member's page opens with their own picture at the top, "
        "with their name and the number of titles under it.",
    ],
    "2.3": [
        "Pressing play opens straight into the loading screen - the "
        "title's own picture and logo - instead of showing a half-drawn "
        "player with the page behind it for a moment.",
        "Subtitles from a file on this device: \"Add Subtitle File...\" "
        "in the Subtitles panel takes an .srt, .ass or a .zip out of a "
        "release folder, remembers it for that episode, and keeps it "
        "when the episode is reloaded.",
        "The languages inside the file itself are offered, Arabic "
        "included, and choosing one no longer freezes the picture for "
        "several seconds.",
        "The subtitle you pick lights up in the panel straight away, "
        "and the one it replaced stops being lit.",
        "Downloading a range of episodes takes one subtitle language "
        "and source for the whole range, and the videos land in a "
        "folder of their own named after the title.",
        "A download that found a release but could not start it says "
        "why instead of failing silently.",
        "F11 really does reach the player and the reader now. 2.2 said "
        "so, but the fix was never reached when either was opened from "
        "a page.",
    ],
    "2.2": [
        "The mouse wheel scrolls when the pointer is at the very right "
        "edge of the window, past the scroll bar - the last pixel column "
        "belonged to the window frame rather than to the page.",
        "Ctrl+F goes to the search bar from any page, and the browser's "
        "own find bar no longer appears over it. Where there is no search "
        "bar to go to - the episode or chapter list in full screen, the "
        "reader, the player - it does nothing rather than moving the "
        "keyboard somewhere you cannot see.",
        "F11 reaches the player and the reader, so full screen works "
        "from inside them as it does everywhere else.",
    ],
    "2.1": [
        "The episode list inside the player shows each episode's "
        "rating beside its date, the way the title page's list does. "
        "An episode nobody has rated yet - one that has not aired - "
        "shows its date alone rather than a zero.",
    ],
    # 2.0 is 364 commits after 1.10 and the first release with a video
    # player, a reader and a downloader in it, so these are highlights
    # rather than a list. The rule for what belongs is unchanged: if a
    # line cannot be explained in terms of something the user would
    # notice, it is not here.
    "2.0": [
        "Atomic plays. Pick an episode or a film and it opens in a real "
        "player inside the app - every source asked at once, the best "
        "release picked for you (or picked by hand), and playback "
        "starting while the rest is still arriving.",
        "It plays from your debrid service over HTTPS when the release "
        "is already cached there, and from the swarm when it is not - "
        "with no other program to install for either.",
        "Where you stopped is where you start. A film resumes on the "
        "right frame now, not at the beginning, whatever the file is.",
        "Audio and subtitle tracks, playback speed, a volume slider that "
        "goes past 100%, and picture statistics - on a bar composed over "
        "the video so the picture shows through it.",
        "Arabic subtitles, from the release's own attachments where the "
        "big multi-language groups actually publish them. With an AI key "
        "in Settings, an English track can be translated on the fly.",
        "A Downloads page. Queue episodes at a resolution you choose and "
        "chapters at a page width you choose, pause or cancel one row or "
        "all of them, and resume where it stopped. An episode comes down "
        "over four connections at once, and a swarm that stalls is given "
        "up on and replaced rather than sat on.",
        "Discover: the whole catalogue of films, series and anime to "
        "browse by genre, with a search that answers from every source "
        "at once and fills the slower ones in as they arrive.",
        "A details page for every title - the cast, the seasons, every "
        "source grouped by resolution, and a press to download.",
        "Reading is a proper reader now. Chapters are drawn at exactly "
        "the size the site draws them, spreads fill the width, the "
        "chapter list is the whole list rather than the newest forty, "
        "and the mouse's back and forward buttons turn chapters.",
        "A chapter with nothing in it says why - locked behind the "
        "site's coins, empty, or unreachable - and is no longer marked "
        "as read.",
        "Home has a banner for what is next, and every countdown on it "
        "ticks. A release time that has passed is looked up again while "
        "you are looking at the page.",
        "Anything you change shows everywhere at once. Un-save a title "
        "on its details page and its card is gone from Home behind it - "
        "no page switch, no refresh.",
        "The genre filters answer instantly from what the app has "
        "already seen, instead of walking the catalogue while you wait.",
        "Reading pages open on a full grid on a machine that has never "
        "seen them, because the app now ships knowing what 1,828 titles "
        "are and what they are about.",
        "Covers that were missing, blurry or a scanlation site's "
        "placeholder are chased through four sources until a real one "
        "answers.",
        "Scrolling is the app's own, everywhere - the same glide on the "
        "reader as on the catalogue pages, and it no longer steps "
        "backwards on the first tick of a wheel.",
        "The setup window can offer a debrid key, a preferred "
        "resolution and a downloads folder, and it opens once after this "
        "update so nothing new is hidden behind a menu you never "
        "visited.",
        "Updates are downloaded from the release itself from now on, "
        "which is what makes a build this size possible at all. "
        "Installs on 1.10 and older are carried across by a small "
        "installer, in one press, with nothing to do by hand.",
    ],
    "1.10": [
        "An app or website you just opened moves to the top of its Home "
        "list 2.5 seconds later, instead of the instant you click it - "
        "the row no longer rearranges itself under your pointer. The "
        "Games row already behaved this way.",
    ],
    "1.9": [
        "Crunchyroll is no longer offered for films and series. It "
        "carries anime only, so searching Movies & Series for something "
        "like Interstellar used to suggest a Crunchyroll page that could "
        "never exist.",
    ],
    "1.8": [
        "Games imported from a launcher now start through that launcher. "
        "Steam sees you playing, Overwatch no longer asks you to sign in "
        "from inside the game, and VALORANT starts at all.",
        "Home has a clock, top right, on the greeting's line.",
        "Home keeps up while you are looking at it: a game you just "
        "played moves to the front of its row, an app you just opened "
        "moves to the top of its list, and dragging the sidebar into a "
        "new order rearranges Home's sections to match.",
        "Games, Apps and Websites fit 13 cards to a row, and 14 while "
        "the sidebar is folded - re-flowing the moment you fold it.",
        "The sideways rows on Anime, Reading and Movies & Series have an "
        "arrow at each end, with the cards fading out beneath them.",
        "Checking a website in Settings searches it for titles you "
        "actually track, instead of one fixed title it may not carry - "
        "which is why sites that open pages perfectly well were being "
        "reported as search-only. Check All now fills in every row.",
        "Two things saving at the same moment can no longer lose one "
        "another's changes.",
        "Searching again straight after clicking a result works. It used "
        "to show nothing until you left the Home page and came back.",
    ],
    "1.7": [
        "The Title field in Add and Edit simply says \"type to search\" - "
        "it no longer names Stremio or your reading websites.",
    ],
    "1.6": [
        "The Anime and Movies & Series icons have swapped places in the "
        "sidebar - Anime is the monitor now, Movies & Series the camera.",
        "Escape leaves a search box instead of only emptying it, so the "
        "cursor is no longer left blinking in a box you are done with.",
    ],
    "1.5": [
        "One search across everything you track. Ctrl+K, or the box "
        "beside the greeting on Home - picking a result opens it, the "
        "same way its own card would.",
        "Settings is now eight categories instead of one long form, with "
        "Uninstall on a page of its own rather than a scroll below the "
        "buttons that clear a single page.",
        "Every page can select several entries at once - set a status or "
        "delete them in one go, with one confirmation and one undo for "
        "the whole batch.",
        "Ctrl+Z undoes the last thing you did and Ctrl+Y puts it back. "
        "The full list of shortcuts is in Settings, under Keybinds.",
        "Your data can be copied to a file before something goes wrong, "
        "and put back from it afterwards.",
        "An update you have not taken yet is offered again at each "
        "launch, instead of being mentioned once and then only as a dot "
        "on the Settings button.",
        "Dragging a card onto another to reorder it works again on the "
        "Anime, Reading and Movies & Series pages.",
        "Each status section scrolls sideways in a row of its own, so a "
        "long section no longer pushes everything else down the page.",
        "Atomic says when Stremio has stopped accepting the saved "
        "sign-in, reopens where you left it, and no longer clips long "
        "card names or closes itself on an empty tracker page.",
    ],
    "1.4": [
        "Films are tracked alongside your shows - the page is now "
        "Movies & Series, and searching in Add or Edit finds films too.",
        "Netflix is now offered on installs that already had video "
        "websites saved, and any watched type can be pinned to it - not "
        "just anime.",
        "Watch progress now comes from Stremio and nothing else. The "
        "Crunchyroll and AniList progress settings are gone: each was "
        "silently wrong often enough to be worse than no number at all.",
        "A filter button beside each tracker's search box narrows the "
        "grid by status, and by type where there is a choice of them.",
        "Hovering a card now says Last Released, and the boxes you type "
        "in say Last Watched - the two used to share one label.",
        "A tick in Add and Edit chooses whether an entry shows a "
        "last-watched number, which brings back the + and - buttons on "
        "the entries you keep by hand.",
        "Opening a page refreshes it. The refresh button and its long "
        "\"Updating...\" toast are gone; results land on the cards as "
        "they arrive.",
        "Move Up and Move Down are gone from every page - drag a card "
        "onto the slot you want instead.",
        "A sequel no longer opens its predecessor's page, and the "
        "garbled characters on the Last Season box, the website dropdown "
        "and the Settings site list are gone.",
    ],
    "1.3": [
        "Netflix titles now open on the show's own page instead of "
        "Netflix's search results.",
        "A Netflix title that isn't available in your country falls back "
        "to search rather than opening a dead page.",
        "Your progress no longer reverts to an older number after "
        "switching between the Anime and Reading pages.",
        "An episode number you have typed in yourself now shows on the "
        "card once you save it.",
    ],
    "1.2": [
        "Anime and series now open on their own page, instead of dropping "
        "you on the website's search results.",
        "Crunchyroll titles open straight to the show as well.",
        "Adding a video or reading website now only needs the site's "
        "address - no more typing a search link by hand.",
        "Fixed Atomic closing itself about 20 seconds after opening.",
        "Fixed the app freezing when a website replied with something "
        "unexpected.",
        "Background lookups no longer slow down the rest of your internet.",
    ],
    "1.1": [
        "Drag a card onto another to reorder it, on any page.",
        "Optional full screen when Atomic opens with Windows.",
        "The Settings icon no longer changes shape when the sidebar folds.",
    ],
}


def notes_between(previous: str, current: str) -> list:
    """[(version, [lines])] for every version newer than `previous` and
    no newer than `current`, newest first. Empty when there is nothing
    to show - an unchanged version, a downgrade, or versions with no
    notes written for them.

    Compared with updater.parse_version so the ordering is the numeric
    one the updater itself uses, not string order (1.10 above 1.9)."""
    if not previous or not current:
        return []
    low, high = updater.parse_version(previous), updater.parse_version(current)
    if low >= high:
        return []
    found = [(version, lines) for version, lines in NOTES.items()
             if low < updater.parse_version(version) <= high and lines]
    return sorted(found, key=lambda item: updater.parse_version(item[0]), reverse=True)


class UpdateSummaryDialog(QDialog):
    """What changed, shown once, right after an update's relaunch.

    A dialog rather than a toast on purpose: this is the one moment the
    user has just asked for an update and is waiting to learn what they
    got. Toasts here disappear on their own, and this is the whole point
    of the relaunch (see the house rule in .claude/rules/ui.md - dialogs
    are for what the user must not miss)."""

    WIDTH = 440
    MARGIN_H = 22

    def __init__(self, parent, current: str, sections: list):
        super().__init__(parent)
        self.setWindowTitle("Atomic Updated")
        self.setMinimumWidth(self.WIDTH)

        body = QVBoxLayout(self)
        body.setContentsMargins(self.MARGIN_H, 18, self.MARGIN_H, 16)
        body.setSpacing(8)

        body.addWidget(QLabel(f"Atomic is now version {current}", objectName="SectionTitle"))
        intro = QLabel("Here's what changed:", objectName="Muted")
        intro.setWordWrap(True)
        body.addWidget(intro)
        body.addSpacing(6)

        # The notes scroll; the heading and the button never do. Without
        # this the dialog is as tall as its notes make it - 1.4's nine
        # measured 720px, and an update crossing 1.2-1.4 measured 1243px,
        # already past the 1104px this desktop can show, with the button
        # off the bottom edge and no way to reach it.
        notes = QWidget()
        notes_body = QVBoxLayout(notes)
        notes_body.setContentsMargins(0, 0, 0, 0)
        notes_body.setSpacing(8)
        for index, (version, lines) in enumerate(sections):
            # Only worth labelling which version a line came from when
            # the update crossed more than one - otherwise the heading
            # just repeats the title above.
            if len(sections) > 1:
                if index:
                    notes_body.addSpacing(6)
                notes_body.addWidget(QLabel(f"Version {version}", objectName="SectionTitle"))
            for line in lines:
                notes_body.addWidget(self._bullet(line))
        # Keeps the notes packed at the top when the area is taller than
        # they are; QLabel grows to fill spare height otherwise.
        notes_body.addStretch()

        area = widgets.scroll_area(notes)
        body.addWidget(area, 1)

        body.addSpacing(14)
        button_row = QHBoxLayout()
        button_row.addStretch()
        done = QPushButton("Got It", objectName="Accent")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        # The pointing hand, as on every other button he presses (the
        # owner, 8 October 2026, about this one).
        widgets.use_hover_cursor(done)
        button_row.addWidget(done)
        body.addLayout(button_row)

        self._size_to_notes(area, notes)
        # No title heading: the body opens with its own "Atomic is now
        # version X" SectionTitle.
        widgets.frameless_dialog(self)

    def _size_to_notes(self, area, notes):
        """Give the scroll area exactly the height its notes need, capped
        at what the screen can actually show.

        The height has to be set rather than left to Qt: QScrollArea's
        own sizeHint is *bounded* at 24 line-heights regardless of its
        contents, so a dialog laid out normally would open around 400px
        and scroll even when nothing overflows - and the requirement is
        that today's nine notes still show whole.

        Measured with heightForWidth at the width the text will really
        wrap to, because a word-wrapped QLabel's sizeHint is a guess at a
        line length, not the height it takes here."""
        # Polish first: the section headings get their larger font from
        # the stylesheet, and measuring before that applies reports the
        # default font's line heights - which came out 326px short on a
        # three-version dialog in one run and right in another.
        notes.ensurePolished()
        inner = self.WIDTH - 2 * self.MARGIN_H
        natural = (notes.heightForWidth(inner) if notes.hasHeightForWidth()
                   else notes.sizeHint().height())

        # What the heading, spacings, margins and button take - measured
        # by collapsing the area rather than adding up constants that
        # would drift the moment the layout changes.
        area.setMaximumHeight(0)
        self.layout().activate()
        chrome = self.sizeHint().height()

        # Leave room for the title bar and a margin of desktop, so the
        # dialog lands inside the work area rather than exactly filling
        # it. availableGeometry already excludes the taskbar, and
        # screen() is the parent window's monitor - not the primary one,
        # which on two displays is often not the one Atomic is on.
        budget = self.screen().availableGeometry().height() - 96
        fit = max(120, min(natural, budget - chrome))

        # Min and max together: the max is what caps the dialog (a
        # layout's maximum constrains its window), the min is what stops
        # QScrollArea's bounded sizeHint shrinking it back.
        area.setMinimumHeight(fit)
        area.setMaximumHeight(fit)
        self.layout().activate()
        self.resize(self.sizeHint())

    @staticmethod
    def _bullet(text: str) -> QWidget:
        """A hanging-indent bullet: the dot stays put while the wrapped
        text lines up under itself, which a single wrapped QLabel with a
        literal bullet character does not do."""
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(2, 1, 0, 1)
        layout.setSpacing(8)
        dot = QLabel("•")
        dot.setAlignment(Qt.AlignmentFlag.AlignTop)
        layout.addWidget(dot)
        label = QLabel(text)
        label.setWordWrap(True)
        layout.addWidget(label, 1)
        return row


def current_release_notes() -> list:
    """[(version, lines)] for the newest version at or below this build -
    what to show when the app has clearly been updated but the version
    it came from is unknowable. Empty if this build has no notes."""
    here = updater.parse_version(updater.APP_VERSION)
    known = [v for v in NOTES if updater.parse_version(v) <= here and NOTES[v]]
    if not known:
        return []
    newest = max(known, key=updater.parse_version)
    return [(newest, NOTES[newest])]


def _sections_to_show(app_settings) -> list:
    """What this launch should show, from three narrowing cases.

    The explicit marker is the accurate one, but it only exists if the
    build being replaced was new enough to write it. The releases before
    that wrote neither marker, so an update from one of them arrives
    looking exactly like a first-ever launch apart from one thing: the
    profile already holds settings from those earlier runs. That's the
    third case, and without it the very first update into this feature
    would silently show nothing."""
    global update_did_not_install
    previous = app_settings.take_updated_from()
    if previous:
        # The marker is written just before the swap is handed off, so
        # coming back up as the *same* version means the swap did not
        # land and its script relaunched the old exe. That used to be
        # silent - an app that closed, stayed closed, and was still 2.5
        # when opened by hand (19 September 2026, updater._SWAP_SCRIPT).
        if (updater.parse_version(previous)
                == updater.parse_version(updater.APP_VERSION)):
            update_did_not_install = True
        return notes_between(previous, updater.APP_VERSION)

    # No marker: an exe swapped by hand, or a build too old to leave one.
    last_seen = app_settings.get_last_seen_version()
    if last_seen:
        return notes_between(last_seen, updater.APP_VERSION)

    # Never recorded a version, but has run here before - an upgrade from
    # a build predating any of this. Which version it was can't be
    # recovered, so show this release's own notes rather than nothing.
    if app_settings.has_run_before():
        return current_release_notes()

    return []  # genuine first install: nothing has changed *for them*


def show_if_updated(parent, skip_dialog: bool = False) -> list:
    """Show the summary once, if this launch followed an update, and
    return what it was. Always records the running version on the way
    out, so the next launch is silent whether or not anything was shown
    here.

    `skip_dialog` hands the same notes to somebody else to draw instead:
    on the first launch after updating into 2.0 the setup window opens
    as well, and two modal dialogs stacked over a just-restarted app is
    one too many - so the wizard's first page carries these lines and
    this one stays shut. The markers are still read and cleared either
    way, or the next launch would show them again.

    Fails soft: anything wrong (unreadable settings, a version string
    that won't parse) must not stop the app opening, hence the wrap."""
    try:
        from . import app_settings
        sections = _sections_to_show(app_settings)
        app_settings.set_last_seen_version(updater.APP_VERSION)
        if sections and not skip_dialog:
            UpdateSummaryDialog(parent, updater.APP_VERSION, sections).exec()
        return sections
    except Exception:
        return []
