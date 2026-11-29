"""Build the shared-genre movie network and answer the research question.

Run from the project folder:

    python final_analysis.py

The script reads data/movies.sqlite3 (made by import_movies.py), so no network
access is needed. It writes everything the paper reports into final/:

    results.json            every number quoted in the paper
    movies.csv.gz           one row per movie: genres, community, rating, centrality
    genres.csv              the genre-by-community table in Appendix A
    movie-genres.graphml.gz the movie-genre bipartite graph, for Gephi or NetworkX
    *.png                   the paper's figures (drawn by figures.py)

The paper sections that each step supports are noted in the comments.
"""

import csv
import gzip
import json
import math
import random
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
from statistics import mean, median

import igraph as ig
import networkx as nx
import numpy as np

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "data" / "movies.sqlite3"
OUT = ROOT / "final"

SEED = 42                    # main random seed for Leiden and the betweenness sample
CHECK_SEEDS = [7, 2026]      # extra Leiden seeds for the robustness check
SAMPLED_SOURCES = 192        # starting movies used to estimate betweenness
VOTE_CUTOFFS = [5, 20, 100, 1000]
NO_PATH = 1_000_000_000      # stands in for "infinite distance"


# ---------------------------------------------------------------------------
# 1. Load the catalog (paper Section 3: Dataset)
# ---------------------------------------------------------------------------

def load_catalog():
    """Read every movie and group movies that carry exactly the same genres.

    Each genre gets one bit, so a movie's genre list becomes one integer
    ("mask"). For example, if Comedy is bit 3 and Drama is bit 6, a
    Comedy-Drama movie has mask 0b1001000. Movies with the same mask form one
    genre profile. The catalog has 170,800 movies but only 3,014 profiles.
    """
    uri = DATABASE.as_uri() + "?mode=ro"  # open read-only so the snapshot never changes
    with closing(sqlite3.connect(uri, uri=True)) as db:
        movies = {}
        for movie_id, title, rating, votes, source in db.execute(
            "SELECT tmdb_id, title, vote_average, vote_count, source FROM movies ORDER BY tmdb_id"
        ):
            movies[movie_id] = dict(
                tmdb_id=movie_id, title=title, rating=rating, votes=votes, source=source
            )

        genre_names = [name for (name,) in db.execute("SELECT name FROM genres ORDER BY name")]
        genre_bit = {name: 1 << i for i, name in enumerate(genre_names)}
        movie_mask = defaultdict(int)
        for movie_id, name in db.execute(
            "SELECT movie_id, name FROM movie_genres JOIN genres ON genre_id = tmdb_id"
        ):
            movie_mask[movie_id] |= genre_bit[name]

    if movies.keys() != movie_mask.keys():
        raise ValueError("Every movie in the analysis needs at least one genre.")

    # Number the distinct masks 0, 1, 2, ... and count the movies in each.
    masks = sorted(set(movie_mask.values()))
    profile_of_mask = {mask: i for i, mask in enumerate(masks)}
    counts = np.zeros(len(masks), dtype=int)
    for movie_id, movie in movies.items():
        profile = profile_of_mask[movie_mask[movie_id]]
        movie["profile"] = profile
        counts[profile] += 1

    profile_genres = [[name for name in genre_names if mask & genre_bit[name]] for mask in masks]
    return movies, genre_names, np.array(masks, dtype=np.uint32), profile_genres, counts


# ---------------------------------------------------------------------------
# 2. Edge weights (paper Sections 4 and 6: Graph Model, Implementation)
# ---------------------------------------------------------------------------

def jaccard_weights(masks):
    """Jaccard similarity between every pair of genre profiles.

    weight = shared genres / distinct genres across both profiles.
    bitwise_count counts the 1-bits, so AND gives the shared genres and OR gives
    the union. The result is a 3,014 x 3,014 matrix.
    """
    shared = np.bitwise_count(masks[:, None] & masks)
    union = np.bitwise_count(masks[:, None] | masks)
    return shared / union


def path_costs(masks):
    """Edge lengths for shortest paths: 1 / weight, so similar movies are close.

    A weight of 1 gives length 1; a weight of 1/2 gives length 2. These lengths
    are fractions such as 7/3, and adding fractions in floating point can make
    two equally short paths look slightly different. Multiplying every length
    by one common denominator turns them into exact integers.
    """
    shared = np.bitwise_count(masks[:, None] & masks).astype(np.int64)
    union = np.bitwise_count(masks[:, None] | masks).astype(np.int64)
    most_genres = int(np.bitwise_count(masks).max())
    scale = math.lcm(*range(1, most_genres + 1))
    costs = np.full(shared.shape, NO_PATH, dtype=np.int64)
    np.floor_divide(union * scale, shared, out=costs, where=shared > 0)
    np.fill_diagonal(costs, NO_PATH)
    return costs, scale


def merged_weights(weights, counts):
    """Edge weights of the compressed graph with one node per genre profile.

    Between two profiles with m and n movies, all m * n movie pairs have the same
    Jaccard weight w, so one edge of weight m * n * w carries them all. Inside one
    profile, the m(m - 1) / 2 movie pairs each have weight 1, which becomes a
    self-loop. No movie pair is lost, so modularity is unchanged (paper Section 6).
    """
    merged = weights * counts[:, None] * counts
    np.fill_diagonal(merged, counts * (counts - 1) / 2)
    return merged


# ---------------------------------------------------------------------------
# 3. Betweenness (paper Section 5: Graph Problems and Methods)
# ---------------------------------------------------------------------------

def dijkstra(costs, source):
    """Shortest distances from one profile to all others.

    Returns the distances and the order in which profiles were settled.
    Profiles at the same distance are settled together.
    """
    distance = np.full(len(costs), NO_PATH, dtype=np.int64)
    distance[source] = 0
    frontier = distance.copy()  # tentative distances of unsettled profiles
    order = []
    while frontier.min() < NO_PATH:
        nearest = frontier.min()
        settled = np.flatnonzero(frontier == nearest)
        order.extend(settled)
        for profile in settled:
            through_here = nearest + costs[profile]
            better = through_here < distance
            distance[better] = through_here[better]
            frontier[better] = through_here[better]
        frontier[settled] = NO_PATH
    return distance, order


def estimate_betweenness(costs, counts, source_profiles):
    """Brandes' betweenness algorithm, run on profiles instead of single movies.

    For each sampled starting movie we (1) count shortest paths to every other
    movie and (2) walk back from the farthest movies, crediting each movie in the
    middle with its share of those paths. Every movie in a profile has the same
    paths, so one profile stands in for `counts[profile]` movies. The result is
    normalized and scaled up from the sample, as NetworkX does when k sources
    are sampled.
    """
    scores = np.zeros(len(counts))
    for source, times_sampled in source_profiles.items():
        distance, order = dijkstra(costs, source)
        movies_here = counts.copy()
        movies_here[source] = 1  # the starting point is one movie, not its whole profile

        # Forward pass: number of shortest paths reaching one movie of each profile.
        paths = np.zeros(len(counts))
        paths[source] = 1
        parents = {}
        for profile in order[1:]:
            on_a_shortest_path = distance + costs[profile] == distance[profile]
            parents[profile] = np.flatnonzero(on_a_shortest_path)
            paths[profile] = paths[parents[profile]] @ movies_here[parents[profile]]

        # Backward pass: each movie passes credit to the movies just before it.
        credit = np.zeros(len(counts))
        for profile in reversed(order[1:]):
            before = parents[profile]
            share = paths[before] / paths[profile]
            credit[before] += share * (1 + credit[profile]) * counts[profile]
        credit[source] = 0
        scores += times_sampled * credit

    n = int(counts.sum())
    samples = sum(source_profiles.values())
    return scores * n / (samples * (n - 1) * (n - 2))


# ---------------------------------------------------------------------------
# 4. Check the compression against an ordinary NetworkX graph (paper Section 6: Testing)
# ---------------------------------------------------------------------------

def check_compression(masks, weights, costs, scale, counts):
    """Build a small movie-level graph explicitly and compare it with the shortcuts.

    32 random profiles, each with 1-4 copies, are expanded into a normal
    NetworkX graph. Degree, betweenness and modularity from NetworkX must match
    the compressed versions used for the full catalog.
    """
    rng = np.random.default_rng(SEED)
    chosen = rng.choice(len(masks), 32, replace=False)
    copies = np.minimum(counts[chosen], rng.integers(1, 5, size=len(chosen)))
    profile_of = np.repeat(np.arange(len(chosen)), copies)  # profile of each test movie

    graph = nx.Graph()
    graph.add_nodes_from(range(len(profile_of)))
    for a, pa in enumerate(profile_of):
        for b in range(a):
            pb = profile_of[b]
            weight = weights[chosen[pa], chosen[pb]]
            if weight > 0:
                length = scale if pa == pb else int(costs[chosen[pa], chosen[pb]])
                graph.add_edge(a, b, weight=weight, length=length)

    small = np.ix_(chosen, chosen)
    degree = (weights[small] > 0) @ copies - 1
    assert np.array_equal(degree[profile_of], [graph.degree(v) for v in graph])

    expected = nx.betweenness_centrality(graph, weight="length")
    actual = estimate_betweenness(costs[small], copies, dict(enumerate(copies)))
    assert np.allclose(actual[profile_of], [expected[v] for v in graph], atol=1e-12)

    # Any grouping that keeps each profile together must score the same modularity.
    movie_groups = [set(np.flatnonzero(profile_of % 3 == g)) for g in range(3)]
    profile_groups = [set(range(g, len(chosen), 3)) for g in range(3)]
    compressed = nx.from_numpy_array(merged_weights(weights[small], copies))
    assert math.isclose(
        nx.community.modularity(compressed, profile_groups),
        nx.community.modularity(graph, movie_groups),
        abs_tol=1e-12,
    )


# ---------------------------------------------------------------------------
# 5. Communities (paper Sections 5 and 7)
# ---------------------------------------------------------------------------

def same_community_share(baseline, other, movie_profiles):
    """Share of movies that land in the matching community in two runs.

    Each community in `other` is matched to the baseline community it overlaps
    most, then we count the movies whose labels agree.
    """
    a, b = baseline[movie_profiles], other[movie_profiles]
    agree = 0
    for group in set(b):
        agree += Counter(a[b == group]).most_common(1)[0][1]
    return agree / len(a)


def find_communities(weights, counts, movie_profiles):
    """Leiden (main result) plus two more seeds and Louvain as checks."""
    graph = ig.Graph.Weighted_Adjacency(
        merged_weights(weights, counts), mode="upper", loops="once"
    )

    def leiden(seed):
        ig.set_random_number_generator(random.Random(seed))
        return graph.community_leiden(
            weights="weight", objective_function="modularity", resolution=1, n_iterations=-1
        )

    main = leiden(SEED)
    # Number communities C1, C2, ... from largest to smallest by movie count.
    sizes = np.bincount(main.membership, weights=counts)
    rank = {g: i for i, g in enumerate(sorted(range(len(main)), key=lambda g: -sizes[g]), 1)}
    assignment = np.array([rank[g] for g in main.membership])

    checks = [dict(method="Leiden", seed=SEED, communities=len(main), modularity=main.modularity,
                   same_community=1.0)]
    for seed in CHECK_SEEDS:
        run = leiden(seed)
        checks.append(dict(method="Leiden", seed=seed, communities=len(run),
                           modularity=run.modularity,
                           same_community=same_community_share(
                               assignment, np.array(run.membership), movie_profiles)))
    ig.set_random_number_generator(random.Random(SEED))
    louvain = graph.community_multilevel(weights="weight", resolution=1)
    checks.append(dict(method="Louvain", seed=SEED, communities=len(louvain),
                       modularity=louvain.modularity,
                       same_community=same_community_share(
                           assignment, np.array(louvain.membership), movie_profiles)))

    # Leiden promises connected communities; confirm it for the main run.
    connected = all(
        graph.induced_subgraph(np.flatnonzero(assignment == g).tolist()).is_connected()
        for g in set(assignment)
    )
    return assignment, checks, connected, graph


# ---------------------------------------------------------------------------
# 6. Ratings by community (paper Sections 7 and 8)
# ---------------------------------------------------------------------------

def rating_summary(movies, profile_genres, counts, assignment):
    """Mean, median and spread of ratings in each community, plus eta squared."""
    by_community = defaultdict(list)
    for movie in movies.values():
        by_community[movie["community"]].append(movie)

    all_ratings = np.array([m["rating"] for m in movies.values()])
    overall = all_ratings.mean()
    between = 0.0
    summaries = []
    for group, members in sorted(by_community.items()):
        ratings = np.array([m["rating"] for m in members])
        between += len(ratings) * (ratings.mean() - overall) ** 2

        genre_counts = Counter()
        for profile in np.flatnonzero(assignment == group):
            for genre in profile_genres[profile]:
                genre_counts[genre] += int(counts[profile])

        # Keep communities fixed and only raise the vote requirement (paper Figure 4).
        by_cutoff = []
        for cutoff in VOTE_CUTOFFS:
            kept = [m["rating"] for m in members if m["votes"] >= cutoff]
            by_cutoff.append(dict(cutoff=cutoff, n=len(kept), mean=mean(kept) if kept else None))

        summaries.append(dict(
            id=group,
            n=len(members),
            mean=float(ratings.mean()),
            median=float(np.median(ratings)),
            sd=float(ratings.std()),
            median_votes=median(m["votes"] for m in members),
            genres=dict(genre_counts.most_common()),
            vote_cutoffs=by_cutoff,
        ))

    # Eta squared: the share of rating variation that lies between communities.
    eta_squared = between / ((all_ratings - overall) ** 2).sum()
    return summaries, float(overall), float(eta_squared)


# ---------------------------------------------------------------------------
# 7. Output files
# ---------------------------------------------------------------------------

def save_movies(movies, profile_genres, degree, strength, betweenness):
    columns = ["tmdb_id", "title", "genres", "rating", "votes", "source", "profile",
               "community", "degree", "strength", "estimated_betweenness"]
    with gzip.open(OUT / "movies.csv.gz", "wt", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for movie in movies.values():
            p = movie["profile"]
            writer.writerow(dict(movie, genres=" | ".join(profile_genres[p]),
                                 degree=int(degree[p]), strength=float(strength[p]),
                                 estimated_betweenness=float(betweenness[p])))


def save_genre_table(movies, profile_genres, genre_names, communities):
    """One row per genre: size, ratings, and how its movies split across communities."""
    ratings, votes, split = defaultdict(list), defaultdict(list), defaultdict(Counter)
    for movie in movies.values():
        for genre in profile_genres[movie["profile"]]:
            ratings[genre].append(movie["rating"])
            votes[genre].append(movie["votes"])
            split[genre][movie["community"]] += 1
    rows = []
    for genre in genre_names:
        row = dict(genre=genre, movies=len(ratings[genre]), mean_rating=mean(ratings[genre]),
                   median_rating=median(ratings[genre]), median_votes=median(votes[genre]))
        for c in communities:
            row[f"C{c['id']}"] = split[genre][c["id"]]
        rows.append(row)
    with (OUT / "genres.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def save_bipartite_graph(movies, genre_names, profile_genres):
    """Save the movie-genre graph. Its 338,883 edges rebuild any movie-movie edge."""
    graph = nx.Graph(model="Movie-genre bipartite graph; project onto movies with Jaccard weights.")
    graph.add_nodes_from((genre, {"kind": "genre"}) for genre in genre_names)
    for movie_id, movie in movies.items():
        graph.add_node(movie_id, kind="movie", title=movie["title"], rating=movie["rating"],
                       votes=movie["votes"], community=movie["community"])
        graph.add_edges_from((movie_id, genre) for genre in profile_genres[movie["profile"]])
    nx.write_graphml(graph, OUT / "movie-genres.graphml.gz", infer_numeric_types=True)
    return graph.number_of_edges()


def top_movie(movies, metric):
    """Highest value of a metric; ties are broken by the most-voted movie."""
    best = max(m[metric] for m in movies.values())
    tied = [m for m in movies.values() if math.isclose(m[metric], best, rel_tol=1e-12)]
    example = max(tied, key=lambda m: m["votes"])
    return dict(movie=example["title"], genres=example["genres"], rating=example["rating"],
                votes=example["votes"], value=best, ties=len(tied))


# ---------------------------------------------------------------------------

def main():
    OUT.mkdir(exist_ok=True)
    movies, genre_names, masks, profile_genres, counts = load_catalog()
    movie_profiles = np.array([m["profile"] for m in movies.values()])
    n = len(movies)

    weights = jaccard_weights(masks)
    costs, scale = path_costs(masks)
    check_compression(masks, weights, costs, scale, counts)

    # Degree and strength for one movie of each profile. "- 1" removes the movie itself.
    degree = (weights > 0) @ counts - 1
    strength = weights @ counts - 1
    edges = int(degree @ counts) // 2
    print(f"{n:,} movies, {len(masks):,} genre profiles, {edges:,} movie edges.", flush=True)

    assignment, checks, connected, graph = find_communities(weights, counts, movie_profiles)
    components = [int(counts[c].sum()) for c in graph.connected_components()]
    # A single movie can only disconnect the graph if its profile holds just that movie.
    cut_profiles = {p for p in graph.articulation_points() if counts[p] == 1}
    print("Communities:", checks[0]["communities"], "modularity", round(checks[0]["modularity"], 4))

    sample = random.Random(SEED).sample(list(movies), SAMPLED_SOURCES)
    betweenness = estimate_betweenness(costs, counts, Counter(movies[i]["profile"] for i in sample))

    for movie in movies.values():
        p = movie["profile"]
        movie.update(community=int(assignment[p]), degree=int(degree[p]),
                     strength=float(strength[p]), estimated_betweenness=float(betweenness[p]),
                     genres=" | ".join(profile_genres[p]))

    communities, overall_mean, eta_squared = rating_summary(
        movies, profile_genres, counts, assignment)
    save_movies(movies, profile_genres, degree, strength, betweenness)
    save_genre_table(movies, profile_genres, genre_names, communities)
    membership_edges = save_bipartite_graph(movies, genre_names, profile_genres)

    results = {
        "movies": n,
        "sources": dict(Counter(m["source"] for m in movies.values())),
        "genres": genre_names,
        "multi_genre_movies": sum(len(profile_genres[m["profile"]]) > 1 for m in movies.values()),
        "genre_profiles": len(masks),
        "membership_edges": membership_edges,
        "movie_edges": edges,
        "possible_pairs": math.comb(n, 2),
        "density": edges / math.comb(n, 2),
        "mean_degree": edges * 2 / n,
        "components": sorted(components, reverse=True),
        "cut_vertices": [m["title"] for m in movies.values() if m["profile"] in cut_profiles],
        "communities_connected": connected,
        "community_checks": checks,
        "communities": communities,
        "overall_mean_rating": overall_mean,
        "eta_squared": eta_squared,
        "median_votes": median(m["votes"] for m in movies.values()),
        "betweenness_sources": SAMPLED_SOURCES,
        "top_degree": top_movie(movies, "degree"),
        "top_strength": top_movie(movies, "strength"),
        "top_betweenness": top_movie(movies, "estimated_betweenness"),
    }
    (OUT / "results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False),
                                      encoding="utf-8")

    from figures import make_figures
    make_figures()
    print("Wrote results and figures to", OUT)


if __name__ == "__main__":
    main()
