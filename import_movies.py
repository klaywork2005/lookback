"""Collect the movie catalog into data/movies.sqlite3 (paper Section 3: Dataset).

    python import_movies.py collect   # copy LookBack's movies, then add every eligible TMDB movie
    python import_movies.py seed      # copy only the LookBack (Azure PostgreSQL) movies
    python import_movies.py status    # print counts and check the database

Every stored movie has a title, at least one genre, a rating from 0 to 10 and at
least five votes. Credentials come from a .env file (see .env.example). The
analysis itself never needs the network; it only reads the SQLite file.
"""

import argparse
import json
import os
import sqlite3
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from http.client import IncompleteRead
from threading import Lock
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB = DATA / "movies.sqlite3"
# LookBack's movies that already meet the project's rules, one row per movie with its genres.
SEED_SQL = """
    SELECT m.tmdb_id, m.title, m.vote_average, m.vote_count, m.last_synced_at,
           json_agg(json_build_object('id', g.tmdb_id, 'name', g.name)
                    ORDER BY g.tmdb_id)
    FROM public.api_movie AS m
    JOIN public.api_movie_genres AS mg ON mg.movie_id = m.id
    JOIN public.api_genre AS g ON g.id = mg.genre_id
    WHERE m.vote_count >= 5 AND m.vote_average BETWEEN 0 AND 10
      AND length(trim(m.title)) > 0
    GROUP BY m.id ORDER BY m.tmdb_id
"""


def settings():
    """Read KEY=value lines from .env; real environment variables take priority."""
    values = {}
    path = ROOT / ".env"
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            if line.strip() and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                value = value.strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                    value = value[1:-1]
                values[key.strip()] = value
    return {**values, **os.environ}


def utc_now():
    return datetime.now(timezone.utc)


def metadata(db):
    return dict(db.execute("SELECT key, value FROM collection"))


def record(db, key, value):
    db.execute("INSERT OR REPLACE INTO collection VALUES (?, ?)", (key, str(value)))


def save_movie(db, movie_id, title, rating, votes, genres, source, timestamp):
    """Insert one movie and its genres. Returns False if it is ineligible or already stored."""
    if not (title and title.strip() and genres and rating is not None
            and 0 <= rating <= 10 and votes is not None and votes >= 5):
        return False
    result = db.execute(
        "INSERT INTO movies VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(tmdb_id) DO NOTHING",
        (movie_id, title.strip(), float(rating), votes, source, timestamp),
    )
    if not result.rowcount:
        return False
    for genre in genres:
        db.execute("INSERT INTO genres VALUES (?, ?) ON CONFLICT(tmdb_id) DO NOTHING",
                   (genre["id"], genre["name"]))
        db.execute("INSERT OR IGNORE INTO movie_genres VALUES (?, ?)", (movie_id, genre["id"]))
    return True


def seed(db, config):
    """Copy the eligible LookBack movies once, using a read-only query over TLS."""
    if "azure_imported_at" in metadata(db):
        return
    required = ("PGHOST", "PGDATABASE", "PGUSER", "PGPASSWORD")
    missing = [key for key in required if not config.get(key)]
    if missing:
        raise SystemExit("Fill in .env to read Azure: " + ", ".join(missing))

    from pg8000.dbapi import connect

    # Verify the Azure certificate and hostname. Keep all remote SQL read-only.
    with closing(connect(host=config["PGHOST"], port=int(config.get("PGPORT") or 5432),
                         database=config["PGDATABASE"], user=config["PGUSER"],
                         password=config["PGPASSWORD"], ssl_context=ssl.create_default_context(),
                         timeout=60)) as remote:
        cursor = remote.cursor()
        cursor.execute("SET TRANSACTION READ ONLY")
        cursor.execute(SEED_SQL)
        rows = cursor.fetchall()
    if not rows:
        raise SystemExit("Azure returned zero eligible movies. Check the source database.")
    with db:
        for movie_id, title, rating, votes, synced, genres in rows:
            save_movie(db, movie_id, title, rating, votes, genres, "azure",
                       synced.isoformat() if synced else None)
        record(db, "azure_imported_at", utc_now().isoformat())
    print(f"Copied {len(rows):,} eligible Azure movies.", flush=True)


# Keep the aggregate request rate below TMDB's documented approximate upper limit.
request_lock = Lock()
next_request = 0.0


def tmdb(path, config, **params):
    """GET a TMDB API endpoint, pacing requests and retrying on rate limits or server errors."""
    global next_request
    headers = {"Accept": "application/json", "Authorization": "Bearer " + config["TMDB_ACCESS_TOKEN"]}
    url = f"https://api.themoviedb.org/3/{path}?" + urlencode(params)
    request = Request(url, headers=headers)
    for attempt in range(6):
        with request_lock:
            wait = next_request - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            next_request = time.monotonic() + 0.04
        delay = 2 ** attempt
        try:
            with urlopen(request, timeout=30) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise SystemExit(f"TMDB returned HTTP {exc.code} for {path}.") from None
            retry = exc.headers.get("Retry-After", "")
            if retry.isdigit():
                delay = max(delay, int(retry))
            if exc.code == 429:
                with request_lock:
                    next_request = max(next_request, time.monotonic() + delay)
        except (URLError, TimeoutError, ConnectionError, IncompleteRead):
            if attempt == 5:
                raise
        time.sleep(delay)


def expand(db, config, target):
    """Page through TMDB Discover and store every eligible movie not already saved.

    Discover stops at 500 pages per query, so a search that is too large is split
    into smaller vote-count ranges, and if one vote count is still too large, into
    one search per genre. Progress is saved after every batch of pages, so an
    interrupted run picks up where it stopped.
    """
    state = metadata(db)
    known = {row[0] for row in db.execute("SELECT tmdb_id FROM movies")}
    if "discover_completed_at" in state or (target is not None and len(known) >= target):
        return
    if not config.get("TMDB_ACCESS_TOKEN"):
        raise SystemExit("Fill in TMDB_ACCESS_TOKEN in .env to expand.")
    genre_list = tmdb("genre/movie/list", config, language="en-US")["genres"]
    genres = {g["id"]: g for g in genre_list}
    with db:
        if "discover_started_at" not in state:
            record(db, "discover_started_at", utc_now().isoformat())

    def collect_range(low, high=None, genre=None):
        # Each range covers every vote count between its inclusive endpoints.
        key = f"discover:{low}:{high}:{genre}"
        if state.get(key) == "done":
            return True
        filters = {"vote_count.gte": low, "include_adult": "false", "include_video": "false",
                   "language": "en-US", "sort_by": "primary_release_date.asc"}
        if high is not None:
            filters["vote_count.lte"] = high
        if genre is not None:
            filters["with_genres"] = genre

        def fetch(page):
            return tmdb("discover/movie", config, page=page, **filters)

        first = fetch(1)
        pages = first["total_pages"]
        if pages > 500:
            if high != low:
                split = 2 * low - 1 if high is None else (low + high) // 2
                if not collect_range(low, split) or not collect_range(split + 1, high):
                    return False
            elif genre is None:
                # Every project movie has a genre. Multi-genre results share a TMDB ID.
                for genre_id in sorted(genres):
                    if not collect_range(low, high, genre_id):
                        return False
            else:
                raise SystemExit(f"TMDB page limit exceeded for {filters}. Subdivide this query.")
        else:
            page = int(state.get(key, 1))
            while page <= pages:
                stop = min(page + 24, pages + 1)
                batch_pages = list(range(page, stop))
                results = ([first] if page == 1 else [])
                results.extend(pool.map(fetch, batch_pages[len(results):]))
                with db:
                    for page_no, result in zip(batch_pages, results):
                        if result["page"] != page_no or result["total_pages"] > 500:
                            raise RuntimeError(f"TMDB pagination changed in {key}. Retry to repartition.")
                        pages = max(pages, result["total_pages"])
                        timestamp = utc_now().isoformat()
                        for movie in result["results"]:
                            if movie["id"] in known or movie.get("adult") or movie.get("video"):
                                continue
                            labels = [genres[i] for i in movie["genre_ids"]]
                            if save_movie(db, movie["id"], movie.get("title") or movie.get("original_title"),
                                          movie.get("vote_average"), movie.get("vote_count"),
                                          labels, "tmdb", timestamp):
                                known.add(movie["id"])
                                if target is not None and len(known) >= target:
                                    record(db, key, page_no)
                                    return False
                    record(db, key, stop)
                page = stop
        with db:
            record(db, key, "done")
        print(f"{len(known):,} distinct movies stored. Completed votes {low} to {high or 'maximum'}"
              + (f", genre {genres[genre]['name']}." if genre else "."), flush=True)
        return True

    with ThreadPoolExecutor(max_workers=8) as pool:
        if collect_range(5):
            with db:
                record(db, "discover_completed_at", utc_now().isoformat())


def status(db):
    """Print how many movies came from each source and check that every movie has a genre."""
    total, minimum = db.execute("SELECT count(*), min(vote_count) FROM movies").fetchone()
    sources = dict(db.execute("SELECT source, count(*) FROM movies GROUP BY source"))
    missing_genres = db.execute("""
        SELECT count(*) FROM movies m WHERE NOT EXISTS
        (SELECT 1 FROM movie_genres mg WHERE mg.movie_id = m.tmdb_id)
    """).fetchone()[0]
    if missing_genres or db.execute("PRAGMA foreign_key_check").fetchone():
        raise SystemExit("Movie or genre links failed validation.")
    print(f"{DB}\nMovies: {total:,} (Azure: {sources.get('azure', 0):,}, "
          f"TMDB additions: {sources.get('tmdb', 0):,}). Minimum votes: {minimum}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["seed", "collect", "status"])
    parser.add_argument("--target", type=int, help="Optional limit on total movies (default: finish all discovery pages)")
    args = parser.parse_args()
    if args.target is not None and args.target < 1:
        parser.error("--target must be positive")
    DATA.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB)) as db:
        db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        if args.command != "status":
            config = settings()
            seed(db, config)
            if args.command == "collect":
                expand(db, config, args.target)
        status(db)


if __name__ == "__main__":
    main()
