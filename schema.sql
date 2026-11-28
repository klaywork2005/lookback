PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS movies (
    tmdb_id INTEGER PRIMARY KEY CHECK (tmdb_id > 0),
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    vote_average REAL NOT NULL CHECK (vote_average BETWEEN 0 AND 10),
    vote_count INTEGER NOT NULL CHECK (vote_count >= 5),
    source TEXT NOT NULL CHECK (source IN ('azure', 'tmdb')),
    source_timestamp TEXT
) STRICT;
CREATE TABLE IF NOT EXISTS genres (
    tmdb_id INTEGER PRIMARY KEY CHECK (tmdb_id > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0)
) STRICT;
CREATE TABLE IF NOT EXISTS movie_genres (
    movie_id INTEGER NOT NULL REFERENCES movies(tmdb_id),
    genre_id INTEGER NOT NULL REFERENCES genres(tmdb_id),
    PRIMARY KEY (movie_id, genre_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS collection (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
) WITHOUT ROWID;
