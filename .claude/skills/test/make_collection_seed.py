"""Generate src/helpers/collection_seed.py: TMDB's film collections (Harry
Potter, Guardians of the Galaxy, ...) behind the most-voted films, so the
Movies page's Collections tab draws a full grid on a fresh install with no
request (CLAUDE.md rule 7). Fetched live from TMDB with the bundled key on a
temp DATA_DIR, written as one encoded block (seed_blob).

TMDB has no "list every collection" call, and its daily id export carries
names only - no picture, no films. So the films are the way in: the first
PAGES pages of /discover/movie by vote count, each film's own record
(`belongs_to_collection`), then each collection's films, then each of those
films' record for its IMDb id and runtime (a collection's `parts` carry
neither).

    py -3.13 .claude/skills/test/make_collection_seed.py"""
import shutil, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_blob import module_text      # noqa: E402

PAGES = 50
WORKERS = 8


def write(rows, when):
    doc = ("TMDB film collections a fresh install's Collections tab starts with - see\n"
           f"helpers/film_collections.py. Generated {when} from the collections behind the\n"
           f"{PAGES * 20} most-voted films on TMDB, most-voted collection first: per row\n"
           "[id, name, poster, backdrop, votes, parts], each part\n"
           "[tmdb_id, title, release_date, poster, imdb_id, runtime, genres, rating,\n"
           "votes]. Data, not code;\n"
           "regenerate with the test skill's make_collection_seed.py rather than edit.")
    out = REPO / "src" / "helpers" / "collection_seed.py"
    out.write_text(module_text(doc, {"rows": rows}, "ROWS = _DATA['rows']"),
                   encoding="utf-8", newline="\n")
    print("wrote", out, out.stat().st_size, "bytes;", len(rows), "collections")


def genre_names(ids):
    from helpers.film_collections import genre_names as names
    return names(ids)


def fetch():
    work = Path(tempfile.mkdtemp(prefix="atomic-seed-"))
    from helpers import storage
    storage.DATA_DIR = work
    from helpers import artwork
    api = artwork.API

    def get(path):
        for _ in range(2):
            try:
                return artwork._get_json(f"{api}{path}", 10)
            except Exception:
                time.sleep(0.5)
        return None

    try:
        with ThreadPoolExecutor(WORKERS) as pool:
            t = time.monotonic()
            pages = list(pool.map(lambda n: get(f"/discover/movie?sort_by=vote_count.desc"
                                                f"&include_adult=false&page={n}"),
                                  range(1, PAGES + 1)))
            ids = [r["id"] for p in pages if p for r in p.get("results") or []]
            print(f"discover: {len(ids)} films in {time.monotonic() - t:.1f}s")
            t = time.monotonic()
            films = {m["id"]: m for m in pool.map(lambda i: get(f"/movie/{i}"), ids) if m}
            coll_ids = {m["belongs_to_collection"]["id"] for m in films.values()
                        if m.get("belongs_to_collection")}
            print(f"films: {len(films)} records in {time.monotonic() - t:.1f}s, "
                  f"{len(coll_ids)} collections")
            t = time.monotonic()
            colls = [c for c in pool.map(lambda i: get(f"/collection/{i}"), sorted(coll_ids)) if c]
            print(f"collections: {len(colls)} in {time.monotonic() - t:.1f}s")
            missing = {p["id"] for c in colls for p in c.get("parts") or []} - set(films)
            t = time.monotonic()
            for m in pool.map(lambda i: get(f"/movie/{i}"), sorted(missing)):
                if m:
                    films[m["id"]] = m
            print(f"parts: {len(missing)} more films in {time.monotonic() - t:.1f}s")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    rows = []
    for c in colls:
        parts = []
        for p in c.get("parts") or []:
            m = films.get(p["id"]) or {}
            if m.get("adult") or not p.get("release_date"):
                continue
            parts.append([p["id"], p.get("title") or "", p["release_date"],
                          p.get("poster_path") or "", m.get("imdb_id") or "",
                          int(m.get("runtime") or 0),
                          genre_names(p.get("genre_ids") or []),
                          round(float(p.get("vote_average") or 0), 1),
                          int(p.get("vote_count") or 0)])
        parts.sort(key=lambda x: x[2])
        if len(parts) < 2:
            continue
        votes = sum(int((films.get(x[0]) or {}).get("vote_count") or 0) for x in parts)
        rows.append([c["id"], c.get("name") or "", c.get("poster_path") or "",
                     c.get("backdrop_path") or "", votes, parts])
    rows.sort(key=lambda r: -r[4])
    return rows


if __name__ == "__main__":
    began = time.monotonic()
    rows = fetch()
    print(f"kept {len(rows)} collections with two or more dated films, "
          f"{sum(len(r[5]) for r in rows)} films, in {time.monotonic() - began:.1f}s")
    write(rows, time.strftime("%d %B %Y"))
