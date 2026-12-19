"""Assign trips to the network and price every route with the cost function.

:func:`assign_traffic` works on objects in memory and reads no files. Use
:mod:`iww_route_assignment.io.euris` and :mod:`iww_route_assignment.io.assignment` to load
inputs and write outputs.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, cast

import geopandas as gpd
import numpy as np
import numpy.typing as npt
import pandas as pd
from shapely import LineString

from ..domain.models import TripRejection
from ..domain.navigability import ArcRestriction
from ..navigability import RestrictionIndex, build_restriction_index
from .network import AssignmentNetwork
from .pricing import CostCoverageReport, CostInputs, EdgeTravel
from .router import (
    EDGE_COLUMNS,
    PENALTY_COLUMNS,
    TRIP_PENALTY_FIELDS,
    TRIP_RESULT_COLUMNS,
    RoutingContext,
    RoutingOutput,
    route_trips,
)
from .settings import AssignmentSettings, NavigabilityPenalties, RoutePreferences
from .simulation_port import RouteSimulator
from .snapping import NETWORK_CRS, build_snap_index
from .trips import TRIP_PENDING, AssignmentTrips, VesselCatalogue, prepare_trips

logger = logging.getLogger(__name__)

TRIP_PENALTY_COLUMNS = (
    "voyage_index",
    "trip_id",
    "seq",
    "edge_index",
    "arc_id",
    "section_code",
    "name",
    "penalty_type",
    "structure_id",
    "structure_type",
    "required_m",
    "limit_m",
    "penalty_h",
    "source",
    "vessel_rws_class",
    "is_loaded",
)
"""Columns of ``AssignmentResult.trip_penalties``: one row per trip, sailed section and unmet
limit or preference, also when its penalty is 0 hours."""

PENALISED_TRIP_COLUMNS = (
    "voyage_index",
    "trip_id",
    "departure_time",
    "vessel_rws_class",
    "appearance",
    "is_loaded",
    "cargo_t",
    "n_edges",
    "distance_km",
    "reported_time_h",
    "choice_time_h",
    *PENALTY_COLUMNS,
    "penalty_total_h",
    "sections_with_penalty_hours",
    "reported_total_cost_eur",
    "penalty_cost_eur",
    "choice_total_cost_eur",
    "limits_with_penalty",
)
"""Columns of :func:`penalised_trip_table`: one row per routed trip with penalty hours."""

PENALISED_KEY_COLUMNS = (
    "edge_index",
    "penalty_type",
    "structure_id",
    "structure_type",
    "limit_m",
    "penalty_h",
    "source",
)


@dataclass(frozen=True, slots=True, eq=False)
class AssignmentResult:
    """Tables produced by :func:`assign_traffic`.

    ``trips`` has one row per valid trip. ``rejections`` lists source rows that were not
    valid trips, with a reason. ``trip_edges`` has one row per traversed edge of a
    successful trip. ``intensity`` sums traffic per used edge. ``penalised`` lists every
    edge and limit that added a penalty, with the trips that met it. ``trip_penalties`` has
    one row per trip, sailed section and unmet limit or preference, with the structure and its
    limit. ``tables`` holds extra tables from a simulator, such as the lock passages.
    """

    trips: pd.DataFrame
    trip_edges: pd.DataFrame
    intensity: gpd.GeoDataFrame
    penalised: gpd.GeoDataFrame
    coverage: CostCoverageReport
    summary: Mapping[str, Any]
    rejections: tuple[TripRejection, ...] = ()
    trip_penalties: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame(columns=list(TRIP_PENALTY_COLUMNS))
    )
    tables: Mapping[str, pd.DataFrame] = field(default_factory=dict)


def edge_travel(network: AssignmentNetwork) -> EdgeTravel:
    """Travel inputs per edge. Lock passage time is reported time, not a penalty."""
    return EdgeTravel(
        network.array("distance_km"),
        network.array("speed_km_per_h"),
        network.array("lock_service_time_h"),
    )


def edge_table(network: AssignmentNetwork) -> gpd.GeoDataFrame:
    """One row per network edge, in edge order."""
    lines = [
        line
        if line is not None and not line.is_empty
        else LineString(
            [network.node_lon_lat[network.edge_from[i]], network.node_lon_lat[network.edge_to[i]]]
        )
        for i, line in enumerate(network.edge_lines)
    ]
    return gpd.GeoDataFrame(
        {
            "edge_index": np.arange(network.edge_count),
            "arc_id": [e.arc_id for e in network.edges],
            "section_code": [e.section_code for e in network.edges],
            "name": [e.name for e in network.edges],
            "cemt_class": [e.waterway_cemt_class or "" for e in network.edges],
            "length_km": network.array("distance_km"),
            "lock_count": [e.lock_count for e in network.edges],
        },
        geometry=lines,
        crs=NETWORK_CRS,
    )


def _trip_edges(
    output: RoutingOutput, trip_table: pd.DataFrame, network: AssignmentNetwork
) -> pd.DataFrame:
    """Build the sailed-edge table, ordered by trip and sequence.

    The routed columns are taken out of ``output.edges`` one by one and put in their final
    order straight away. A full register gives millions of rows, so this keeps peak memory
    near one copy of the table instead of several.
    """

    def take(name: str) -> npt.NDArray[Any]:
        parts = output.edges.pop(name, [])
        return np.concatenate(parts) if parts else np.array([], dtype=object)

    voyage = take("voyage_index").astype(np.int64)
    seq = take("seq").astype(np.int64)
    order = np.lexsort((seq, voyage))
    voyage = voyage[order]
    index = take("edge_index").astype(np.int64)[order]
    info = trip_table.set_index("voyage_index")[
        ["trip_id", "vessel_rws_class", "cargo_t", "is_loaded"]
    ].reindex(voyage)
    node_ids = np.asarray(network.node_ids, dtype=object)
    arc_ids = np.asarray([e.arc_id for e in network.edges], dtype=object)
    lock_counts = np.array([e.lock_count for e in network.edges], dtype=np.int64)
    data: dict[str, Any] = {
        "voyage_index": voyage,
        "trip_id": info["trip_id"].array,
        "seq": seq[order],
        "edge_index": index,
        "arc_id": arc_ids[index],
        "from_node": node_ids[take("from_node").astype(np.int64)[order]],
        "to_node": node_ids[take("to_node").astype(np.int64)[order]],
        # Static section attributes, so one row can be checked by hand without a join.
        "distance_km": network.array("distance_km")[index],
        "speed_km_per_h": network.array("speed_km_per_h")[index],
        "lock_count": lock_counts[index],
        "lock_time_h": network.array("lock_service_time_h")[index],
    }
    for name in EDGE_COLUMNS:
        if name not in data:
            data[name] = take(name)[order]
    # Columns a simulator added, such as lock waiting time, follow the routed columns.
    for name in list(output.edges):
        if name not in data:
            data[name] = take(name)[order]
    for name in ("vessel_rws_class", "cargo_t", "is_loaded"):
        data[name] = info[name].array
    return pd.DataFrame(data, copy=False)


def _intensity(trip_edges: pd.DataFrame, edges: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    simulated = {
        name: (name, "sum")
        for name in ("lock_waiting_h", "lock_service_h")
        if name in trip_edges.columns
    }
    summed = (
        trip_edges.assign(empty=~trip_edges["is_loaded"].astype(bool))
        .groupby("edge_index")
        .agg(
            trip_count=("voyage_index", "size"),
            trip_count_empty=("empty", "sum"),
            cargo_t=("cargo_t", "sum"),
            **{name: (name, "sum") for name in (*PENALTY_COLUMNS, "penalty_total_h")},
            reported_time_h=("reported_time_h", "sum"),
            distance_cost_eur=("distance_cost_eur", "sum"),
            time_cost_eur=("time_cost_eur", "sum"),
            fuel_cost_eur=("fuel_cost_eur", "sum"),
            reported_cost_eur=("reported_cost_eur", "sum"),
            choice_cost_eur=("choice_cost_eur", "sum"),
            fuel_l=("fuel_l", "sum"),
            **simulated,
        )
    )
    return edges.merge(summed, left_on="edge_index", right_index=True, how="inner")


def _trip_penalties(
    output: RoutingOutput, trip_table: pd.DataFrame, network: AssignmentNetwork
) -> pd.DataFrame:
    """Every unmet limit and preference of the routed trips, by trip and sailing order."""
    table = pd.DataFrame.from_records(output.trip_penalties, columns=list(TRIP_PENALTY_FIELDS))
    # Stable sort: the limits on one section keep the order the penalty profile gives them.
    table = table.sort_values(["voyage_index", "seq"], kind="stable", ignore_index=True)
    index = table["edge_index"].to_numpy(dtype=np.int64)
    info = trip_table.set_index("voyage_index")[["trip_id", "vessel_rws_class", "is_loaded"]]
    info = info.reindex(table["voyage_index"].to_numpy())
    edges = network.edges
    table["trip_id"] = info["trip_id"].to_numpy()
    table["arc_id"] = [edges[i].arc_id for i in index]
    table["section_code"] = [edges[i].section_code for i in index]
    table["name"] = [edges[i].name for i in index]
    table["vessel_rws_class"] = info["vessel_rws_class"].to_numpy()
    table["is_loaded"] = info["is_loaded"].to_numpy(dtype=bool)
    for name in ("required_m", "limit_m", "penalty_h"):
        table[name] = pd.to_numeric(table[name], errors="coerce").astype(float)
    return table[list(TRIP_PENALTY_COLUMNS)]


def _penalised(output: RoutingOutput, edges: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    rows = [
        dict(zip(PENALISED_KEY_COLUMNS, key, strict=True))
        | {"trips": trips, "cargo_t": cargo, "vessel_classes": ",".join(sorted(classes))}
        for key, (trips, cargo, classes) in sorted(
            output.penalised.items(), key=lambda item: tuple(map(str, item[0]))
        )
    ]
    columns = [*PENALISED_KEY_COLUMNS, "trips", "cargo_t", "vessel_classes"]
    table = pd.DataFrame(rows, columns=columns)
    meta = edges[["edge_index", "arc_id", "section_code", "name", "geometry"]]
    return gpd.GeoDataFrame(
        table.merge(meta, on="edge_index"), geometry="geometry", crs=NETWORK_CRS
    )


def _limit_text(rows: pd.DataFrame) -> str:
    """The distinct limits of one trip in sailing order, such as ``beam NL001 13.5 m``."""
    seen: dict[str, None] = {}
    for kind, structure, limit in zip(
        rows["penalty_type"], rows["structure_id"], rows["limit_m"], strict=True
    ):
        text = f"{kind} {structure}".strip() + ("" if pd.isna(limit) else f" {limit:g} m")
        seen.setdefault(text, None)
    return "; ".join(seen)


def penalised_trip_table(result: AssignmentResult) -> pd.DataFrame:
    """One row per routed trip with penalty hours, ordered as the trips.

    Hours per penalty type are summed over the trip's sections. ``penalty_cost_eur`` is the
    penalty priced at the vessel's hourly rate, the difference between the cost with penalties
    (``choice_total_cost_eur``) and without (``reported_total_cost_eur``).
    ``limits_with_penalty`` lists each limit or preference that added hours, in sailing order.
    """
    trips = result.trips
    chosen = trips[(trips["status"] == "success") & (trips["penalty_total_h"] > 0)]
    table = chosen.set_index("voyage_index")
    found = result.trip_penalties
    found = found[found["voyage_index"].isin(table.index) & (found["penalty_h"] > 0)]
    hours = found.pivot_table(
        index="voyage_index", columns="penalty_type", values="penalty_h", aggfunc="sum"
    )
    for name in PENALTY_COLUMNS:
        kind = name.removeprefix("penalty_").removesuffix("_h")
        table[name] = hours[kind].reindex(table.index).fillna(0.0) if kind in hours else 0.0
    grouped = found.groupby("voyage_index")
    table["sections_with_penalty_hours"] = (
        grouped["seq"].nunique().reindex(table.index).fillna(0).astype(np.int64)
    )
    table["penalty_cost_eur"] = table["choice_total_cost_eur"] - table["reported_total_cost_eur"]
    texts = {int(cast(Any, k)): _limit_text(rows) for k, rows in grouped}
    table["limits_with_penalty"] = [texts.get(int(k), "") for k in table.index]
    return table.reset_index()[list(PENALISED_TRIP_COLUMNS)]


def assign_traffic(
    trips: AssignmentTrips,
    network: AssignmentNetwork,
    cost_inputs: CostInputs,
    catalogue: VesselCatalogue,
    restrictions: Iterable[ArcRestriction] | RestrictionIndex = (),
    *,
    settings: AssignmentSettings | None = None,
    penalties: NavigabilityPenalties | None = None,
    preferences: RoutePreferences | None = None,
    simulator: RouteSimulator | None = None,
) -> AssignmentResult:
    """Route every trip and report its time, fuel and cost from the cost function.

    1. Snap origin and destination to the network and check vessel and cost inputs.
    2. Group trips by routing key and search once per key and origin node, minimising
       ``settings.metric``. Penalties from limits and preferences steer the search.
    3. Reprice each chosen route with the exact load. Fixed cost is added once per trip.
    4. Sum traffic, cost and penalties per edge.

    With a ``simulator`` the routes of step 2 are replayed in time, for example with lock
    queues. The simulator returns the routes that were sailed, repriced with the time spent
    waiting, and extra tables. Without one, the result is exactly the free-flow assignment.
    """
    settings = settings or AssignmentSettings()
    penalties = penalties or NavigabilityPenalties()
    preferences = preferences or RoutePreferences()
    # A plain dict, so the index can be sent to worker processes.
    index = dict(
        restrictions if isinstance(restrictions, Mapping) else build_restriction_index(restrictions)
    )
    unknown_arcs = set(index) - {edge.arc_id for edge in network.edges}
    if unknown_arcs:
        logger.warning("%d restriction arcs are not in the network", len(unknown_arcs))

    prepared = prepare_trips(
        trips, network, build_snap_index(network), catalogue, cost_inputs, settings
    )
    table = prepared.table
    pending = table[table["status"] == TRIP_PENDING]
    logger.info("Routing %d of %d trips", len(pending), len(table))
    context = RoutingContext(
        network,
        edge_travel(network),
        index,
        catalogue,
        cost_inputs,
        settings,
        penalties,
        preferences,
    )
    output = route_trips(context, pending)
    extra_tables: Mapping[str, pd.DataFrame] = {}
    simulation_summary: Mapping[str, Any] = {}
    if simulator is not None:
        outcome = simulator.simulate(context, pending, output)
        output, extra_tables, simulation_summary = outcome.output, outcome.tables, outcome.summary

    routed = pd.DataFrame.from_records(output.trips)
    if routed.empty:
        routed = pd.DataFrame(columns=["voyage_index", "status", "detail", "route_metric"])
    trip_table = table.drop(columns=["routing_key", "departure_at"]).set_index("voyage_index")
    routed = routed.set_index("voyage_index")
    trip_table.update(routed[["status", "detail"]])
    trip_table = trip_table.join(routed.drop(columns=["status", "detail"]), how="left")
    trip_table["route_metric"] = settings.metric.value
    # The same columns whether or not any trip was routed, so readers need no special case.
    text_columns = {"fuel_lowest_confidence", "cost_rate_source"}
    for name in TRIP_RESULT_COLUMNS:
        if name not in trip_table.columns:
            trip_table[name] = None if name in text_columns else np.nan
    trip_table = trip_table.reset_index()

    edges = edge_table(network)
    trip_edges = _trip_edges(output, trip_table, network)
    status_counts = trip_table["status"].value_counts().sort_index()
    summary = {
        "trips": len(trip_table),
        "status_counts": {str(k): int(v) for k, v in status_counts.items()},
        "route_metric": settings.metric.value,
        "network_edges": network.edge_count,
        "network_nodes": len(network.node_ids),
        "network_components": network.component_count(),
        "restriction_arcs": len(index),
        "missing_vessel_classes": list(prepared.coverage.missing_vessels),
        "missing_cost_rates": [list(pair) for pair in prepared.coverage.missing_rates],
        "trip_rejections": len(trips.rejections),
        "excluded_duplicate_rows": trips.excluded_duplicate_rows,
    }
    if simulator is not None:
        summary["simulation"] = dict(simulation_summary)
    logger.info("Assignment finished: %s", summary["status_counts"])
    return AssignmentResult(
        trip_table,
        trip_edges,
        _intensity(trip_edges, edges),
        _penalised(output, edges),
        prepared.coverage,
        MappingProxyType(summary),
        trips.rejections,
        _trip_penalties(output, trip_table, network),
        MappingProxyType(dict(extra_tables)),
    )
