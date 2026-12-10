"""Generate src/helpers/franchise_seed.py: the larger film collections - the
Marvel Cinematic Universe, Spider-Man, the Wizarding World - that TMDB does
not keep as one collection, each in the order to watch it.

The owner, 10 December 2026: *"add a larger collections like Marvel and all
of their movies and the order to watch, it is ok for one movie to be on
several collections like Spiderman"*.

**Why a list written by hand, and not TMDB's.** TMDB's collections are one
series each (Iron Man, The Avengers, Spider-Man (Avengers)), so no call
answers "the MCU". Its keyword is the nearest thing: measured 11 December
2026, `marvel cinematic universe (mcu)` (180547) lists **81** films, of
which 38 are features - the rest One-Shots, "Marvel Studios Assembled"
making-ofs, Groot shorts, the 2021 Disney+ Day special and podcasts. No
keyword exists for the Wizarding World or the Conjuring universe at all.
And neither keyword nor collection says what order to watch in. So the
films and their order are written below, by TMDB id, and everything else
(titles, dates, posters, IMDb ids, runtimes, genres, ratings) is fetched -
the script prints each resolved title so a wrong id is seen, not shipped.

A film may be in any number of franchises and TMDB collections at once.

    py -3.13 .claude/skills/test/make_franchise_seed.py"""
import shutil, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_blob import module_text      # noqa: E402

STORY, RELEASE = "Story Order", "Release Order"

# A name never repeats a TMDB collection's (short_name): "Spider-Man" is
# already Raimi's three, "Star Wars" the nine Skywalker films and "X-Men" the
# main seven, and two cards of one name in a search read as a duplicate.
# key, name, order, face (whose poster and backdrop the card wears), films.
# A film is a TMDB id, or (title, year) where the id was not known when this
# was written - resolved through /search/movie and printed.
FRANCHISES = [
    ("mcu", "Marvel Cinematic Universe", STORY, 299534, [
        1771,       # Captain America: The First Avenger
        299537,     # Captain Marvel
        1726,       # Iron Man
        10138,      # Iron Man 2
        1724,       # The Incredible Hulk
        10195,      # Thor
        24428,      # The Avengers
        76338,      # Thor: The Dark World
        68721,      # Iron Man 3
        100402,     # Captain America: The Winter Soldier
        118340,     # Guardians of the Galaxy
        283995,     # Guardians of the Galaxy Vol. 2
        99861,      # Avengers: Age of Ultron
        102899,     # Ant-Man
        271110,     # Captain America: Civil War
        497698,     # Black Widow
        284054,     # Black Panther
        315635,     # Spider-Man: Homecoming
        284052,     # Doctor Strange
        284053,     # Thor: Ragnarok
        363088,     # Ant-Man and the Wasp
        299536,     # Avengers: Infinity War
        299534,     # Avengers: Endgame
        566525,     # Shang-Chi and the Legend of the Ten Rings
        524434,     # Eternals
        429617,     # Spider-Man: Far From Home
        634649,     # Spider-Man: No Way Home
        453395,     # Doctor Strange in the Multiverse of Madness
        616037,     # Thor: Love and Thunder
        505642,     # Black Panther: Wakanda Forever
        640146,     # Ant-Man and the Wasp: Quantumania
        447365,     # Guardians of the Galaxy Vol. 3
        609681,     # The Marvels
        533535,     # Deadpool & Wolverine
        822119,     # Captain America: Brave New World
        986056,     # Thunderbolts*
        617126,     # The Fantastic 4: First Steps
        969681,     # Spider-Man: Brand New Day
        1003596,    # Avengers: Doomsday
        1003598,    # Avengers: Secret Wars
    ]),
    ("spider-man", "Spider-Man: All Films", RELEASE, 634649, [
        557, 558, 559,              # Raimi's three
        1930, 102382,               # The Amazing Spider-Man 1-2
        315635,                     # Homecoming
        324857,                     # Into the Spider-Verse
        429617, 634649,             # Far From Home, No Way Home
        569094,                     # Across the Spider-Verse
        969681,                     # Brand New Day
        ("Spider-Man: Beyond the Spider-Verse", 2027),
    ]),
    ("sony-spider-man", "Sony's Spider-Man Universe", RELEASE, 335983, [
        335983,                     # Venom
        580489,                     # Venom: Let There Be Carnage
        526896,                     # Morbius
        634492,                     # Madame Web
        912649,                     # Venom: The Last Dance
        539972,                     # Kraven the Hunter
    ]),
    ("x-men", "X-Men: All Films", RELEASE, 127585, [
        36657, 36658, 36668,        # X-Men, X2, The Last Stand
        2080,                       # X-Men Origins: Wolverine
        49538,                      # First Class
        76170,                      # The Wolverine
        127585,                     # Days of Future Past
        293660,                     # Deadpool
        246655,                     # Apocalypse
        263115,                     # Logan
        383498,                     # Deadpool 2
        320288,                     # Dark Phoenix
        340102,                     # The New Mutants
        533535,                     # Deadpool & Wolverine
    ]),
    ("dceu", "DC Extended Universe", RELEASE, 209112, [
        49521,                      # Man of Steel
        209112,                     # Batman v Superman
        297761,                     # Suicide Squad
        297762,                     # Wonder Woman
        141052,                     # Justice League
        297802,                     # Aquaman
        287947,                     # Shazam!
        495764,                     # Birds of Prey
        464052,                     # Wonder Woman 1984
        791373,                     # Zack Snyder's Justice League
        436969,                     # The Suicide Squad
        436270,                     # Black Adam
        594767,                     # Shazam! Fury of the Gods
        298618,                     # The Flash
        565770,                     # Blue Beetle
        572802,                     # Aquaman and the Lost Kingdom
    ]),
    ("dcu", "DC Universe", RELEASE, ("Superman", 2025), [
        ("Superman", 2025),
        ("Supergirl", 2026),
        ("Clayface", 2026),
    ]),
    ("star-wars", "Star Wars: All Films", STORY, 11, [
        1893,                       # Episode I
        1894,                       # Episode II
        12180,                      # The Clone Wars (2008)
        1895,                       # Episode III
        348350,                     # Solo
        330459,                     # Rogue One
        11,                         # Episode IV
        1891,                       # Episode V
        1892,                       # Episode VI
        ("The Mandalorian and Grogu", 2026),
        140607,                     # Episode VII
        181808,                     # Episode VIII
        181812,                     # Episode IX
    ]),
    ("wizarding-world", "Wizarding World", STORY, 12445, [
        259316, 338952, 338953,     # Fantastic Beasts 1-3
        671, 672, 673, 674, 675, 767, 12444, 12445,     # Harry Potter 1-8
    ]),
    ("middle-earth", "Middle-earth", STORY, 120, [
        839033,                     # The War of the Rohirrim
        49051, 57158, 122917,       # The Hobbit 1-3
        120, 121, 122,              # The Lord of the Rings 1-3
        ("The Lord of the Rings: The Hunt for Gollum", 2027),
    ]),
    ("monsterverse", "MonsterVerse", STORY, 399566, [
        293167,                     # Kong: Skull Island (1973)
        124905,                     # Godzilla (2014)
        373571,                     # Godzilla: King of the Monsters
        399566,                     # Godzilla vs. Kong
        823464,                     # Godzilla x Kong: The New Empire
        ("Godzilla x Kong: Supernova", 2027),
    ]),
    ("conjuring", "The Conjuring Universe", STORY, 138843, [
        439079,                     # The Nun (1952)
        396422,                     # Annabelle: Creation
        968051,                     # The Nun II
        250546,                     # Annabelle
        138843,                     # The Conjuring
        521029,                     # Annabelle Comes Home
        259693,                     # The Conjuring 2
        480414,                     # The Curse of La Llorona
        423108,                     # The Devil Made Me Do It
        ("The Conjuring: Last Rites", 2025),
    ]),
    ("fast-furious", "Fast & Furious Saga", STORY, 168259, [
        9799,                       # The Fast and the Furious
        584,                        # 2 Fast 2 Furious
        13804,                      # Fast & Furious
        51497,                      # Fast Five
        82992,                      # Fast & Furious 6
        9615,                       # Tokyo Drift - set after 6
        168259,                     # Furious 7
        337339,                     # The Fate of the Furious
        384018,                     # Hobbs & Shaw
        385128,                     # F9
        385687,                     # Fast X
    ]),
    ("alien", "Alien Universe", STORY, 348, [
        70981,                      # Prometheus
        126889,                     # Alien: Covenant
        348,                        # Alien
        945961,                     # Alien: Romulus - between Alien and Aliens
        679,                        # Aliens
        8077,                       # Alien³
        8078,                       # Alien Resurrection
    ]),
    ("rocky-creed", "Rocky & Creed", RELEASE, 1366, [
        1366, 1367, 1371, 1374, 1375, 1246,     # Rocky I-V, Rocky Balboa
        312221, 480530, 677179,                 # Creed I-III
    ]),
    ("despicable-me", "Despicable Me & Minions", STORY, 20352, [
        211672,                     # Minions
        438148,                     # Minions: The Rise of Gru
        20352, 93456, 324852,       # Despicable Me 1-3
        519182,                     # Despicable Me 4
    ]),
]


def write(rows, when):
    doc = ("The larger film collections - the Marvel Cinematic Universe, Spider-Man, the\n"
           "Wizarding World - that TMDB keeps as no one collection, in the order to\n"
           f"watch them; see helpers/film_collections.py. Generated {when}: per row\n"
           "[key, name, order, poster, backdrop, votes, parts], each part as in\n"
           "collection_seed ([tmdb_id, title, release_date, poster, imdb_id, runtime,\n"
           "genres, rating, votes]), in watch order. Data, not code; the films and\n"
           "their order are in the test skill's make_franchise_seed.py - change them\n"
           "there and regenerate rather than edit this.")
    out = REPO / "src" / "helpers" / "franchise_seed.py"
    out.write_text(module_text(doc, {"rows": rows}, "ROWS = _DATA['rows']"),
                   encoding="utf-8", newline="\n")
    print("wrote", out, out.stat().st_size, "bytes;", len(rows), "franchises")


def fetch():
    work = Path(tempfile.mkdtemp(prefix="atomic-seed-"))
    from helpers import storage
    storage.DATA_DIR = work
    from helpers import artwork
    from helpers.film_collections import genre_names
    api = artwork.API

    def get(path):
        for _ in range(2):
            try:
                return artwork._get_json(f"{api}{path}", 10)
            except Exception:
                time.sleep(0.5)
        return None

    def resolve(film):
        if isinstance(film, int):
            return film
        title, year = film
        found = get(f"/search/movie?query={quote(title)}&primary_release_year={year}") or {}
        hits = found.get("results") or []
        exact = [h for h in hits if h.get("title", "").casefold() == title.casefold()]
        pick = (exact or hits or [None])[0]
        print(f"  search {title!r} {year}: "
              + (f"{pick['id']} {pick.get('title')!r} {pick.get('release_date')}" if pick else "NOTHING"))
        return int(pick["id"]) if pick else 0

    try:
        wanted = {}
        for key, _name, _order, face, films in FRANCHISES:
            for film in [face] + list(films):
                if not isinstance(film, int) and film not in wanted:
                    wanted[film] = resolve(film)
        ids = sorted({(f if isinstance(f, int) else wanted[f])
                      for _k, _n, _o, face, films in FRANCHISES
                      for f in [face] + list(films)} - {0})
        t = time.monotonic()
        with ThreadPoolExecutor(8) as pool:
            films = {m["id"]: m for m in pool.map(lambda i: get(f"/movie/{i}"), ids) if m}
        print(f"films: {len(films)} of {len(ids)} records in {time.monotonic() - t:.1f}s")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    rows = []
    for key, name, order, face, parts_in in FRANCHISES:
        print(f"\n{name} ({order})")
        parts = []
        for film in parts_in:
            tid = film if isinstance(film, int) else wanted[film]
            m = films.get(tid)
            if not m:
                print(f"  MISSING {film}")
                continue
            if m.get("adult"):
                continue
            parts.append([tid, m.get("title") or "", m.get("release_date") or "",
                          m.get("poster_path") or "", m.get("imdb_id") or "",
                          int(m.get("runtime") or 0),
                          genre_names([g["id"] for g in m.get("genres") or []]),
                          round(float(m.get("vote_average") or 0), 1),
                          int(m.get("vote_count") or 0)])
            p = parts[-1]
            print(f"  {len(parts):2d}. {p[1]} ({p[2][:4] or '????'}) {p[4]} {p[5]}m")
        face_id = face if isinstance(face, int) else wanted.get(face)
        fm = films.get(face_id) or {}
        votes = sum(p[8] for p in parts)
        rows.append([key, name, order, fm.get("poster_path") or "",
                     fm.get("backdrop_path") or "", votes, parts])
    return rows


if __name__ == "__main__":
    began = time.monotonic()
    rows = fetch()
    print(f"\n{len(rows)} franchises, {sum(len(r[6]) for r in rows)} places, "
          f"in {time.monotonic() - began:.1f}s")
    if "--dry" not in sys.argv:
        write(rows, time.strftime("%d %B %Y"))
