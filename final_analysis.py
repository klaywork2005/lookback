"""Analyze the local SQLite snapshot and refresh its figures. No network calls are needed."""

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
DATABASE = ROOT / "data/movies.sqlite3"
OUT = ROOT / "final"
SEED = 42
SOURCES = 192
CUTOFFS = [5, 20, 100, 1000]
NO_PATH = 1_000_000_000


def load_catalog():
    """Read all films and group identical sets of genre labels into profiles."""
    with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)) as database:
        movies = {}
        for movie_id, title, rating, votes, source in database.execute(
            "SELECT tmdb_id, title, vote_average, vote_count, source FROM movies ORDER BY tmdb_id"
        ):
            movies[movie_id] = dict(
                tmdb_id=movie_id, title=title, rating=rating, votes=votes, source=source
            )

        names = [name for (name,) in database.execute("SELECT name FROM genres ORDER BY name")]
        # Give each genre one binary digit. A film's integer mask records all its labels.
        genre_bits = {name: 1 << index for index, name in enumerate(names)}
        movie_masks = defaultdict(int)
        for movie_id, name in database.execute(
            "SELECT movie_id, name FROM movie_genres JOIN genres ON genre_id = tmdb_id"
        ):
            movie_masks[movie_id] |= genre_bits[name]

    if movies.keys() != movie_masks.keys():
        raise ValueError("Each movie in the analysis needs at least one genre.")
    masks = sorted(set(movie_masks.values()))
    profile_numbers = {mask: index for index, mask in enumerate(masks)}
    counts = np.zeros(len(masks), dtype=int)
    for movie_id, movie in movies.items():
        profile = profile_numbers[movie_masks[movie_id]]
        movie["profile"] = profile
        counts[profile] += 1

    labels = [[name for name in names if mask & genre_bits[name]] for mask in masks]
    return movies, names, np.array(masks, dtype=np.uint32), labels, counts


def similarities(masks):
    """Calculate Jaccard weights and exact integer costs for shortest paths."""
    shared = np.bitwise_count(masks[:, None] & masks)
    distinct = np.bitwise_count(masks[:, None] | masks)
    weights = shared / distinct
    # Reciprocal weights can be fractions. Multiplying by their common denominator
    # lets us recognize equally short paths without a floating-point comparison.
    max_genres = int(np.bitwise_count(masks).max())
    scale = math.lcm(*range(1, max_genres + 1))
    costs = np.full(shared.shape, NO_PATH, dtype=np.int64)
    np.floor_divide(distinct.astype(np.int64) * scale, shared, out=costs, where=shared > 0)
    np.fill_diagonal(costs, NO_PATH)
    return weights, costs


def shortest_distances(costs, source):
    """Dijkstra's algorithm on genre profiles. Return distances and visiting order."""
    distances = np.full(len(costs), NO_PATH, dtype=np.int64)
    distances[source] = 0
    pending = distances.copy()
    order = []
    while pending.min() < NO_PATH:
        nearest = pending.min()
        tied = np.flatnonzero(pending == nearest)
        order.extend(tied)
        for profile in tied:
            # Each row contains the cost of moving to every other profile.
            proposed = nearest + costs[profile]
            shorter = proposed < distances
            distances[shorter] = proposed[shorter]
            pending[shorter] = proposed[shorter]
        pending[tied] = NO_PATH
    return distances, order


def bridge_scores(costs, counts, source_counts):
    """Estimate movie betweenness from sampled sources and all reachable destinations."""
    scores = np.zeros(len(counts))
    for source, frequency in source_counts.items():
        distances, order = shortest_distances(costs, source)
        paths = np.zeros(len(counts))
        paths[source] = 1
        copies = counts.copy()
        copies[source] = 1  # A sampled source is one movie in this profile.
        predecessors = {}

        # Count shortest paths to a representative movie in each profile.
        for destination in order[1:]:
            previous = np.flatnonzero(distances + costs[destination] == distances[destination])
            predecessors[destination] = previous
            paths[destination] = np.dot(paths[previous], copies[previous])

        # Walk back along the shortest paths. Each destination represents several films.
        dependency = np.zeros(len(counts))
        for destination in reversed(order[1:]):
            previous = predecessors[destination]
            share = paths[previous] / paths[destination]
            dependency[previous] += share * (1 + dependency[destination]) * counts[destination]
        dependency[source] = 0
        scores += frequency * dependency

    total = int(counts.sum())
    samples = sum(source_counts.values())
    return scores * total / (samples * (total - 1) * (total - 2))


def aggregate_weights(weights, counts):
    # Different profiles form a complete bipartite graph when they share a genre.
    # Within a profile, each unordered pair of movies contributes one edge of weight 1.
    combined = weights * counts[:, None] * counts
    np.fill_diagonal(combined, counts * (counts - 1) / 2)
    return combined


def check_compression(masks, weights, costs, counts):
    """Compare a small, explicitly expanded network with the compressed calculations."""
    rng = np.random.default_rng(SEED)
    chosen = rng.choice(len(masks), 32, replace=False)
    sizes = np.minimum(counts[chosen], rng.integers(1, 5, size=len(chosen)))
    profiles = np.repeat(np.arange(len(chosen)), sizes)
    scale = math.lcm(*range(1, int(np.bitwise_count(masks).max()) + 1))
    graph = nx.Graph()
    graph.add_nodes_from(range(len(profiles)))
    for first, profile in enumerate(profiles):
        for second in range(first):
            other = profiles[second]
            weight = weights[chosen[profile], chosen[other]]
            if weight > 0:
                cost = scale if profile == other else int(costs[chosen[profile], chosen[other]])
                graph.add_edge(first, second, weight=weight, dist=cost)

    subset = np.ix_(chosen, chosen)
    degree = (weights[subset] > 0) @ sizes - 1
    assert np.array_equal(degree[profiles], [graph.degree(node) for node in graph])

    expected = nx.betweenness_centrality(graph, weight="dist")
    actual = bridge_scores(costs[subset], sizes, dict(enumerate(sizes)))
    assert np.allclose(actual[profiles], [expected[node] for node in graph], atol=1e-12)

    # Use the same partition in both graphs. This tests the weights, independently of Leiden.
    movie_groups = [set(np.flatnonzero(profiles % 3 == group)) for group in range(3)]
    profile_groups = [set(range(group, len(chosen), 3)) for group in range(3)]
    reduced = nx.from_numpy_array(aggregate_weights(weights[subset], sizes))
    assert math.isclose(
        nx.community.modularity(reduced, profile_groups),
        nx.community.modularity(graph, movie_groups),
        abs_tol=1e-12,
    )


def communities(weights, counts, movie_profiles):
    graph = ig.Graph.Weighted_Adjacency(
        aggregate_weights(weights, counts), mode="upper", loops="once"
    )
    runs = []
    for method, seed in [("Leiden", SEED), ("Leiden", 7), ("Leiden", 2026), ("Louvain", SEED)]:
        ig.set_random_number_generator(random.Random(seed))
        if method == "Leiden":
            partition = graph.community_leiden(
                weights="weight", objective_function="modularity", resolution=1, n_iterations=-1
            )
        else:
            partition = graph.community_multilevel(weights="weight", resolution=1)
        assignment = np.array(partition.membership)
        if not runs:
            # C1 always names the largest community in the baseline run.
            group_sizes = np.bincount(assignment, weights=counts)
            ordered = sorted(set(assignment), key=lambda group: -group_sizes[group])
            numbers = {group: rank for rank, group in enumerate(ordered, 1)}
            baseline = np.array([numbers[group] for group in assignment])
        # Expand labels back to movies so common profiles carry their proper weight.
        agreement = ig.compare_communities(
            baseline[movie_profiles], assignment[movie_profiles], method="adjusted_rand"
        )
        runs.append(
            dict(
                method=method,
                seed=seed,
                groups=len(partition),
                q=partition.modularity,
                ari=agreement,
            )
        )
    return baseline, runs, graph


def save_assignments(movies, labels, assignment, degree, strength, betweenness):
    grouped = defaultdict(list)
    genre_names = [" | ".join(tags) for tags in labels]
    fields = [
        "tmdb_id",
        "title",
        "genres",
        "rating",
        "votes",
        "source",
        "profile",
        "community",
        "degree",
        "strength",
        "estimated_betweenness",
    ]
    with gzip.open(OUT / "movies.csv.gz", "wt", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields)
        writer.writeheader()
        for movie in movies.values():
            profile = movie["profile"]
            movie.update(
                community=int(assignment[profile]),
                degree=int(degree[profile]),
                strength=float(strength[profile]),
                estimated_betweenness=float(betweenness[profile]),
                genres=genre_names[profile],
            )
            grouped[movie["community"]].append(movie)
            writer.writerow(movie)
    return grouped


def summarize_communities(grouped, labels, counts, assignment):
    summaries = []
    for group, members in sorted(grouped.items()):
        ratings = [movie["rating"] for movie in members]
        votes = [movie["votes"] for movie in members]
        genre_counts = Counter()
        for profile in np.flatnonzero(assignment == group):
            for genre in labels[profile]:
                genre_counts[genre] += int(counts[profile])
        # Keep the genre partition fixed when comparing different minimum vote counts.
        sensitivity = []
        for cutoff in CUTOFFS:
            selected = [movie["rating"] for movie in members if movie["votes"] >= cutoff]
            sensitivity.append(
                dict(cutoff=cutoff, n=len(selected), mean=mean(selected) if selected else None)
            )
        summaries.append(
            dict(
                id=group,
                n=len(members),
                mean=mean(ratings),
                median=median(ratings),
                median_votes=median(votes),
                genres=dict(genre_counts.most_common()),
                sensitivity=sensitivity,
            )
        )
    return summaries


def save_incidence_graph(movies, names, labels):
    # A movie-to-genre edge needs much less space than billions of movie-to-movie edges.
    graph = nx.Graph(model="Movie-genre incidence; project movie nodes with Jaccard overlap.")
    graph.add_nodes_from((genre, {"kind": "genre"}) for genre in names)
    for movie_id, movie in movies.items():
        graph.add_node(
            movie_id,
            kind="movie",
            title=movie["title"],
            rating=movie["rating"],
            votes=movie["votes"],
            community=movie["community"],
        )
        graph.add_edges_from((movie_id, genre) for genre in labels[movie["profile"]])
    nx.write_graphml(graph, OUT / "movie-genres.graphml.gz", infer_numeric_types=True)
    return graph.number_of_edges()


def main():
    OUT.mkdir(exist_ok=True)
    movies, names, masks, labels, counts = load_catalog()
    total = len(movies)
    profiles = np.array([movie["profile"] for movie in movies.values()])
    weights, costs = similarities(masks)
    check_compression(masks, weights, costs, counts)

    # Count neighbors across all profiles, then subtract the movie itself.
    degree = (weights > 0) @ counts - 1
    strength = weights @ counts - 1
    edges = int(degree @ counts) // 2
    print(f"{total:,} movies, {len(masks):,} profiles, {edges:,} movie edges.", flush=True)

    assignment, runs, graph = communities(weights, counts, profiles)
    components = [int(counts[component].sum()) for component in graph.connected_components()]
    # Removing one film can only disconnect the network if its profile has no other films.
    cut_profiles = {profile for profile in graph.articulation_points() if counts[profile] == 1}
    connected = True
    for group in set(assignment):
        members = np.flatnonzero(assignment == group).tolist()
        if not graph.induced_subgraph(members).is_connected():
            connected = False
    from study_checks import resolution_sweep, sample_bridges, finish_checks
    sweep = resolution_sweep(graph, profiles, assignment)
    del graph

    source_ids = random.Random(SEED).sample(list(movies), min(total, SOURCES))
    source_counts = Counter(movies[movie_id]["profile"] for movie_id in source_ids)
    betweenness = bridge_scores(costs, counts, source_counts)
    bridges = sample_bridges(movies, counts, costs, bridge_scores, betweenness)
    finish_checks(OUT, sweep, bridges, movies, names, labels, assignment, counts)
    grouped = save_assignments(movies, labels, assignment, degree, strength, betweenness)
    summaries = summarize_communities(grouped, labels, counts, assignment)
    incidences = save_incidence_graph(movies, names, labels)
    assert incidences == sum(int(count) * len(tags) for count, tags in zip(counts, labels))

    results = {
        "n": total,
        "profiles": len(masks),
        "edges": edges,
        "density": edges / math.comb(total, 2),
        "components": sorted(components, reverse=True),
        "cut_movies": [m["title"] for m in movies.values() if m["profile"] in cut_profiles],
        "all_communities_connected": connected,
        "runs": runs,
        "groups": summaries,
        "genres": names,
        "sources": dict(Counter(m["source"] for m in movies.values())),
        "median_votes": median(m["votes"] for m in movies.values()),
        "low_votes": sum(m["votes"] < 20 for m in movies.values()),
        "sample_sources": len(source_ids),
        "incidences": incidences,
        "profile_edges": int(np.count_nonzero(np.triu(weights, 1))),
    }
    for metric in ("degree", "strength", "estimated_betweenness"):
        highest = max(m[metric] for m in movies.values())
        tied = [m for m in movies.values() if math.isclose(m[metric], highest, rel_tol=1e-12)]
        example = max(tied, key=lambda movie: movie["votes"])
        results[metric] = dict(movie=example["title"], value=highest, ties=len(tied))
    (OUT / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    from final_figures import make_figures

    make_figures(OUT, refresh_data_files=True)


if __name__ == "__main__":
    main()

