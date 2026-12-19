"""Figures of a validation: observed against assigned trips per section, and single trips.

Needs matplotlib, which is not a dependency of the package. A background map is added when
contextily is installed and there is a connection, and left out otherwise.
"""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from .scores import PeriodComparison

STATUS_COLOURS = {"hit": "tab:green", "missed": "tab:red", "outside": "grey"}


def _pyplot() -> Any:
    import matplotlib.pyplot as plt

    return plt


def add_basemap(ax: Any, crs: str = "EPSG:3857") -> None:
    """Add a light grey background map when contextily and a connection are available."""
    try:
        import contextily as cx  # type: ignore[import-not-found,import-untyped,unused-ignore]

        cx.add_basemap(ax, source=cx.providers.Esri.WorldGrayCanvas, crs=crs, attribution_size=6)
    except Exception:  # noqa: BLE001 - no contextily or no connection: the figure works without
        return


def plot_scatter_and_histogram(name: str, comparison: PeriodComparison, minimum: int = 20) -> Any:
    """Assigned against observed trips per section, the relative difference, and the pairs."""
    plt = _pyplot()
    edges = comparison.edges
    fig, (ax1, ax2, ax3) = plt.subplots(1, 3, figsize=(20, 5.5))
    ax1.scatter(edges["observed"], edges["assigned"], s=14, alpha=0.6)
    top = max(edges["observed"].max(), edges["assigned"].max(), 1) * 1.2
    ax1.plot([0, top], [0, top], "k--", lw=1, label="1:1")
    ax1.set(xscale="symlog", yscale="symlog", xlim=(0, top), ylim=(0, top))
    ax1.set(xlabel="Observed trips per section", ylabel="Assigned trips per section")
    ax1.set_title(f"{name}: assigned against observed")
    ax1.legend()
    rel = edges.loc[edges["observed"] >= minimum, "rel_diff"]
    ax2.hist(rel.clip(-1, 2), bins=np.linspace(-1, 2, 49), color="tab:blue", edgecolor="white")
    ax2.axvline(0, color="k", lw=1)
    ax2.axvline(rel.median(), color="tab:red", ls="--", label=f"median {rel.median():+.1%}")
    ax2.set(xlabel="(assigned - observed) / observed, cut at -100 % and 200 %", ylabel="Sections")
    ax2.set_title(f"Relative difference, sections with at least {minimum} observed trips")
    ax2.legend()
    totals = [int(edges[s].sum()) for s in ("hit", "missed", "extra")]
    ax3.bar(["hit", "missed", "extra"], totals, color=["tab:green", "tab:red", "tab:orange"])
    ax3.set(ylabel="pairs of trip and section", title="Agreement of trip and section pairs")
    for i, value in enumerate(totals):
        ax3.text(i, value, f"{value:,}", ha="center", va="bottom")
    fig.tight_layout()
    return fig


def plot_largest_differences(
    name: str, comparison: PeriodComparison, network: gpd.GeoDataFrame, n: int = 12
) -> Any:
    """The sections where the assignment has most trips too many and too few."""
    plt = _pyplot()
    edges = comparison.edges.join(network[["name", "arc_id"]])
    edges["label"] = edges["name"].fillna("?") + " (" + edges["arc_id"] + ")"
    chosen = pd.concat([edges.nlargest(n, "diff"), edges.nsmallest(n, "diff")])
    chosen = chosen[~chosen.index.duplicated()].sort_values("diff")
    fig, ax = plt.subplots(figsize=(11, 0.32 * len(chosen) + 1.5))
    colours = np.where(chosen["diff"] > 0, "tab:red", "tab:blue")
    ax.barh(chosen["label"], chosen["diff"], color=colours)
    ax.axvline(0, color="k", lw=1)
    ax.set(
        xlabel="assigned - observed trips", title=f"{name}: sections with the largest differences"
    )
    fig.tight_layout()
    return fig


def plot_intensity_maps(name: str, comparison: PeriodComparison, network: gpd.GeoDataFrame) -> Any:
    """Three maps: observed trips, assigned trips and their difference, per counted section."""
    plt = _pyplot()
    from matplotlib import colormaps
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize, TwoSlopeNorm

    background = network.to_crs(3857)
    edges = gpd.GeoDataFrame(
        comparison.edges.join(network[["geometry"]]), geometry="geometry", crs=network.crs
    ).to_crs(3857)
    vmax = max(edges["observed"].max(), edges["assigned"].max(), 1)
    dmax = max(edges["diff"].abs().quantile(0.95), 1)
    panels = [
        ("observed", "Observed trips", colormaps["viridis"], Normalize(0, vmax), vmax),
        ("assigned", "Assigned trips", colormaps["viridis"], Normalize(0, vmax), vmax),
        ("diff", "Assigned - observed", colormaps["RdBu_r"], TwoSlopeNorm(0, -dmax, dmax), dmax),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(24, 9))
    bounds = edges.total_bounds
    for ax, (column, title, cmap, norm, scale) in zip(axes, panels, strict=True):
        background.plot(ax=ax, color="lightgrey", lw=0.4)
        order = edges.assign(_abs=edges[column].abs()).sort_values("_abs")
        widths = 1.5 + 3.5 * np.minimum(order["_abs"] / scale, 1)
        order.plot(ax=ax, color=cmap(norm(order[column])), linewidth=widths)
        fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), ax=ax, shrink=0.5, label="trips")
        ax.set_title(f"{name}: {title}")
        ax.set_axis_off()
        ax.set_xlim(bounds[0] - 20e3, bounds[2] + 20e3)
        ax.set_ylim(bounds[1] - 20e3, bounds[3] + 20e3)
        add_basemap(ax)
    fig.tight_layout()
    return fig


def plot_score_distributions(comparisons: dict[str, PeriodComparison]) -> Any:
    """Cumulative distribution of trip recall, precision and F1, one line per comparison."""
    plt = _pyplot()
    fig, axes = plt.subplots(1, 3, figsize=(20, 4.5))
    for ax, metric in zip(axes, ["recall", "precision", "f1"], strict=True):
        for name, comparison in comparisons.items():
            values = np.sort(comparison.trips[metric].dropna().to_numpy())
            share = np.arange(1, len(values) + 1) / max(len(values), 1)
            ax.plot(values, share, label=f"{name} (mean {values.mean():.3f})")
        ax.set(xlabel=metric, ylabel="cumulative share of trips")
        ax.set_title(f"Trip {metric}, cumulative distribution")
        ax.grid(alpha=0.3)
        ax.legend(loc="upper left")
    fig.tight_layout()
    return fig


def plot_trip(
    trip: str,
    route: list[int],
    waypoints: pd.DataFrame,
    network: gpd.GeoDataFrame,
    title: str,
    planned: list[int] | None = None,
    locks: pd.DataFrame | None = None,
) -> Any:
    """One trip: its assigned route, its waypoints on and off the route, and, when given,
    the parts of the planned route that were not sailed and the locks it passed.

    ``locks`` has the columns ``edge_index`` and ``wait_min``, one row per lock passage. Each
    is drawn in the middle of its section with the waiting time in minutes.
    """
    plt = _pyplot()
    from matplotlib.lines import Line2D

    background = network.to_crs(3857)
    seen = waypoints[waypoints["trip"] == trip].sort_values("time")
    on_route = set(route)
    status = np.where(
        seen["edge_index"].isna(),
        "outside",
        np.where(seen["edge_index"].isin(on_route), "hit", "missed"),
    )
    points = gpd.GeoDataFrame(
        seen.assign(status=status),
        geometry=gpd.points_from_xy(seen["Longitude"], seen["Latitude"]),
        crs=4326,
    ).to_crs(3857)
    sailed = background.loc[route]
    fig, ax = plt.subplots(figsize=(11, 9))
    extent = [sailed.geometry, points.geometry]
    detour = [i for i in planned or [] if i not in on_route]
    if detour:
        background.loc[detour].plot(ax=ax, color="tab:purple", lw=3, linestyle="--", zorder=3)
        extent.append(background.loc[detour].geometry)
    sailed.plot(ax=ax, color="tab:blue", lw=2.5, zorder=4)
    passed = locks if locks is not None else pd.DataFrame(columns=["edge_index", "wait_min"])
    passed = passed[passed["edge_index"].isin(background.index)]
    if len(passed):
        middles = background.geometry.loc[passed["edge_index"]].interpolate(0.5, normalized=True)
        ax.scatter(
            middles.x, middles.y, color="gold", marker="D", s=70, edgecolor="black", zorder=6
        )
        for point, wait in zip(middles, passed["wait_min"], strict=True):
            ax.annotate(
                f"{wait:.0f} min",
                (point.x, point.y),
                xytext=(6, -10),
                textcoords="offset points",
                fontsize=7,
                fontweight="bold",
            )
    for name, colour in STATUS_COLOURS.items():
        part = points[points["status"] == name]
        if len(part):
            part.plot(ax=ax, color=colour, markersize=45, edgecolor="white", zorder=5)
    bounds = pd.concat(extent).total_bounds
    margin = max(bounds[2] - bounds[0], bounds[3] - bounds[1]) * 0.1 + 500
    ax.set_xlim(bounds[0] - margin, bounds[2] + margin)
    ax.set_ylim(bounds[1] - margin, bounds[3] + margin)
    add_basemap(ax)
    handles = [
        Line2D([], [], color="tab:blue", lw=2.5, label="assigned route"),
        Line2D([], [], color="tab:green", marker="o", lw=0, label="waypoint on the route"),
        Line2D([], [], color="tab:red", marker="o", lw=0, label="waypoint not on the route"),
        Line2D([], [], color="grey", marker="o", lw=0, label="waypoint outside the network"),
    ]
    if detour:
        handles.append(
            Line2D([], [], color="tab:purple", lw=3, ls="--", label="planned route, not sailed")
        )
    if len(passed):
        handles.append(
            Line2D(
                [],
                [],
                color="gold",
                marker="D",
                markeredgecolor="black",
                lw=0,
                label="lock passage, waiting time",
            )
        )
    ax.legend(handles=handles, loc="best", fontsize=8)
    ax.set_title(title)
    ax.set_axis_off()
    return fig


def plot_period_change(change: pd.DataFrame, first: str, second: str) -> Any:
    """Relative difference per section in two periods, from ``period_change``.

    A point on the diagonal deviates by the same relative amount in both periods.
    """
    plt = _pyplot()
    fig, ax = plt.subplots(figsize=(7, 6.5))
    ax.scatter(change["rel_diff_first"], change["rel_diff_second"], s=18, alpha=0.6)
    ax.plot([-1, 1.5], [-1, 1.5], "k--", lw=1)
    ax.axhline(0, color="grey", lw=0.5)
    ax.axvline(0, color="grey", lw=0.5)
    r = change["rel_diff_first"].corr(change["rel_diff_second"]) if len(change) > 1 else np.nan
    ax.set(
        xlim=(-1.05, 1.5),
        ylim=(-1.05, 1.5),
        xlabel=f"(assigned - observed) / observed, {first}",
        ylabel=f"(assigned - observed) / observed, {second}",
        title=f"Relative difference per section, both periods (n={len(change)}, r={r:.2f})",
    )
    return fig


def plot_reroute_effect(effects: pd.DataFrame) -> Any:
    """Rerouted trips per period: the share that got better, stayed or got worse against the
    observations, and the change in F1 of the trips that changed.

    ``effects`` is the result of ``reroute_effect`` per period, stacked with a ``period``
    index level.
    """
    plt = _pyplot()
    order = ["better", "no change", "worse"]
    counts: Any = effects.groupby(["period", "effect"]).size().unstack(fill_value=0)
    counts = counts.reindex(columns=order, fill_value=0)
    shares = counts.div(counts.sum(axis=1), axis=0)
    fig, axes = plt.subplots(1, 2, figsize=(15, 4.5))
    shares.plot.bar(ax=axes[0], color=["tab:green", "lightgrey", "tab:red"], rot=0)
    axes[0].set(xlabel="", ylabel="share of rerouted trips", title="Sailed against planned route")
    changed = effects[effects["effect"] != "no change"]
    for period, rows in changed.groupby("period"):
        axes[1].hist(rows["f1_change"], bins=np.linspace(-1, 1, 41), alpha=0.6, label=str(period))
    axes[1].axvline(0, color="k", lw=1)
    axes[1].set(
        xlabel="F1 sailed - F1 planned",
        ylabel="rerouted trips",
        title="Change in agreement with the observations, trips that changed",
    )
    axes[1].legend()
    fig.tight_layout()
    return fig


def plot_grouped_f1(
    trips: pd.DataFrame, column: str, title: str, minimum: int = 200, ax: Any = None
) -> Any:
    """Mean trip F1 per value of ``column``, one bar per period.

    ``trips`` has the columns ``period``, ``f1`` and ``column``. A value is shown when every
    period has at least ``minimum`` trips with it. The trip counts are printed under it.
    """
    plt = _pyplot()
    table: Any = (
        trips.groupby([column, "period"], observed=True)
        .agg(f1=("f1", "mean"), trips=("f1", "size"))
        .unstack("period")
    )
    table = table[(table["trips"].fillna(0) >= minimum).all(axis=1)]
    periods = list(table["f1"].columns)
    if ax is None:
        _, ax = plt.subplots(figsize=(12, 4.5))
    positions = np.arange(len(table))
    width = 0.8 / max(len(periods), 1)
    for k, period in enumerate(periods):
        offset = (k - (len(periods) - 1) / 2) * width
        ax.bar(positions + offset, table[("f1", period)], width=width, label=str(period))
    labels = [
        f"{value}\n" + "/\n".join(f"{int(table.loc[value, ('trips', p)]):,}" for p in periods)
        for value in table.index
    ]
    ax.set_xticks(positions, labels, fontsize=8)
    ax.set(ylabel="mean trip F1", title=title, ylim=(0, 1))
    ax.legend()
    return ax.figure
