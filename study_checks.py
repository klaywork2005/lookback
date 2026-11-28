"""Sensitivity checks for the CSCI 4150 movie network."""
import csv
import json
import random
from collections import Counter

import igraph as ig
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

RESOLUTIONS = (0.25, 0.50, 0.75, 1.00, 1.25, 1.50, 2.00, 3.00)
NAMES = ["Drama-led", "Comedy-led", "Thriller/horror-led", "Documentary-led"]


def resolution_sweep(graph, profiles, baseline):
    """Compare partitions at the movie level, including repeated genre profiles."""
    reference = baseline[profiles]
    rows = []
    for gamma in RESOLUTIONS:
        ig.set_random_number_generator(random.Random(42))
        partition = graph.community_leiden(weights="weight", objective_function="modularity",
                                           resolution=gamma, n_iterations=-1)
        membership = np.array(partition.membership)[profiles]
        sizes = sorted(np.bincount(membership).tolist(), reverse=True)
        ari = ig.compare_communities(reference, membership, method="adjusted_rand")
        rows.append(dict(resolution=gamma, communities=len(sizes), sizes=sizes, ari=ari))
    return rows


def sample_bridges(movies, counts, costs, estimator, baseline):
    results = []
    for seed, size in [(42, 192), (7, 192), (2026, 384)]:
        scores = baseline
        if seed != 42:
            ids = random.Random(seed).sample(list(movies), size)
            sources = Counter(movies[i]["profile"] for i in ids)
            scores = estimator(costs, counts, sources)
        top = np.isclose(scores, max(scores), rtol=1e-12, atol=0)
        winners = [m for m in movies.values() if top[m["profile"]]]
        example = max(winners, key=lambda m: m["votes"])
        results.append(dict(seed=seed, sources=size, movie=example["title"],
                            ties=len(winners), score=float(max(scores))))
    return results


def rating_summary(movies, names, labels, groups, output):
    records = list(movies.values())
    profiles = np.array([m["profile"] for m in records])
    ratings = np.array([m["rating"] for m in records])
    votes = np.array([m["votes"] for m in records])
    membership = groups[profiles]
    grand_mean = ratings.mean()
    # Use the median vote count as a transparent common prior strength.
    prior_votes = np.median(votes)
    adjusted = (votes * ratings + prior_votes * grand_mean) / (votes + prior_votes)
    between = 0
    summary = []
    for group in sorted(set(membership)):
        mask = membership == group
        values = ratings[mask]
        q1, q3 = np.percentile(values, [25, 75])
        between += mask.sum() * (values.mean() - grand_mean) ** 2
        summary.append(dict(group=int(group), mean=values.mean(), sd=values.std(),
                            q1=q1, q3=q3, weighted=np.average(values, weights=votes[mask]),
                            adjusted=adjusted[mask].mean()))
    eta = between / ((ratings - grand_mean) ** 2).sum()
    rows = []
    for name in names:
        tagged = np.array([name in tags for tags in labels])[profiles]
        for group in range(1, 5):
            subset = ratings[tagged & (membership == group)]
            rows.append(dict(genre=name, all_count=int(tagged.sum()), all_mean=ratings[tagged].mean(),
                             community=group, count=len(subset), mean=subset.mean() if len(subset) else None))
    with (output / "genre-community-ratings.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return dict(eta_squared=eta, overall=grand_mean, prior_votes=prior_votes, groups=summary)


def draw_checks(output, sweep, sizes, catalog_size, genre_count, profile_count):
    fig, ax = plt.subplots(figsize=(7.0, 3.0), layout="constrained")
    x = [row["resolution"] for row in sweep]
    y = [row["communities"] for row in sweep]
    ax.plot(x, y, color="#216778", marker="o")
    for a, b in zip(x, y):
        ax.annotate(str(b), (a, b), xytext=(0, 7), textcoords="offset points", ha="center")
    ax.set(xlabel="Leiden resolution", ylabel="Number of communities", xticks=x,
           ylim=(0, max(y)*1.2))
    ax.spines[["top", "right"]].set_visible(False)
    fig.savefig(output / "resolution-sweep.png", dpi=220)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7.0, 2.5), layout="constrained")
    ax.axis("off")
    stages = [f"{catalog_size:,} movies\n{genre_count} genre labels",
              f"Shared tags\n{profile_count:,} profiles", "Leiden\nresolution 1",
              "Compare mean\nmovie ratings"]
    for i, label in enumerate(stages):
        x = .125 + i*.25
        ax.text(x, .76, label, ha="center", va="center", transform=ax.transAxes,
                bbox=dict(boxstyle="round,pad=.5", facecolor="#edf5f5", edgecolor="#37717a"))
        if i < 3:
            ax.annotate("", xy=(x+.16,.76), xytext=(x+.096,.76), xycoords="axes fraction",
                        arrowprops=dict(arrowstyle="->", color="#37717a"))
    for i, (name, size) in enumerate(zip(NAMES, sizes)):
        ax.text(.125+i*.25, .26, f"{name}\n{size:,} ({size/catalog_size:.1%})",
                transform=ax.transAxes, ha="center", va="center", fontsize=10)
    ax.text(.5,.45,"Membership at resolution 1",transform=ax.transAxes,ha="center",
            fontsize=10,color="#326572")
    fig.savefig(output / "study-design.png", dpi=220)
    plt.close(fig)


def finish_checks(output, sweep, bridges, movies, names, labels, groups, counts):
    ratings = rating_summary(movies, names, labels, groups, output)
    sizes = np.bincount(groups, weights=counts)[1:].astype(int)
    draw_checks(output, sweep, sizes, len(movies), len(names), len(labels))
    results = dict(resolutions=sweep, bridges=bridges, ratings=ratings)
    (output / "study-checks.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
