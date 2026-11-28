# Movie Clusters by Shared Genres

CSCI 4150 course project. The collection lives in `data/movies.sqlite3`. Each movie has a TMDB ID, title, vote average, vote count, source, and one or more genres. You can open the file offline in a SQLite browser.

The November 27, 2026 collection contains **170,800 distinct movies** across 19 genres. Of the 10,000 original Azure records, 8,612 met the criteria. TMDB supplied another 162,188 distinct titles by movie ID. The minimum stored vote count is five. SQLite's integrity and foreign-key checks passed.

## Collect the movies

From PowerShell in this directory, use Python 3.10 or newer with SQLite 3.37 or newer.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Fill in the local `.env` file. In Azure, use the PostgreSQL server's hostname, port (usually 5432), database name, username, and password. The connection uses TLS with certificate and hostname verification. The account needs permission to connect and select from `public.api_movie`, `public.api_genre`, and `public.api_movie_genres`. The server must be reachable from this computer. For TMDB, supply the API Read Access Token.

```powershell
.\.venv\Scripts\python.exe import_movies.py collect
.\.venv\Scripts\python.exe import_movies.py status
```

`collect` copies the eligible Azure movies in one read-only query, then fetches all pages of qualifying TMDB Discover results. The default has no movie limit. Use `seed` to copy only the Azure records. Rerun `collect` after an interruption to resume. An optional `--target` stops early for a smaller sample when building a new database.

## Selection and provenance

Both sources require a nonblank title, at least one genre, a vote average between 0 and 10 inclusive, and at least five audience votes. Distinct films with identical titles keep their own TMDB IDs. The Azure rows retain their stored vote averages, vote counts, and genre memberships.

The initial additions came from TMDB movie details using candidates from the November 26, 2026 daily movie ID export. The full collection then used Discover with at least five votes, adult and video flags excluded, English display titles, and all original languages. The importer splits large searches into disjoint vote-count ranges. When a single vote count exceeds the 500-page limit, it visits each movie genre and deduplicates by TMDB ID. A movie that appears on multiple pages or under multiple genres is inserted once. Discover is a live index, so the result describes the records returned during this collection. [TMDB Discover](https://developer.themoviedb.org/reference/discover-movie) · [TMDB daily ID exports](https://developer.themoviedb.org/docs/daily-id-exports)

The `movies.source` field distinguishes the Azure baseline from the additions. For Azure rows, `source_timestamp` holds the original sync time when available. For additions, it records when the importer retrieved the movie. The `collection` table records the Azure import time, the earlier export position, Discover checkpoints, and the sweep's start and completion times. Keep a copy of the finished SQLite file for the paper since live TMDB ratings can change.

This product uses the TMDB API but is not endorsed or certified by TMDB.

## Full-catalog course project

To redraw only the figures from the saved movie assignments, run `.\.venv\Scripts\python.exe final_figures.py` from the project folder.

The [editable paper](final/research-paper.docx), [print PDF](final/research-paper.pdf) and [presentation](final/presentation.pptx) cover all 170,800 movies and all 19 TMDB genres. The [genre overview](final/genre-table.png) gives movie counts, ratings and typical vote counts. The [Leiden table](final/genre-table-leiden.png) adds community assignments for each genre. [Movie assignments](final/movies.csv.gz) and the [NetworkX movie–genre graph](final/movie-genres.graphml.gz) preserve every movie ID.

To reproduce the final project offline, extract [replication.zip](final/replication.zip) or use the project folder with the SQLite snapshot. From PowerShell in that folder run:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe final_analysis.py
```

The course analysis was run with Python 3.15.2. The full movie-to-movie graph is defined by Jaccard projection of the lossless incidence GraphML. The illustrated movie GraphML stores the explicit projection of the displayed films. The strongest estimated bridges use 192 sampled sources and all movie destinations. All other reported full-catalog counts, degree and strength use every movie.
