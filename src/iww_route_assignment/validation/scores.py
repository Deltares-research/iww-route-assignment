"""Scores of an assignment against observed waypoints, per trip and per section.

Observations only exist at counting points. A trip is therefore known on some of its
sections, the counted sections, and the comparison is limited to those. For each pair of
trip and counted section:

- hit: observed and on the assigned route,
- missed: observed and not on the assigned route,
- extra: on the assigned route and not observed.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

STATUSES = ("hit", "missed", "extra")


def edge_metrics(observed: Any, modelled: Any, minimum: float = 20.0) -> dict[str, float]:
    """Agreement of two counts per section.

    - ``mae``: mean absolute difference, in trips per section.
    - ``wmae``: the same, each section weighted by its observed count, so busy sections
      count more.
    - ``wape``: sum of absolute differences divided by the sum of observed counts.
    - ``pearson_r`` and ``r2``: correlation of the two counts, and its square.
    - ``within_10`` and ``within_25``: share of sections with at least ``minimum`` observed
      trips whose modelled count is within 10 % and 25 %.
    """
    a = np.asarray(observed, dtype=float)
    b = np.asarray(modelled, dtype=float)
    difference = np.abs(b - a)
    total = a.sum()
    both_vary = len(a) > 1 and a.std() > 0 and b.std() > 0
    r = float(np.corrcoef(a, b)[0, 1]) if both_vary else float("nan")
    busy = a >= minimum
    relative = np.abs(b[busy] - a[busy]) / a[busy]
    return {
        "sections": float(len(a)),
        "observed": float(total),
        "modelled": float(b.sum()),
        "ratio": float(b.sum() / total) if total else float("nan"),
        "mae": float(difference.mean()) if len(a) else float("nan"),
        "wmae": float((difference * a).sum() / total) if total else float("nan"),
        "wape": float(difference.sum() / total) if total else float("nan"),
        "pearson_r": r,
        "r2": r * r,
        "within_10": float((relative <= 0.10).mean()) if busy.any() else float("nan"),
        "within_25": float((relative <= 0.25).mean()) if busy.any() else float("nan"),
    }


def trip_scores(pairs: pd.DataFrame) -> pd.DataFrame:
    """Hit, missed and extra counts with recall, precision and F1 per trip."""
    trips = (
        pairs.groupby(["trip", "status"], observed=True)
        .size()
        .unstack(fill_value=0)
        .reindex(columns=list(STATUSES), fill_value=0)
    )
    observed = trips["hit"] + trips["missed"]
    assigned = trips["hit"] + trips["extra"]
    trips["n_observed_edges"] = observed
    trips["recall"] = (trips["hit"] / observed).where(observed > 0)
    trips["precision"] = (trips["hit"] / assigned).where(assigned > 0)
    trips["f1"] = (2 * trips["hit"] / (2 * trips["hit"] + trips["missed"] + trips["extra"])).where(
        observed > 0
    )
    return trips


def pair_status(observed: pd.DataFrame, assigned: pd.DataFrame) -> pd.DataFrame:
    """Join observed and assigned (trip, section) pairs and give each its status."""
    pairs = observed.merge(assigned, on=["trip", "edge_index"], how="outer", indicator=True)
    pairs["status"] = (
        pairs.pop("_merge")
        .map({"both": "hit", "left_only": "missed", "right_only": "extra"})
        .astype(str)
    )
    return pairs


@dataclass(frozen=True, slots=True, eq=False)
class PeriodComparison:
    """Observed against assigned for the trips that start in one period."""

    start: pd.Timestamp | None
    end: pd.Timestamp | None
    observed_trips: pd.Index
    matched: pd.Index
    pairs: pd.DataFrame
    edges: pd.DataFrame
    trips: pd.DataFrame


def compare_period(
    waypoints: pd.DataFrame,
    assigned: pd.DataFrame,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> PeriodComparison:
    """Compare the trips whose first waypoint lies in ``[start, end)``.

    ``assigned`` has the columns ``trip`` and ``edge_index``. Only trips in both sources are
    compared, and only on counted sections: those with at least one waypoint in the network.
    ``edges`` has one row per counted section with the observed and assigned trip counts.
    """
    first_seen = waypoints.groupby("trip")["time"].min()
    keep = pd.Series(True, index=first_seen.index)
    if start is not None:
        keep &= first_seen >= start
    if end is not None:
        keep &= first_seen < end
    observed_trips = first_seen.index[keep]
    with_route = pd.Index(assigned["trip"].unique())
    matched = observed_trips[observed_trips.isin(with_route)]
    counted = waypoints["edge_index"].dropna().astype(int).unique()

    seen = waypoints.loc[
        waypoints["trip"].isin(matched) & waypoints["edge_index"].notna(), ["trip", "edge_index"]
    ]
    observed_pairs = seen.astype({"edge_index": int}).drop_duplicates()
    assigned_pairs = assigned.loc[
        assigned["trip"].isin(matched) & assigned["edge_index"].isin(counted),
        ["trip", "edge_index"],
    ].drop_duplicates()
    pairs = pair_status(observed_pairs, assigned_pairs)
    edges = (
        pairs.groupby(["edge_index", "status"])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=list(STATUSES), fill_value=0)
        .reindex(sorted(counted), fill_value=0)
    )
    edges["observed"] = edges["hit"] + edges["missed"]
    edges["assigned"] = edges["hit"] + edges["extra"]
    edges["diff"] = edges["assigned"] - edges["observed"]
    edges["rel_diff"] = (edges["diff"] / edges["observed"]).where(edges["observed"] > 0)
    return PeriodComparison(start, end, observed_trips, matched, pairs, edges, trip_scores(pairs))


def summarise(comparison: PeriodComparison, minimum: float = 20.0) -> pd.Series:
    """The figures of one period in one column: counts, section metrics and trip scores."""
    edges, trips = comparison.edges, comparison.trips
    metrics = edge_metrics(edges["observed"], edges["assigned"], minimum)
    hit = float(edges["hit"].sum())
    return pd.Series(
        {
            "observed trips in period": len(comparison.observed_trips),
            "... with an assigned route": len(comparison.matched),
            "counted sections with observed trips": int((edges["observed"] > 0).sum()),
            "observed passages (trip x section)": metrics["observed"],
            "assigned passages on counted sections": metrics["modelled"],
            "assigned / observed": metrics["ratio"],
            "MAE per section (trips)": metrics["mae"],
            "WMAE per section (trips)": metrics["wmae"],
            "WAPE per section": metrics["wape"],
            "Pearson r per section": metrics["pearson_r"],
            "R2 per section": metrics["r2"],
            "sections within 10 %": metrics["within_10"],
            "sections within 25 %": metrics["within_25"],
            "pooled recall (hit / observed passages)": hit / metrics["observed"],
            "pooled precision (hit / assigned passages)": hit / metrics["modelled"],
            "mean trip recall": trips["recall"].mean(),
            "mean trip precision": trips["precision"].mean(),
            "mean trip F1": trips["f1"].mean(),
            "trips with recall = 1": (trips["recall"] == 1).mean(),
            "trips with recall >= 0.8": (trips["recall"] >= 0.8).mean(),
        }
    )


def bootstrap_difference(
    first: Any, second: Any, rng: np.random.Generator, resamples: int = 1000
) -> tuple[float, float, float]:
    """Difference of two means, second minus first, with a 95 % bootstrap interval."""
    a = np.asarray(first, dtype=float)
    b = np.asarray(second, dtype=float)
    a, b = a[~np.isnan(a)], b[~np.isnan(b)]
    draws = [rng.choice(b, len(b)).mean() - rng.choice(a, len(a)).mean() for _ in range(resamples)]
    low, high = np.percentile(draws, [2.5, 97.5])
    return float(b.mean() - a.mean()), float(low), float(high)


def reroute_effect(
    comparison: PeriodComparison,
    planned: pd.DataFrame,
    rerouted_trips: pd.Index,
) -> pd.DataFrame:
    """Did rerouting bring a trip closer to the observations?

    For every rerouted trip, the planned free-flow route and the sailed route are both scored
    against the observed sections. ``effect`` is better, worse or no change in F1. No change
    means the routes differ outside the counted sections only.
    """
    rerouted = rerouted_trips.intersection(comparison.trips.index)
    counted = comparison.edges.index
    observed = comparison.pairs.loc[comparison.pairs["status"] != "extra", ["trip", "edge_index"]]
    observed = observed[observed["trip"].isin(rerouted)]
    planned_pairs = planned.loc[
        planned["trip"].isin(rerouted) & planned["edge_index"].isin(counted),
        ["trip", "edge_index"],
    ].drop_duplicates()
    planned_scores = trip_scores(pair_status(observed, planned_pairs)).add_suffix("_planned")
    sailed_scores = comparison.trips.loc[rerouted].add_suffix("_sailed")
    effect = sailed_scores.join(planned_scores, how="inner")
    effect["f1_change"] = effect["f1_sailed"] - effect["f1_planned"]
    effect["effect"] = np.select(
        [effect["f1_change"] > 1e-9, effect["f1_change"] < -1e-9], ["better", "worse"], "no change"
    )
    return effect


def metrics_table(columns: Mapping[str, Mapping[str, float]]) -> pd.DataFrame:
    """Section metrics of several comparisons side by side, one column each."""
    return pd.DataFrame(columns)


def period_change(
    first: PeriodComparison, second: PeriodComparison, minimum: float = 20.0
) -> pd.DataFrame:
    """Does a section deviate by the same relative amount in two periods?

    One row per counted section with at least ``minimum`` observed trips in both periods:
    the observed and assigned trips and the relative difference of each period, and
    ``rel_diff_change``, the second relative difference minus the first.
    """
    columns = ["observed", "assigned", "rel_diff"]
    table = (
        first.edges[columns].add_suffix("_first").join(second.edges[columns].add_suffix("_second"))
    )
    enough = (table["observed_first"] >= minimum) & (table["observed_second"] >= minimum)
    table = table[enough].copy()
    table["rel_diff_change"] = table["rel_diff_second"] - table["rel_diff_first"]
    return table


def trip_summary(
    trip: str, route: Sequence[int], waypoints: pd.DataFrame, voyage: Mapping[str, Any]
) -> pd.Series:
    """One trip in figures: the assigned route beside what was observed.

    ``route`` is the assigned sections in order, ``voyage`` the trip's row of the run.
    """
    seen = waypoints[waypoints["trip"] == trip]
    located = seen.dropna(subset=["edge_index"])
    observed = set(located["edge_index"].astype(int))
    on_route = set(route)
    hours = (seen["time"].max() - seen["time"].min()).total_seconds() / 3600 if len(seen) else 0.0
    figures = {
        "vessel class": voyage.get("vessel_rws_class"),
        "appearance": voyage.get("appearance"),
        "cargo (t)": voyage.get("cargo_t"),
        "departure": voyage.get("departure_time"),
        "assigned distance (km)": voyage.get("distance_km"),
        "assigned time (h)": voyage.get("reported_time_h"),
        "penalty (h)": voyage.get("penalty_total_h"),
        "lock reroutes": voyage.get("n_reroutes"),
        "assigned sections": len(on_route),
        "waypoints": len(seen),
        "first to last waypoint (h)": hours,
        "observed sections hit": len(observed & on_route),
        "observed sections missed": len(observed - on_route),
        "waypoints outside the network": int(seen["edge_index"].isna().sum()),
    }
    return pd.Series(figures, name=trip)
