# Movie Clusters by Shared Genres

CSCI 4150 course project. Movies from The Movie Database (TMDB) become nodes in a graph, two movies are linked when they share a genre, and each link is weighted by the Jaccard similarity of their genre lists. Leiden community detection groups the movies, and the groups' audience ratings are compared afterward.

**Deliverables:** [paper (Word)](final/research-paper.docx) · [paper (PDF)](final/research-paper.pdf) · [replication package](final/replication.zip)

Source: https://github.com/klaywork2005/lookback (branch `project-csci4150`)

## Files

| File | What it does |
| --- | --- |
| `import_movies.py` | Collects the catalog into `data/movies.sqlite3` (schema in `schema.sql`). Needs credentials in `.env`. |
| `final_analysis.py` | Builds the graph, finds communities, computes centrality and rating summaries. Runs offline in under a minute. |
| `figures.py` | Draws the paper's four figures from the saved results. |
| `deliverables.py` | Exports the paper to PDF (LibreOffice) and builds `replication.zip`. |

Outputs in `final/`:

- `results.json`: every number quoted in the paper
- `movies.csv.gz`: one row per movie with genres, community, rating, votes, degree, strength and estimated betweenness
- `genres.csv`: the genre-by-community table (paper Appendix A)
- `movie-genres.graphml.gz`: the bipartite movie–genre graph, which opens in Gephi or NetworkX
- `movie-nodes.png`, `genre-composition.png`, `ratings.png`, `vote-sensitivity.png`: Figures 1–4

## Reproduce the results

The SQLite snapshot used in the paper (170,800 movies, collected November 2026) is included in `replication.zip`. Extract it, then from PowerShell in that folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe final_analysis.py
.\.venv\Scripts\python.exe deliverables.py   # optional: PDF and zip
```

## Collect the data again (optional)

Copy `.env.example` to `.env`. Add the LookBack PostgreSQL connection details and a TMDB API Read Access Token, then run:

```powershell
.\.venv\Scripts\python.exe import_movies.py collect
.\.venv\Scripts\python.exe import_movies.py status
```

`collect` first copies the eligible movies from LookBack. It then pages through TMDB Discover for every other movie with a title, at least one genre, a 0–10 rating and at least five votes, leaving out adult and video entries. If the run is interrupted, run it again and it picks up where it stopped. TMDB ratings change over time, so a new collection will differ slightly from the paper's snapshot.

This product uses the TMDB API but is not endorsed or certified by TMDB.
