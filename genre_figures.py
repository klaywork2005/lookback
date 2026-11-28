"""Descriptive figures for the catalog, including films with several genre labels."""

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from statistics import mean, median

import numpy as np
from matplotlib import ticker
from matplotlib.colors import Normalize

from figure_style import (
    BLUE,
    GOLD,
    GRID,
    HEAT,
    INK,
    MUTED,
    TEAL,
    chart,
    community_color,
    horizontal_grid,
    save_chart,
)


@dataclass
class Genre:
    ratings: list = field(default_factory=list)
    votes: list = field(default_factory=list)
    communities: Counter = field(default_factory=Counter)
    single_genre_movies: int = 0

    @property
    def count(self):
        return len(self.ratings)


def count_genres(movies):
    """Count each film once in each genre and once in each pair of its genres."""
    genres = defaultdict(Genre)
    pairs = Counter()
    for movie in movies:
        tags = sorted(set(movie["genres"].split(" | ")))
        pairs.update(combinations(tags, 2))
        for name in tags:
            genre = genres[name]
            genre.ratings.append(movie["rating"])
            genre.votes.append(movie["votes"])
            genre.communities[movie["community"]] += 1
            if len(tags) == 1:
                genre.single_genre_movies += 1
    return genres, pairs


def summary_rows(genres, groups):
    rows = []
    for name in sorted(genres):
        genre = genres[name]
        row = {
            "genre": name,
            "movies": genre.count,
            "mean_rating": mean(genre.ratings),
            "median_rating": median(genre.ratings),
            "median_votes": median(genre.votes),
        }
        for group in groups:
            group_id = group["id"]
            row[f"C{group_id}"] = genre.communities[group_id]
        rows.append(row)
    return rows


def genre_table_figure(rows, groups, output):
    """Keep the introductory table usable before community detection is introduced."""
    for show_membership in (False, True):
        headers = ["Genre", "Movies", "Mean rating", "Median rating", "Median votes"]
        if show_membership:
            headers.extend(f"C{group['id']}" for group in groups)
        title = (
            "Genre memberships after Leiden clustering"
            if show_membership
            else "The movie catalog by genre"
        )
        subtitle = (
            "Films appear once under every genre they carry. Audience ratings use a 0–10 scale."
        )
        fig, ax = chart(
            title, subtitle, size=(12, 7.9), left=0.045, right=0.955, top=0.855, bottom=0.095
        )
        ax.axis("off")
        cells = []
        for row in rows:
            values = [
                row["genre"],
                f"{row['movies']:,}",
                f"{row['mean_rating']:.2f}",
                f"{row['median_rating']:.2f}",
                f"{row['median_votes']:g}",
            ]
            if show_membership:
                for group in groups:
                    column = "C" + str(group["id"])
                    values.append(f"{row[column]:,}")
            cells.append(values)

        widths = [1.75, 1.10, 1.05, 1.15, 1.15] + [0.85] * (len(headers) - 5)
        table = ax.table(
            cellText=cells,
            colLabels=headers,
            cellLoc="right",
            colLoc="right",
            colWidths=np.array(widths) / sum(widths),
            bbox=(0, 0, 1, 1),
        )
        table.auto_set_font_size(False)
        table.set_fontsize(10)
        for (row, col), cell in table.get_celld().items():
            cell.set_linewidth(0)
            cell.PAD = 0.10
            if col == 0:
                cell.get_text().set_ha("left")
            if row == 0:
                cell.set_facecolor(INK if col < 5 else community_color(groups[col - 5]["id"]))
                cell.set_text_props(color="white", weight="bold")
            elif row % 2:
                cell.set_facecolor("#edf3f4")
        if show_membership:
            key = "     ".join(f"C{g['id']}  {next(iter(g['genres']))}-led" for g in groups)
            save_chart(
                fig,
                output / "genre-table-leiden.png",
                key + "     •     Community counts sum to the movie count in each row.",
            )
        else:
            save_chart(
                fig,
                output / "genre-table.png",
                "TMDB snapshot   •   Each movie has at least five votes. Averages give each movie equal weight.",
            )


def genre_size(genres, total, output):
    names = sorted(genres, key=lambda name: -genres[name].count)
    counts = [genres[name].count for name in names]
    fig, ax = chart(
        "How many films carry each genre?",
        f"Coverage in the full catalog of {total:,} distinct TMDB movies.",
    )
    bars = ax.barh(names, counts, height=0.64, color=BLUE)
    ax.bar_label(bars, labels=[f"{n:,}" for n in counts], padding=5, fontsize=9)
    ax.invert_yaxis()
    ax.set(xlim=(0, max(counts) * 1.13), xlabel="Movies carrying the genre")
    ax.xaxis.set_major_formatter(ticker.StrMethodFormatter("{x:,.0f}"))
    horizontal_grid(ax)
    save_chart(
        fig,
        output / "genre-size.png",
        "Source: TMDB catalog. A movie with multiple labels appears in more than one bar.",
    )


def rating_distributions(genres, output):
    names = sorted(genres, key=lambda name: -median(genres[name].ratings))
    # Half-point bins keep discrete TMDB ratings visible without smoothing them.
    bins = np.linspace(0, 10, 21)
    shares = []
    for name in names:
        counts, _ = np.histogram(genres[name].ratings, bins=bins)
        shares.append(counts / genres[name].count)
    peak = np.max(shares)
    fig, ax = chart(
        "Audience rating distributions",
        "Within-genre frequency by half-point rating interval. The short amber line marks the median.",
    )
    for row, (name, share) in enumerate(zip(names, shares)):
        baseline = row + 0.36
        height = 0.88 * share / peak
        ax.stairs(baseline - height, bins, baseline=baseline, fill=True, color="#9bcac9")
        ax.stairs(baseline - height, bins, baseline=None, color="#366f78", linewidth=0.8)
        middle = median(genres[name].ratings)
        ax.vlines(middle, baseline - 0.32, baseline + 0.06, color="#9c4618", linewidth=2)
    ax.set(
        xlim=(0, 10),
        ylim=(len(names) - 0.42, -0.66),
        yticks=range(len(names)),
        yticklabels=names,
        xticks=range(11),
        xlabel="TMDB audience rating",
    )
    horizontal_grid(ax)
    save_chart(
        fig,
        output / "genre-ratings.png",
        "All rows use the same height scale. Each film contributes its stored average rating once per genre.",
    )


def vote_distributions(genres, output):
    names = sorted(genres, key=lambda name: -median(genres[name].votes))
    fig, ax = chart(
        "How much audience feedback does each genre have?",
        "Median votes per film and the spread of vote counts within each genre.",
    )
    for row, name in enumerate(names):
        p10, q1, middle, q3, p90 = np.percentile(genres[name].votes, [10, 25, 50, 75, 90])
        ax.hlines(row, p10, p90, color="#7f919e", linewidth=1.6)
        ax.hlines(row, q1, q3, color=BLUE, linewidth=5)
        ax.plot(middle, row, "o", color=GOLD, markeredgecolor="white", markersize=6)
    ax.set_xscale("log")
    ax.set(yticks=range(len(names)), yticklabels=names, xlabel="Votes per movie (log scale)")
    ax.invert_yaxis()
    ax.xaxis.set_major_formatter(ticker.StrMethodFormatter("{x:,.0f}"))
    horizontal_grid(ax)
    save_chart(
        fig,
        output / "genre-votes.png",
        "Thin line: 10th–90th percentiles. Thick line: middle 50%. Amber dot: median. Minimum eligibility: five votes.",
    )


def overlap_matrix(genres, pairs, output):
    names = sorted(genres)
    overlap = np.zeros((len(names), len(names)))
    # Jaccard here compares two genres' sets of movies, not two movies' sets of genres.
    for row, name in enumerate(names):
        for col, other in enumerate(names[:row]):
            shared = pairs[other, name]
            union = genres[name].count + genres[other].count - shared
            overlap[row, col] = shared / union
    triangle = np.tri(len(names), k=-1, dtype=bool)
    shown = np.ma.array(overlap, mask=~triangle)
    fig, ax = chart(
        "Overlap between genre labels",
        "Percentage of films carrying both labels among those carrying either label.",
        size=(11.7, 9.3),
        left=0.16,
        right=0.95,
        bottom=0.20,
        top=0.875,
    )
    vmax = max(0.01, float(overlap.max()))
    im = ax.imshow(
        shown, cmap=HEAT, norm=Normalize(0, vmax), aspect="auto", interpolation="nearest"
    )
    for row in range(len(names)):
        for col in range(row):
            value = overlap[row, col]
            ax.text(
                col,
                row,
                f"{100 * value:.0f}",
                ha="center",
                va="center",
                fontsize=7.5,
                color="white" if value / vmax > 0.58 else INK,
            )
    ax.set(xticks=range(len(names)), xticklabels=names, yticks=range(len(names)), yticklabels=names)
    ax.tick_params(labelsize=9)
    ax.tick_params(axis="x", labelrotation=55)
    for label in ax.get_xticklabels():
        label.set_ha("right")
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.colorbar(
        im,
        ax=ax,
        pad=0.035,
        shrink=0.68,
        format=ticker.PercentFormatter(xmax=1),
        label="Jaccard overlap",
    )
    save_chart(
        fig,
        output / "genre-overlap.png",
        "Cells show whole percentages. A displayed 0 can represent positive overlap below 0.5%. Each pair appears once.",
    )


def common_pairs(pairs, output):
    # Raw frequencies answer a different question from the size-adjusted overlap matrix.
    top = sorted(pairs.items(), key=lambda item: (-item[1], item[0]))[:12]
    labels = [f"{first}  +  {second}" for (first, second), count in top]
    counts = [count for pair, count in top]
    fig, ax = chart(
        "Genre pairs that occur together most often",
        "The 12 most frequent unordered pairs across the catalog.",
        left=0.27,
        size=(10.8, 6.6),
    )
    ax.hlines(range(len(top)), 0, counts, color="#accdce", linewidth=2.5)
    ax.scatter(counts, range(len(top)), color=TEAL, s=41, zorder=3)
    for row, count in enumerate(counts):
        ax.annotate(
            f"{count:,}",
            (count, row),
            xytext=(8, 0),
            textcoords="offset points",
            va="center",
            fontsize=9,
        )
    ax.set(
        yticks=range(len(top)),
        yticklabels=labels,
        xlim=(0, max(counts) * 1.15),
        xlabel="Movies tagged with both genres",
    )
    ax.invert_yaxis()
    horizontal_grid(ax)
    ax.xaxis.set_major_formatter(ticker.StrMethodFormatter("{x:,.0f}"))
    save_chart(
        fig,
        output / "genre-pairs.png",
        "Movies can carry additional genres. Each film counts once for each distinct pair it contains.",
    )


def multi_genre_share(genres, output):
    shares = {name: 1 - genre.single_genre_movies / genre.count for name, genre in genres.items()}
    names = sorted(shares, key=shares.get, reverse=True)
    multi = np.array([shares[name] for name in names])
    fig, ax = chart(
        "How often does a genre appear with another label?",
        "Share of movies in each genre that also carry at least one other TMDB genre.",
    )
    ax.barh(names, multi, color=TEAL, height=0.63)
    ax.barh(names, 1 - multi, left=multi, color="#dce5e8", height=0.63)
    for row, value in enumerate(multi):
        ax.text(
            value - 0.015, row, f"{value:.1%}", ha="right", va="center", fontsize=9, color="white"
        )
    ax.set(xlim=(0, 1), xlabel="Share of movies within the genre")
    ax.xaxis.set_major_formatter(ticker.PercentFormatter(1))
    ax.invert_yaxis()
    horizontal_grid(ax)
    save_chart(
        fig,
        output / "genre-multi-share.png",
        "Teal: two or more genre labels. Gray: this genre alone. Each bar represents 100% of the films carrying that label.",
    )
