"""Shared typography, colors and page layout for the movie figures."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

INK = "#172f40"
MUTED = "#516675"
GRID = "#dae2e6"
TEAL = "#087e81"
BLUE = "#345e86"
GOLD = "#bc6933"
GROUP_COLORS = ["#365d87", "#b65c2b", "#168073", "#855789", "#a17b20", "#5d6974"]
HEAT = LinearSegmentedColormap.from_list(
    "genre_overlap", ["#f3f7f7", "#a0cfca", "#368e94", "#124d67"]
)

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "text.color": INK,
        "axes.labelcolor": INK,
        "axes.edgecolor": GRID,
        "axes.axisbelow": True,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "xtick.color": MUTED,
        "ytick.color": INK,
        "xtick.major.size": 0,
        "ytick.major.size": 0,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
    }
)


def community_color(group_id):
    return GROUP_COLORS[(group_id - 1) % len(GROUP_COLORS)]


def chart(title, subtitle, *, size=(10.8, 7.6), left=0.20, right=0.94, bottom=0.15, top=0.85):
    """Reserve space for labels, method notes, and a consistent title above the axes."""
    fig, ax = plt.subplots(figsize=size)
    fig.subplots_adjust(left=left, right=right, bottom=bottom, top=top)
    fig.text(0.045, 0.968, title, fontsize=18, weight="bold", va="top")
    fig.text(0.045, 0.918, subtitle, fontsize=10.4, color=MUTED, va="top")
    return fig, ax


def save_chart(fig, path, note):
    # Fixed margins keep the same scale when figures are placed next to each other.
    fig.text(0.045, 0.028, note, color=MUTED, fontsize=9, va="bottom")
    fig.savefig(path, dpi=210, facecolor="white")
    plt.close(fig)


def horizontal_grid(ax):
    ax.grid(axis="x", color=GRID, linewidth=0.7)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", pad=8)
