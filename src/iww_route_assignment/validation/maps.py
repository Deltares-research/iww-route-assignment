# mypy: disable-error-code="arg-type,call-overload"
# Row values from pandas are typed too loosely to pass to int() and round().
"""Write a comparison of two trip counts per section as one interactive HTML map.

Same plain page as the assignment map: Leaflet in the browser, the data embedded as JSON.
Colour shows the difference between the two counts, width the larger of the two. Counting
points can be clicked. A click on a section lists the trips with penalty hours there. A few
example trips can be followed against their observed waypoints.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from .compare import FlowComparison
from .data import RunOutputs
from .scores import PeriodComparison

TEMPLATE_FILE = Path(__file__).with_name("comparison_map_template.html")
"""The page. ``__DATA__`` is replaced by the JSON and ``__TITLE__`` by the title."""

EXAMPLE_GROUPS = ("perfect match", "partial match", "poor match", "poor match with penalties")


def _coordinates(geometry: Any, tolerance_deg: float) -> list[list[float]]:
    line = geometry.simplify(tolerance_deg, preserve_topology=False) if tolerance_deg else geometry
    parts = getattr(line, "geoms", [line])
    return [[round(lat, 5), round(lon, 5)] for part in parts for lon, lat, *_ in part.coords]


def _number(value: Any, digits: int = 1) -> float | None:
    number = float(value)
    return round(number, digits) if np.isfinite(number) else None


def penalty_rows(
    run: RunOutputs, origin_destination: Mapping[str, str] | None = None, per_section: int = 25
) -> dict[int, dict[str, Any]]:
    """Per section, the trips of a run with penalty hours there, largest first.

    At most ``per_section`` trips are listed. ``n`` is the number of trips in all.
    """
    found = run.penalties
    if found.empty:
        return {}
    found = found[found["penalty_h"] > 0]
    route = origin_destination or {}
    voyages = run.voyages
    result: dict[int, dict[str, Any]] = {}
    for edge, rows in found.groupby("edge_index"):
        per_trip = rows.groupby("trip").agg(
            hours=("penalty_h", "sum"),
            kinds=("penalty_type", lambda s: ", ".join(dict.fromkeys(s))),
        )
        top = per_trip.sort_values("hours", ascending=False).head(per_section)
        listed = []
        for trip, row in top.iterrows():
            voyage = voyages.loc[trip]
            listed.append(
                {
                    "trip": str(trip)[-8:],
                    "cls": voyage["vessel_rws_class"],
                    "load": "loaded" if bool(voyage["is_loaded"]) else "empty",
                    "cargo_t": _number(voyage["cargo_t"], 0),
                    "od": route.get(str(trip), ""),
                    "kind": row["kinds"],
                    "h": _number(row["hours"], 0),
                }
            )
        result[int(edge)] = {"n": int(len(per_trip)), "rows": listed}
    return result


def example_trips(
    comparison: PeriodComparison,
    run: RunOutputs,
    waypoints: pd.DataFrame,
    *,
    per_group: int = 5,
    minimum_edges: int = 6,
    seed: int = 42,
    origin_destination: Mapping[str, str] | None = None,
    selected: Mapping[str, Sequence[str]] | None = None,
) -> list[dict[str, Any]]:
    """A few trips per group, each with its route and its observed waypoints.

    With ``selected``, a mapping of a label to trips, those trips are taken under those
    labels and nothing is drawn.

    Groups: all observed sections on the route and none extra, at least half on the route,
    less than half, and less than half for a trip with penalty hours. Trips need at least
    ``minimum_edges`` observed sections. The draw is fixed by ``seed``.
    """
    if selected is not None:
        scores = comparison.trips
        picked = [(group, str(t)) for group, trips in selected.items() for t in trips]
        picked = [(group, t) for group, t in picked if t in scores.index]
        return _trip_records(picked, scores, run, waypoints, origin_destination or {})
    scores = comparison.trips[comparison.trips["n_observed_edges"] >= minimum_edges]
    voyages = run.voyages.reindex(scores.index)
    penalised = voyages["penalty_total_h"].fillna(0) > 0
    masks = {
        "perfect match": (scores["recall"] == 1) & (scores["extra"] == 0),
        "partial match": scores["recall"].between(0.5, 1, inclusive="left"),
        "poor match": (scores["recall"] < 0.5) & ~penalised,
        "poor match with penalties": (scores["recall"] < 0.5) & penalised,
    }
    picked = []
    for group in EXAMPLE_GROUPS:
        pool = scores[masks[group]]
        chosen = pool.sample(min(per_group, len(pool)), random_state=seed).index
        picked += [(group, str(trip)) for trip in sorted(chosen)]
    return _trip_records(picked, scores, run, waypoints, origin_destination or {})


def _trip_records(
    picked: list[tuple[str, str]],
    scores: pd.DataFrame,
    run: RunOutputs,
    waypoints: pd.DataFrame,
    route: Mapping[str, str],
) -> list[dict[str, Any]]:
    wanted = [trip for _, trip in picked]
    routes = run.assigned[run.assigned["trip"].isin(wanted)].sort_values(["trip", "seq"])
    by_trip = {str(t): rows["edge_index"].tolist() for t, rows in routes.groupby("trip")}
    seen = waypoints[waypoints["trip"].isin(wanted)]
    points_by_trip = {str(t): rows for t, rows in seen.groupby("trip")}
    records = []
    for group, trip in picked:
        voyage, score = run.voyages.loc[trip], scores.loc[trip]
        on_route = set(by_trip.get(trip, []))
        points = []
        row: Any
        for row in points_by_trip.get(trip, pd.DataFrame()).itertuples():
            if not (np.isfinite(row.Latitude) and np.isfinite(row.Longitude)):
                continue
            status = (
                "outside"
                if pd.isna(row.edge_index)
                else "hit"
                if row.edge_index in on_route
                else "missed"
            )
            points.append(
                [
                    round(row.Latitude, 5),
                    round(row.Longitude, 5),
                    status,
                    str(row.name),
                    f"{row.time:%d-%m %H:%M}",
                ]
            )
        records.append(
            {
                "id": trip[-8:],
                "group": group,
                "cls": voyage["vessel_rws_class"],
                "load": "loaded" if bool(voyage["is_loaded"]) else "empty",
                "cargo_t": _number(voyage["cargo_t"], 0),
                "od": route.get(trip, ""),
                "km": _number(voyage["distance_km"]),
                "penalty_h": _number(voyage["penalty_total_h"], 0),
                "hit": int(score["hit"]),
                "missed": int(score["missed"]),
                "extra": int(score["extra"]),
                "e": [int(i) for i in by_trip.get(trip, [])],
                "w": points,
            }
        )
    return records


def comparison_map_data(
    comparison: FlowComparison,
    network: gpd.GeoDataFrame,
    *,
    title: str,
    points: pd.DataFrame | None = None,
    penalties: Mapping[int, Mapping[str, Any]] | None = None,
    trips: list[dict[str, Any]] | None = None,
    note: str = "",
    simplify_tolerance_deg: float = 0.0003,
) -> dict[str, Any]:
    """The JSON-ready data behind the map. Useful for tests and other viewers."""
    compared = comparison.edges
    penalty = penalties or {}
    route_edges = {i for trip in trips or [] for i in trip["e"]}
    edges = []
    for index, row in zip(compared.index, compared.itertuples(index=False), strict=True):
        record: dict[str, Any] = {
            "i": int(index),
            "g": _coordinates(row.geometry, simplify_tolerance_deg),
            "name": row.name or row.section_code or row.arc_id,
            "a": int(row.a),
            "b": int(row.b),
            "d": int(row.diff),
            "p": _number(row.diff_pct),
        }
        if int(index) in penalty:
            record["pen"] = penalty[int(index)]
        edges.append(record)
    known = set(compared.index)
    background = [
        {"i": int(i), "g": _coordinates(g, simplify_tolerance_deg)}
        for i, g in zip(network.index, network.geometry, strict=True)
        if i not in known
    ]
    # Sections outside the comparison are only drawn in grey. Those on an example route keep
    # their index so the route can be drawn over them.
    for record in background:
        if record["i"] not in route_edges:
            del record["i"]
    listed = []
    if points is not None:
        point: Any
        for point in points.itertuples(index=False):
            listed.append(
                {
                    "name": str(point.name),
                    "type": str(point.type),
                    "ll": [round(point.latitude, 5), round(point.longitude, 5)],
                    "trips": int(point.trips),
                    "in": bool(pd.notna(point.edge_index)),
                }
            )
    return {
        "title": title,
        "a": comparison.label_a,
        "b": comparison.label_b,
        "note": note,
        "metrics": {key: _number(value, 3) for key, value in comparison.metrics.items()},
        "edges": edges,
        "background": background,
        "points": listed,
        "trips": trips or [],
    }


def write_comparison_map(
    comparison: FlowComparison,
    network: gpd.GeoDataFrame,
    path: str | Path,
    *,
    title: str,
    points: pd.DataFrame | None = None,
    penalties: Mapping[int, Mapping[str, Any]] | None = None,
    trips: list[dict[str, Any]] | None = None,
    note: str = "",
    simplify_tolerance_deg: float = 0.0003,
) -> Path:
    """Write the comparison map to ``path`` and return it.

    ``network`` is the full edge table, for the grey background. ``points`` are counting
    points from :func:`~.data.counting_points`. ``penalties`` comes from
    :func:`penalty_rows` and ``trips`` from :func:`example_trips`. ``note`` is one line
    under the title, for example the period.
    """
    data = comparison_map_data(
        comparison,
        network,
        title=title,
        points=points,
        penalties=penalties,
        trips=trips,
        note=note,
        simplify_tolerance_deg=simplify_tolerance_deg,
    )
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    template = TEMPLATE_FILE.read_text(encoding="utf-8")
    html = template.replace("__TITLE__", title.replace("<", "&lt;")).replace("__DATA__", payload)
    target.write_text(html, encoding="utf-8")
    return target
