"""Draw the four figures used in the paper from the saved analysis.

    python figures.py      # redraw figures only; final_analysis.py calls this too

Figure 1  movie-nodes.png        small example of the movie network
Figure 2  genre-composition.png  which genres make up each community
Figure 3  ratings.png            rating spread in each community
Figure 4  vote-sensitivity.png   community means at higher vote cutoffs

Titles and captions live in the paper, so the images only carry axes and legends.
"""

import csv
import gzip
import json
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from textwrap import fill

import matplotlib

matplotlib.use("Agg")  # draw straight to files; no window needed
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
from matplotlib import ticker
from matplotlib.lines import Line2D

OUT = Path(__file__).resolve().parent / "final"
COLORS = {1: "#365d87", 2: "#b65c2b", 3: "#168073", 4: "#855789"}
NAMES = {1: "C1 Drama-led", 2: "C2 Comedy-led", 3: "C3 Thriller/horror-led",
         4: "C4 Documentary-led"}

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 11,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "legend.frameon": False,
})


def load_movies():
    with gzip.open(OUT / "movies.csv.gz", "rt", encoding="utf-8") as f:
        movies = list(csv.DictReader(f))
    for m in movies:
        m["tmdb_id"], m["votes"], m["community"] = int(m["tmdb_id"]), int(m["votes"]), int(m["community"])
        m["rating"] = float(m["rating"])
    return movies


def save(fig, name):
    fig.savefig(OUT / name, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def example_network(members):
    """Figure 1: the three most-voted movies per community and every edge among them."""
    graph = nx.Graph()
    for group in sorted(members):
        top = sorted(members[group], key=lambda m: (-m["votes"], m["tmdb_id"]))[:3]
        for m in top:
            graph.add_node(m["tmdb_id"], title=m["title"], community=group,
                           genres=set(m["genres"].split(" | ")))
    for a, b in combinations(graph.nodes, 2):
        ga, gb = graph.nodes[a]["genres"], graph.nodes[b]["genres"]
        if ga & gb:
            graph.add_edge(a, b, weight=len(ga & gb) / len(ga | gb))

    # Place the movies on a circle so every edge is visible.
    angle = {v: np.pi / 2 + 2 * np.pi * i / len(graph) for i, v in enumerate(graph)}
    pos = {v: (np.cos(a), np.sin(a)) for v, a in angle.items()}

    fig, ax = plt.subplots(figsize=(10, 7))
    widths = [0.4 + 4 * w for _, _, w in graph.edges(data="weight")]
    nx.draw_networkx_edges(graph, pos, ax=ax, width=widths, alpha=0.5, edge_color="#768993")
    nx.draw_networkx_nodes(graph, pos, ax=ax, node_size=220, edgecolors="white",
                           node_color=[COLORS[graph.nodes[v]["community"]] for v in graph])
    for v, (x, y) in pos.items():
        align = "left" if x > 0.15 else "right" if x < -0.15 else "center"
        ax.text(x * 1.1, y * 1.13, fill(graph.nodes[v]["title"], 24), ha=align, va="center")
    ax.set(xlim=(-1.9, 1.9), ylim=(-1.3, 1.3), aspect="equal")
    ax.axis("off")
    legend = [Line2D([], [], marker="o", ls="", color=COLORS[g], label=NAMES[g]) for g in COLORS]
    ax.legend(handles=legend, loc="upper center", bbox_to_anchor=(0.5, -0.02), ncol=2)
    save(fig, "movie-nodes.png")
    return graph


def genre_composition(results):
    """Figure 2: share of each community's movies that carry each genre."""
    names = results["genres"]
    groups = results["communities"]
    share = np.array([[g["genres"].get(name, 0) / g["n"] for name in names] for g in groups])

    fig, ax = plt.subplots(figsize=(11, 4.2))
    image = ax.imshow(share, aspect="auto", cmap="Blues", vmin=0, vmax=1)
    ax.set_yticks(range(len(groups)), [NAMES[g["id"]] for g in groups])
    ax.set_xticks(range(len(names)), names, rotation=55, ha="right")
    ax.tick_params(length=0)
    # Label the two most common genres in each community.
    for row, values in enumerate(share):
        for col in np.argsort(values)[-2:]:
            ax.text(col, row, f"{values[col]:.0%}", ha="center", va="center", fontsize=9,
                    color="white" if values[col] > 0.5 else "black")
    fig.colorbar(image, ax=ax, format=ticker.PercentFormatter(1), fraction=0.03, pad=0.02,
                 label="Share of community's movies")
    save(fig, "genre-composition.png")


def rating_boxes(members):
    """Figure 3: box plot of movie ratings in each community."""
    groups = sorted(members)
    fig, ax = plt.subplots(figsize=(10, 4))
    boxes = ax.boxplot([[m["rating"] for m in members[g]] for g in groups],
                       orientation="horizontal", patch_artist=True, showfliers=False,
                       showmeans=True, widths=0.5,
                       meanprops=dict(marker="D", markerfacecolor="black", markeredgecolor="black",
                                      markersize=5),
                       medianprops=dict(color="white", linewidth=2))
    for box, g in zip(boxes["boxes"], groups):
        box.set_facecolor(COLORS[g])
    ax.set_yticks(range(1, len(groups) + 1), [NAMES[g] for g in groups])
    ax.set(xlim=(0, 10), xticks=range(11), xlabel="TMDB audience rating (0-10)")
    ax.invert_yaxis()
    ax.grid(axis="x", color="#dddddd")
    ax.set_axisbelow(True)
    save(fig, "ratings.png")


def vote_cutoffs(results):
    """Figure 4: community means when only movies with more votes are kept."""
    groups = results["communities"]
    cutoffs = [c["cutoff"] for c in groups[0]["vote_cutoffs"]]
    totals = [sum(g["vote_cutoffs"][i]["n"] for g in groups) for i in range(len(cutoffs))]

    fig, ax = plt.subplots(figsize=(10, 4.5))
    for g in groups:
        ax.plot(range(len(cutoffs)), [c["mean"] for c in g["vote_cutoffs"]], marker="o",
                linewidth=2, color=COLORS[g["id"]], label=NAMES[g["id"]])
    ax.set_xticks(range(len(cutoffs)),
                  [f"{c:,}+ votes\n{t:,} movies" for c, t in zip(cutoffs, totals)])
    ax.set_ylabel("Mean rating")
    ax.grid(axis="y", color="#dddddd")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5))
    save(fig, "vote-sensitivity.png")


def make_figures():
    results = json.loads((OUT / "results.json").read_text(encoding="utf-8"))
    movies = load_movies()
    members = defaultdict(list)
    for m in movies:
        members[m["community"]].append(m)

    example_network(members)
    genre_composition(results)
    rating_boxes(members)
    vote_cutoffs(results)


if __name__ == "__main__":
    make_figures()
