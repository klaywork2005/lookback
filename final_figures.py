"""Run python final_figures.py to draw the figures from the saved analysis."""

import csv
import gzip
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from textwrap import fill

import networkx as nx
import numpy as np
from matplotlib import ticker
from matplotlib.lines import Line2D

from figure_style import (
    BLUE,
    GRID,
    HEAT,
    INK,
    MUTED,
    chart,
    community_color,
    horizontal_grid,
    save_chart,
)
from genre_figures import (
    common_pairs,
    count_genres,
    genre_size,
    genre_table_figure,
    multi_genre_share,
    overlap_matrix,
    rating_distributions,
    summary_rows,
    vote_distributions,
)

OUTPUT = Path(__file__).resolve().parent / "final"


def load_movies(output):
    # CSV files store everything as text. Convert once so sorting and calculations use numbers.
    with gzip.open(output / "movies.csv.gz", "rt", encoding="utf-8") as source:
        movies = list(csv.DictReader(source))
    for movie in movies:
        for column in ("tmdb_id", "votes", "profile", "community", "degree"):
            movie[column] = int(movie[column])
        for column in ("rating", "strength", "estimated_betweenness"):
            movie[column] = float(movie[column])
    return movies


def group_label(group):
    main_genre = next(iter(group["genres"]))
    return f"C{group['id']}  {main_genre}-led"


def community_legend(ax, groups):
    handles = []
    for group in groups:
        handles.append(
            Line2D(
                [],
                [],
                marker="o",
                linestyle="",
                color=community_color(group["id"]),
                label=group_label(group),
            )
        )
    ax.legend(
        handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.015), ncol=min(4, len(groups))
    )


def example_graph(members):
    graph = nx.Graph()
    for group_id in sorted(members):
        # Choose widely rated titles; use TMDB ID to break ties consistently.
        ranked = sorted(members[group_id], key=lambda movie: (-movie["votes"], movie["tmdb_id"]))
        for movie in ranked[:3]:
            graph.add_node(movie["tmdb_id"], **movie)

    for first, second in combinations(graph.nodes, 2):
        first_genres = set(graph.nodes[first]["genres"].split(" | "))
        second_genres = set(graph.nodes[second]["genres"].split(" | "))
        shared = first_genres & second_genres
        if shared:
            similarity = len(shared) / len(first_genres | second_genres)
            graph.add_edge(first, second, weight=similarity)
    return graph


def draw_movies(graph, groups, output):
    # Keep node positions independent of ratings. The circle leaves room for real titles.
    positions = {}
    for index, node in enumerate(graph):
        angle = np.pi / 2 + 2 * np.pi * index / len(graph)
        positions[node] = (np.cos(angle), np.sin(angle))
    fig, ax = chart(
        "Shared genres among individual movies",
        f"Three most-voted titles per community. All {graph.number_of_edges()} shared-genre edges among these films are shown.",
        size=(12, 8),
        left=0.06,
        right=0.94,
        top=0.85,
        bottom=0.17,
    )
    widths = [0.4 + 4 * weight for _, _, weight in graph.edges(data="weight")]
    colors = [community_color(graph.nodes[node]["community"]) for node in graph]
    nx.draw_networkx_edges(graph, positions, ax=ax, width=widths, alpha=0.55, edge_color="#768993")
    nx.draw_networkx_nodes(
        graph,
        positions,
        ax=ax,
        node_color=colors,
        node_size=190,
        edgecolors="white",
        linewidths=1.2,
    )
    for node, (x, y) in positions.items():
        align = "center"
        if x > 0.15:
            align = "left"
        elif x < -0.15:
            align = "right"
        ax.text(
            x * 1.11,
            y * 1.14,
            fill(graph.nodes[node]["title"], 24),
            ha=align,
            va="center",
            fontsize=10,
        )
    ax.set(xlim=(-1.9, 1.9), ylim=(-1.32, 1.32), aspect="equal")
    ax.axis("off")
    community_legend(ax, groups)
    save_chart(
        fig,
        output / "movie-nodes.png",
        "Line width increases with Jaccard similarity. Node colors show memberships from the full-catalog analysis.",
    )


def combination_tree(tags, names):
    """Select strong edges for the drawing using Prim's maximum spanning tree algorithm."""
    # One bit per genre makes overlap counts fast for all possible neighbors of a profile.
    bits = {name: 1 << index for index, name in enumerate(names)}
    masks = np.array([sum(bits[tag] for tag in profile) for profile in tags], dtype=np.uint32)
    visited = np.zeros(len(tags), dtype=bool)
    best_weight = np.zeros(len(tags))
    best_neighbor = np.full(len(tags), -1)
    tree = nx.Graph()
    tree.add_nodes_from(range(len(tags)))
    for _ in tags:
        node = int(np.argmax(np.where(visited, -1, best_weight)))
        visited[node] = True
        if best_neighbor[node] >= 0:
            tree.add_edge(node, int(best_neighbor[node]), weight=best_weight[node])
        similarity = np.bitwise_count(masks & masks[node]) / np.bitwise_count(masks | masks[node])
        improved = (~visited) & (similarity > best_weight)
        best_weight[improved] = similarity[improved]
        best_neighbor[improved] = node
    return tree


def draw_combinations(movies, names, groups, output):
    counts = Counter()
    profile_tags = {}
    community = {}
    for movie in movies:
        profile = movie["profile"]
        counts[profile] += 1
        if profile not in profile_tags:
            profile_tags[profile] = movie["genres"].split(" | ")
            community[profile] = movie["community"]
    tags = [profile_tags[index] for index in range(len(counts))]
    tree = combination_tree(tags, names)

    fig, ax = chart(
        "The network of genre combinations",
        f"All {len(tags):,} combinations are shown. Color indicates Leiden community; larger nodes represent more films.",
        size=(11.8, 8.1),
        left=0.055,
        right=0.945,
        top=0.86,
        bottom=0.15,
    )
    # Place communities apart. Within a community, use the first two principal components
    # of its genre indicators so similar combinations tend to lie near one another.
    indicators = np.array([[name in profile for name in names] for profile in tags], dtype=float)
    positions = {}
    rng = np.random.default_rng(42)
    for group in groups:
        group_id = group["id"]
        nodes = [node for node in tree if community[node] == group_id]
        angle = 2 * np.pi * (group_id - 1) / len(groups)
        center = np.array([1.7 * np.cos(angle), 1.35 * np.sin(angle)])
        indicators_here = indicators[nodes]
        centered = indicators_here - indicators_here.mean(axis=0)
        directions, scales, _ = np.linalg.svd(centered, full_matrices=False)
        local = np.zeros((len(nodes), 2))
        dimensions = min(2, len(scales))
        local[:, :dimensions] = directions[:, :dimensions] * scales[:dimensions]
        local /= max(1, np.linalg.norm(local, axis=1).max())
        local += rng.normal(0, 0.014, local.shape)
        positions.update(zip(nodes, center + 0.85 * local))
        ax.text(
            center[0],
            center[1] + 0.85,
            f"C{group_id}",
            ha="center",
            weight="bold",
            color=community_color(group_id),
        )
    ordered = sorted(tree, key=counts.get)
    nx.draw_networkx_edges(tree, positions, ax=ax, width=0.5, alpha=0.25, edge_color="#597080")
    nx.draw_networkx_nodes(
        tree,
        positions,
        nodelist=ordered,
        ax=ax,
        node_size=[4 + 1.6 * np.sqrt(counts[node]) for node in ordered],
        node_color=[community_color(community[node]) for node in ordered],
        alpha=0.85,
        linewidths=0.1,
        edgecolors="white",
    )
    ax.axis("off")
    community_legend(ax, groups)
    save_chart(
        fig,
        output / "genre-combinations.png",
        "Visible edges form a maximum-similarity spanning tree. Clustering uses every shared-genre connection.",
    )


def community_ratings(members, groups, output):
    ids = [group["id"] for group in groups]
    samples = [[m["rating"] for m in members[group_id]] for group_id in ids]
    fig, ax = chart(
        "Audience ratings within Leiden communities",
        "Each film has equal weight. Boxes contain the middle 50% of movie ratings.",
        size=(10.8, 5.3),
        left=0.21,
        bottom=0.20,
        top=0.80,
    )
    boxes = ax.boxplot(
        samples,
        orientation="horizontal",
        patch_artist=True,
        showfliers=False,
        showmeans=True,
        widths=0.44,
        meanprops={"marker": "D", "markerfacecolor": INK, "markersize": 5},
        medianprops={"color": "white", "linewidth": 2},
    )
    for box, group_id in zip(boxes["boxes"], ids):
        box.set_facecolor(community_color(group_id))
    ax.set(
        yticks=range(1, len(groups) + 1),
        yticklabels=[group_label(g) for g in groups],
        xlim=(0, 10),
        xticks=range(11),
        xlabel="TMDB audience rating",
    )
    ax.invert_yaxis()
    horizontal_grid(ax)
    save_chart(
        fig,
        output / "ratings.png",
        "White line: median. Diamond: mean. Whiskers extend to observations within 1.5 interquartile ranges; outliers are hidden.",
    )


def community_composition(names, groups, output):
    # Normalize within each community. Multi-genre tagging allows a row to exceed 100% in total.
    fractions = [[g["genres"].get(name, 0) / g["n"] for name in names] for g in groups]
    fig, ax = chart(
        "Genre composition of Leiden communities",
        "Color shows the fraction of a community's films carrying each genre.",
        size=(12, 5.7),
        left=0.16,
        bottom=0.30,
        top=0.80,
    )
    image = ax.imshow(fractions, aspect="auto", cmap=HEAT, vmin=0, vmax=1)
    ax.set(
        yticks=range(len(groups)),
        yticklabels=[group_label(g) for g in groups],
        xticks=range(len(names)),
        xticklabels=names,
    )
    ax.tick_params(axis="x", labelrotation=55, labelsize=9)
    for label in ax.get_xticklabels():
        label.set_ha("right")
    for row, values in enumerate(fractions):
        for column in np.argsort(values)[-2:]:
            value = values[column]
            ax.text(
                column,
                row,
                f"{value:.0%}",
                ha="center",
                va="center",
                fontsize=9,
                color="white" if value > 0.54 else INK,
            )
    fig.colorbar(image, ax=ax, format=ticker.PercentFormatter(1), fraction=0.035, pad=0.025)
    save_chart(
        fig,
        output / "genre-composition.png",
        "The two largest shares in each row are labeled. Films can carry more than one genre.",
    )


def vote_sensitivity(groups, output):
    fig, ax = chart(
        "Community ratings at four vote thresholds",
        "Community assignments are held fixed as the minimum number of votes increases.",
        size=(10.8, 5.7),
        left=0.10,
        right=0.72,
        bottom=0.23,
        top=0.80,
    )
    thresholds = [p["cutoff"] for p in groups[0]["sensitivity"]]
    totals = [sum(group["sensitivity"][i]["n"] for group in groups) for i in range(len(thresholds))]
    for group in groups:
        values = [p["mean"] for p in group["sensitivity"]]
        ax.plot(
            range(len(values)),
            values,
            marker="o",
            color=community_color(group["id"]),
            linewidth=2,
            markeredgecolor="white",
            label=group_label(group),
        )
    ticks = [
        f"{threshold:,}+ votes\n{total:,} films" for threshold, total in zip(thresholds, totals)
    ]
    ax.set(xticks=range(len(ticks)), xticklabels=ticks, ylabel="Mean audience rating (0–10)")
    ax.grid(axis="y", color=GRID)
    ax.legend(loc="center left", bbox_to_anchor=(1.02, 0.5))
    save_chart(
        fig,
        output / "vote-sensitivity.png",
        "Higher cutoffs select a different set of films. Each remaining film counts once in its community's mean.",
    )


def make_figures(output=OUTPUT, refresh_data_files=False):
    """Read saved movie assignments once and draw both the catalog and community views."""
    results = json.loads((output / "results.json").read_text(encoding="utf-8"))
    groups = results["groups"]
    movies = load_movies(output)
    if len(movies) != results["n"]:
        raise ValueError("Movie assignments and analysis results have different catalog sizes.")

    genres, pairs = count_genres(movies)
    rows = summary_rows(genres, groups)
    genre_table_figure(rows, groups, output)
    genre_size(genres, len(movies), output)
    rating_distributions(genres, output)
    vote_distributions(genres, output)
    overlap_matrix(genres, pairs, output)
    common_pairs(pairs, output)
    multi_genre_share(genres, output)

    members = defaultdict(list)
    for movie in movies:
        members[movie["community"]].append(movie)
    graph = example_graph(members)
    draw_movies(graph, groups, output)
    draw_combinations(movies, results["genres"], groups, output)
    community_ratings(members, groups, output)
    community_composition(results["genres"], groups, output)
    vote_sensitivity(groups, output)

    # The figure-only command writes PNGs. A full analysis also refreshes its data exports.
    if refresh_data_files:
        nx.write_graphml(graph, output / "illustrated-movies.graphml")
        with (output / "genres.csv").open("w", encoding="utf-8-sig", newline="") as target:
            writer = csv.DictWriter(target, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    make_figures()
