"""Generate src/helpers/anime_kind_seed.py: anime_kind's verdict for every
animated video row the catalogues hold, so every page draws anime and series
apart from the first launch (helpers/anime_kind says why and how).

Candidates: catalog_seed's rows, plus the catalogue index, discover cache and
saved list of a data directory if one is given (a copy, never his live
folder - copy_real_data.py). Each is answered by anime_kind.decide, the same
function the app learns with, on eight workers, with the data directory's
own meta files reused.

    py -3.13 .claude/skills/test/make_anime_kind_seed.py [<copied Atomic dir>]"""
import concurrent.futures, shutil, sys, tempfile, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_blob import module_text      # noqa: E402


def animated(row):
    return any(str(g).strip().lower() in ("animation", "anime")
               for g in (row.get("genres") or []))


def candidates(data_dir):
    from helpers import catalog_seed, storage
    found = {}
    for kind, rows in catalog_seed.ROWS.items():
        if kind == "movie":
            continue
        for values in rows:
            row = dict(zip(catalog_seed.FIELDS, values))
            if animated(row):
                found[row["imdb_id"]] = row.get("title") or ""
    if data_dir:
        index = storage.load("catalog_index.json", {}) or {}
        for kind in ("anime", "series"):
            for row in index.get(kind) or []:
                if isinstance(row, dict) and animated(row) and row.get("imdb_id"):
                    found[row["imdb_id"]] = row.get("title") or ""
        cache = storage.load("discover_cache.json", {}) or {}
        for key in ("anime", "series"):
            for row in (cache.get(key) or {}).get("rows") or []:
                if isinstance(row, dict) and str(row.get("imdb_id") or "").startswith("tt"):
                    found.setdefault(row["imdb_id"], row.get("title") or "")
        for row in storage.load("series.json", []) or []:
            if row.get("type") in ("Anime", "Series") and str(row.get("imdb_id") or "").startswith("tt"):
                found.setdefault(row["imdb_id"], row.get("title") or "")
    return found


def main():
    data_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    work = data_dir or Path(tempfile.mkdtemp(prefix="atomic-kind-seed-"))
    from helpers import storage
    storage.DATA_DIR = work
    from helpers import anime_kind
    storage.DATA_DIR = work
    assert storage.DATA_DIR == work
    try:
        rows = candidates(data_dir)
        print(len(rows), "candidates")
        out, why_count, t = {}, {}, time.monotonic()

        def one(pair):
            imdb, title = pair
            try:
                return imdb, title, anime_kind.decide(imdb, title)
            except Exception as error:
                return imdb, title, (None, f"error {type(error).__name__}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            for n, (imdb, title, (flag, why)) in enumerate(pool.map(one, rows.items()), 1):
                why_count[why.split(" '")[0]] = why_count.get(why.split(" '")[0], 0) + 1
                if flag is not None:
                    out[imdb] = [1 if flag else 0, title]
                if why.startswith("TMDB") or why.startswith("animated, no anime"):
                    print(f"  {'ANIME' if flag else 'not  '} {title}  ({why})")
                if n % 200 == 0:
                    print(f"{n} done, {time.monotonic() - t:.0f}s")
        print(why_count)
        doc = ("anime_kind's verdicts for the animated rows of the catalogues - see\n"
               f"helpers/anime_kind. Generated {time.strftime('%d %B %Y')}: imdb_id ->\n"
               "(1 anime / 0 not, title). Data, not code; regenerate with the test\n"
               "skill's make_anime_kind_seed.py rather than edit.")
        tail = 'ROWS = {imdb: tuple(value) for imdb, value in _DATA["rows"].items()}'
        target = REPO / "src" / "helpers" / "anime_kind_seed.py"
        target.write_text(module_text(doc, {"rows": out}, tail), encoding="utf-8", newline="\n")
        print("wrote", target, target.stat().st_size, "bytes,", len(out), "verdicts,",
              sum(v[0] for v in out.values()), "anime")
    finally:
        if data_dir is None:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
