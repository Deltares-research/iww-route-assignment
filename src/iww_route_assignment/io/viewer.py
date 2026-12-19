"""Write an assignment result as one interactive HTML map.

The file holds the data as JSON and draws it with Leaflet in the browser. No Python map
library is needed. Viewing needs an internet connection for Leaflet and the background tiles.

One measure at a time, chosen from a list: trips, cargo, cost without penalties, and, when the
run has penalties, cost with penalties and the penalty hours of each limit type that has any.
Colour and width of a section follow that measure in five classes. Sections without a value
and the unused network are drawn as thin grey lines.
Clicking a section shows its figures and every unmet limit. For a small run a trip can be
picked to see its route, beside the route of a second result when one is given.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import numpy as np
import pandas as pd
from shapely import LineString

from ..assignment import AssignmentNetwork, AssignmentResult
from ..domain.enums import TripStatus

MEASURES = (
    ("trips", "Trips", "trips", "trip_count", 0),
    ("cargo_t", "Cargo", "t", "cargo_t", 0),
    ("cost_eur", "Cost without penalties", "EUR", "reported_cost_eur", 0),
)
"""Key, label, unit, intensity column and rounding of the measures every map offers."""

TEMPLATE_FILE = Path(__file__).with_name("assignment_map_template.html")
"""The page: layout, styles and the Leaflet script. ``__DATA__`` is replaced by the JSON."""

PENALTY_KEYS = ("beam", "length", "draught", "air_draught", "undetermined", "cemt", "sea", "weir")
PENALTY_LABELS = {
    "beam": "Beam penalty",
    "length": "Length penalty",
    "draught": "Draught penalty",
    "air_draught": "Air draught penalty",
    "undetermined": "Undetermined limit penalty",
    "cemt": "CEMT class penalty",
    "sea": "Sea penalty",
    "weir": "Weir canal penalty",
}
"""Map label per penalty type. A type is offered only when the run has penalty hours of it."""


def map_measures(result: AssignmentResult) -> list[tuple[str, str, str, str, int]]:
    """The measures of one map: the three of ``MEASURES``, then, when the run has penalties,
    the cost with penalties, each penalty type with hours and all penalties together.

    The cost with penalties prices the penalty hours at the vessel's hourly rate. A penalty is
    summed over the trips on a section, in hours.
    """
    intensity = result.intensity
    penalties = [
        (f"penalty_{kind}_h", PENALTY_LABELS[kind], "h", f"penalty_{kind}_h", 1)
        for kind in PENALTY_KEYS
        if f"penalty_{kind}_h" in intensity and float(intensity[f"penalty_{kind}_h"].sum()) > 0
    ]
    if not penalties:
        return list(MEASURES)
    return [
        *MEASURES,
        ("choice_cost_eur", "Cost with penalties", "EUR", "choice_cost_eur", 0),
        *penalties,
        ("penalty_total_h", "All penalties", "h", "penalty_total_h", 1),
    ]


def _line_coordinates(
    network: AssignmentNetwork, index: int, tolerance_deg: float
) -> list[list[float]]:
    line = network.edge_lines[index]
    if line is None or line.is_empty:
        line = LineString(
            [
                network.node_lon_lat[network.edge_from[index]],
                network.node_lon_lat[network.edge_to[index]],
            ]
        )
    if tolerance_deg > 0:
        line = line.simplify(tolerance_deg, preserve_topology=False)
    return [[round(lat, 5), round(lon, 5)] for lon, lat, *_ in line.coords]


def _number(value: Any, digits: int = 2) -> float:
    number = float(value)
    return round(number, digits) if np.isfinite(number) else 0.0


def _penalty_trips(
    result: AssignmentResult, origin_destination: Mapping[str, str] | None, per_section: int
) -> dict[int, dict[str, Any]]:
    """Per section, the trips with penalty hours there: the ``per_section`` largest and the
    number in all. Each with its vessel class, load, cargo, origin and destination."""
    found = result.trip_penalties
    found = found[found["penalty_h"] > 0]
    if found.empty or per_section < 1:
        return {}
    trips = result.trips.set_index("trip_id")
    route = origin_destination or {}
    listed: dict[int, dict[str, Any]] = {}
    for edge, rows in found.groupby("edge_index"):
        per_trip = rows.groupby("trip_id").agg(
            hours=("penalty_h", "sum"),
            kinds=("penalty_type", lambda s: ", ".join(dict.fromkeys(s))),
        )
        top = per_trip.sort_values("hours", ascending=False, kind="stable").head(per_section)
        records = []
        for trip_id, row in top.iterrows():
            trip = trips.loc[str(trip_id)]
            records.append(
                {
                    "trip": str(trip_id).rsplit(":", 1)[-1][-8:],
                    "cls": trip["vessel_rws_class"],
                    "load": "loaded" if bool(trip["is_loaded"]) else "empty",
                    "cargo_t": _number(trip["cargo_t"], 0),
                    "od": route.get(str(trip_id), ""),
                    "kind": row["kinds"],
                    "h": _number(row["hours"], 0),
                }
            )
        listed[int(cast(Any, edge))] = {"n": int(len(per_trip)), "rows": records}
    return listed


def _edge_records(
    result: AssignmentResult,
    network: AssignmentNetwork,
    tolerance_deg: float,
    include_unused: bool,
    measures: list[tuple[str, str, str, str, int]],
    penalty_trips: Mapping[int, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    used = result.intensity.set_index("edge_index")
    penalised: dict[int, list[dict[str, Any]]] = {}
    for row in result.penalised.itertuples(index=False):
        penalised.setdefault(int(row.edge_index), []).append(
            {
                "type": row.penalty_type,
                "structure": row.structure_id,
                "structure_type": row.structure_type,
                "limit_m": None if pd.isna(row.limit_m) else _number(row.limit_m),
                "penalty_h": _number(row.penalty_h),
                "trips": int(row.trips),
                "classes": row.vessel_classes,
            }
        )
    records = []
    for index, edge in enumerate(network.edges):
        is_used = index in used.index
        if not is_used and not include_unused:
            continue
        record: dict[str, Any] = {
            "i": index,
            "g": _line_coordinates(network, index, tolerance_deg),
            "u": int(is_used),
        }
        if is_used:
            row = used.loc[index]
            record |= {
                "name": edge.name or edge.section_code or edge.arc_id,
                "code": edge.section_code,
                "cemt": edge.waterway_cemt_class or "",
                "km": _number(edge.distance_km, 3),
                "locks": edge.lock_count,
                "v": {key: _number(row[column], digits) for key, _, _, column, digits in measures},
                "p": penalised.get(index, []),
            }
            if index in penalty_trips:
                record["t"] = penalty_trips[index]
        records.append(record)
    return records


def _trip_records(
    result: AssignmentResult,
    other: AssignmentResult | None,
    max_trips: int,
    trip_labels: Mapping[str, str] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    if len(result.trips) > max_trips:
        return [], ""
    routes = result.trip_edges.sort_values(["trip_id", "seq"]).groupby("trip_id")["edge_index"]
    route = {str(trip): [int(i) for i in indices] for trip, indices in routes}
    other_route: dict[str, list[int]] = {}
    other_label = ""
    other_rows: dict[str, Mapping[Any, Any]] = {}
    if other is not None:
        grouped = other.trip_edges.sort_values(["trip_id", "seq"]).groupby("trip_id")["edge_index"]
        other_route = {str(trip): [int(i) for i in indices] for trip, indices in grouped}
        other_rows = {
            str(trip_id): row
            for trip_id, row in other.trips.set_index("trip_id").to_dict("index").items()
        }
        other_label = str(other.trips["route_metric"].iloc[0])
    labels = dict(trip_labels or {})
    records = []
    for trip in result.trips.itertuples(index=False):
        routed = trip.status == TripStatus.SUCCESS.value
        short_id = str(trip.trip_id).rsplit(":", 1)[-1]
        record: dict[str, Any] = {
            "id": short_id,
            "label": labels.get(str(trip.trip_id), labels.get(short_id, "")),
            "status": trip.status,
            "detail": trip.detail,
            "cls": trip.vessel_rws_class if isinstance(trip.vessel_rws_class, str) else "",
            "app": trip.appearance,
            "cargo_t": _number(trip.cargo_t, 0),
            "e": route.get(str(trip.trip_id), []),
        }
        if routed:
            record |= {
                "km": _number(trip.distance_km, 1),
                "h": _number(trip.reported_time_h, 2),
                "fuel_l": _number(trip.fuel_l, 0),
                "distance_cost": _number(trip.distance_cost_eur, 0),
                "time_cost": _number(trip.time_cost_eur, 0),
                "fuel_cost": _number(trip.fuel_cost_eur, 0),
                "fixed_cost": _number(trip.fixed_cost_eur, 0),
                "cost": _number(trip.reported_total_cost_eur, 0),
                "choice_cost": _number(trip.choice_total_cost_eur, 0),
                "penalty_h": _number(trip.penalty_total_h, 0),
                "confidence": trip.fuel_lowest_confidence,
            }
        if str(trip.trip_id) in other_route:
            alt = other_rows[str(trip.trip_id)]
            record["alt"] = {
                "e": other_route[str(trip.trip_id)],
                "km": _number(alt["distance_km"], 1),
                "h": _number(alt["reported_time_h"], 2),
                "cost": _number(alt["reported_total_cost_eur"], 0),
            }
        records.append(record)
    if labels:
        records.sort(key=lambda record: (record["label"] == "", record["label"], record["id"]))
    return records, other_label


def _summary(result: AssignmentResult) -> dict[str, Any]:
    trips = result.trips
    routed = trips[trips["status"] == TripStatus.SUCCESS.value]
    return {
        "trips": int(len(trips)),
        "routed": int(len(routed)),
        "rejected": int(len(result.rejections)),
        "cost_eur": _number(routed["reported_total_cost_eur"].sum(), 0),
        "metric": str(result.summary["route_metric"]),
    }


def assignment_map_data(
    result: AssignmentResult,
    network: AssignmentNetwork,
    *,
    title: str = "Traffic assignment",
    other: AssignmentResult | None = None,
    max_trips: int = 300,
    simplify_tolerance_deg: float = 0.0003,
    include_unused: bool = True,
    trip_labels: Mapping[str, str] | None = None,
    origin_destination: Mapping[str, str] | None = None,
    penalty_trips_per_section: int = 25,
) -> dict[str, Any]:
    """Return the JSON-ready data behind the map. Useful for tests and other viewers."""
    trips, other_label = _trip_records(result, other, max_trips, trip_labels)
    measures = map_measures(result)
    penalty_trips = _penalty_trips(result, origin_destination, penalty_trips_per_section)
    return {
        "title": title,
        "summary": _summary(result),
        "measures": [{"key": k, "label": label, "unit": unit} for k, label, unit, _, _ in measures],
        "edges": _edge_records(
            result, network, simplify_tolerance_deg, include_unused, measures, penalty_trips
        ),
        "trips": trips,
        "other_label": other_label,
    }


def write_assignment_map(
    result: AssignmentResult,
    network: AssignmentNetwork,
    path: str | Path,
    *,
    title: str = "Traffic assignment",
    other: AssignmentResult | None = None,
    max_trips: int = 300,
    simplify_tolerance_deg: float = 0.0003,
    include_unused: bool = True,
    trip_labels: Mapping[str, str] | None = None,
    origin_destination: Mapping[str, str] | None = None,
    penalty_trips_per_section: int = 25,
) -> Path:
    """Write the interactive map to ``path`` and return it.

    ``other`` is a second result for the same trips, such as the time-based routes beside the
    cost-based ones. Trips can be picked one by one when the run has at most ``max_trips``.
    ``simplify_tolerance_deg`` thins the lines to keep the file small. 0 keeps every vertex.
    ``trip_labels`` maps a trip id, full or without its dataset prefix, to a short name shown
    in the trip picker. Labelled trips are listed first, in label order.
    A click on a section lists the trips with penalty hours there, at most
    ``penalty_trips_per_section`` of them. ``origin_destination`` maps a trip id to a text
    such as ``NLRTM to BEANR`` for that table.
    """
    data = assignment_map_data(
        result,
        network,
        title=title,
        other=other,
        max_trips=max_trips,
        simplify_tolerance_deg=simplify_tolerance_deg,
        include_unused=include_unused,
        trip_labels=trip_labels,
        origin_destination=origin_destination,
        penalty_trips_per_section=penalty_trips_per_section,
    )
    payload = json.dumps(data, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    template = TEMPLATE_FILE.read_text(encoding="utf-8")
    html = template.replace("__TITLE__", title.replace("<", "&lt;")).replace("__DATA__", payload)
    target.write_text(html, encoding="utf-8")
    return target
