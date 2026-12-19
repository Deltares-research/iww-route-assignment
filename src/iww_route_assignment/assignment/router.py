"""Shortest-path search per routing key and origin, then exact repricing per trip.

Trips that share a routing key share edge weights. For the time metric the key is the
vessel class and loading state. For the cost metric it also holds the appearance and the
rounded loading ratio. One search from each origin node serves every trip from it.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, cast

import numpy as np
import numpy.typing as npt
import pandas as pd
from scipy.sparse.csgraph import dijkstra

from ..domain.enums import Confidence, PenaltyType, RouteCostMetric, TripStatus
from ..domain.models import ResolvedFuelRate, TripCostInput
from ..exceptions import IWWRouteAssignmentError
from ..navigability import RestrictionIndex
from .network import AssignmentNetwork
from .penalties import PenaltyProfile, penalty_profile
from .pricing import CostInputs, EdgeTravel, FuelRates, RoutePrice, price_route, search_weights
from .settings import AssignmentSettings, NavigabilityPenalties, RoutePreferences
from .trips import VesselCatalogue

CONFIDENCE_ORDER = (Confidence.HIGH, Confidence.MEDIUM, Confidence.LOW, Confidence.FALLBACK)
PENALTY_COLUMNS = tuple(f"penalty_{kind.value}_h" for kind in PenaltyType)
FUEL_AUDIT_COLUMNS = (
    "fuel_requested_waterway_cemt_class",
    "fuel_selected_vessel_rws_class",
    "fuel_selected_waterway_cemt_class",
    "fuel_source_row_ids",
    "fuel_proxy_capacity_scale",
)
"""Where a fuel rate came from, so one sailed edge can be recomputed from the fuel table."""
EDGE_COLUMNS = (
    "voyage_index",
    "seq",
    "edge_index",
    "from_node",
    "to_node",
    *PENALTY_COLUMNS,
    "penalty_total_h",
    "reported_time_h",
    "distance_cost_eur",
    "time_cost_eur",
    "fuel_cost_eur",
    "reported_cost_eur",
    "choice_cost_eur",
    "fuel_l",
    "fuel_rate_l_per_km",
    "fuel_method",
    "fuel_confidence",
    *FUEL_AUDIT_COLUMNS,
)

TRIP_RESULT_COLUMNS = (
    "n_edges",
    "distance_km",
    "route_weight",
    "reported_time_h",
    "choice_time_h",
    "fuel_l",
    "lock_passages",
    "distance_cost_eur",
    "time_cost_eur",
    "fuel_cost_eur",
    "fixed_cost_eur",
    "reported_total_cost_eur",
    "choice_total_cost_eur",
    "total_cost_eur",
    "penalty_total_h",
    "penalised_section_count",
    "fuel_lowest_confidence",
    "cost_rate_source",
)
"""Trip columns filled for a routed trip. They exist, empty, when no trip is routed."""


@dataclass(frozen=True, slots=True, eq=False)
class RoutingContext:
    """Everything a routing task reads. Built once, shared by every task."""

    network: AssignmentNetwork
    travel: EdgeTravel
    restrictions: RestrictionIndex
    catalogue: VesselCatalogue
    cost_inputs: CostInputs
    settings: AssignmentSettings
    penalties: NavigabilityPenalties
    preferences: RoutePreferences
    lock_count: npt.NDArray[np.int64] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        counts = np.array([edge.lock_count for edge in self.network.edges], dtype=np.int64)
        object.__setattr__(self, "lock_count", counts)


@dataclass(slots=True)
class RoutingOutput:
    """Rows produced by routing a set of trips."""

    trips: list[dict[str, Any]] = field(default_factory=list)
    edges: dict[str, list[npt.NDArray[Any]]] = field(
        default_factory=lambda: {name: [] for name in EDGE_COLUMNS}
    )
    penalised: dict[tuple[Any, ...], list[Any]] = field(default_factory=dict)
    trip_penalties: list[tuple[Any, ...]] = field(default_factory=list)

    def extend(self, other: RoutingOutput) -> None:
        self.trips.extend(other.trips)
        for name, parts in other.edges.items():
            self.edges.setdefault(name, []).extend(parts)
        for key, (trips, cargo, classes) in other.penalised.items():
            self._add_penalised(key, trips, cargo, classes)
        self.trip_penalties.extend(other.trip_penalties)

    def _add_penalised(
        self, key: tuple[Any, ...], trips: int, cargo: float, classes: set[str]
    ) -> None:
        entry = self.penalised.setdefault(key, [0, 0.0, set()])
        entry[0] += trips
        entry[1] += cargo
        entry[2].update(classes)


class RoutingCaches:
    """Per-process caches: penalty profiles per vessel state, fuel rates per ratio."""

    def __init__(self, context: RoutingContext) -> None:
        self.context = context
        self.fuel = FuelRates(context.cost_inputs.fuel_provider)
        self._profiles: dict[tuple[str, bool], PenaltyProfile] = {}
        self._cemts: dict[str, tuple[str, ...]] = {}

    def profile(self, vessel: str, is_loaded: bool) -> PenaltyProfile:
        key = (vessel, is_loaded)
        if key not in self._profiles:
            c = self.context
            self._profiles[key] = penalty_profile(
                c.network,
                c.restrictions,
                c.catalogue.navigability_vessel(vessel, is_loaded),
                c.catalogue.by_class[vessel].vessel_cemt_class,
                c.penalties,
                c.preferences,
            )
        return self._profiles[key]

    def fuel_cemts(self, vessel: str) -> tuple[str, ...]:
        """Waterway class per edge for fuel; the vessel's own class where the edge has none."""
        if vessel not in self._cemts:
            own = self.context.catalogue.by_class[vessel].vessel_cemt_class
            self._cemts[vessel] = tuple(
                edge.waterway_cemt_class or own for edge in self.context.network.edges
            )
        return self._cemts[vessel]

    def fuel_rates(
        self, vessel: str, ratio: float, edges: npt.NDArray[np.int64] | None = None
    ) -> tuple[ResolvedFuelRate, ...]:
        cemts = self.fuel_cemts(vessel)
        chosen = cemts if edges is None else [cemts[i] for i in edges]
        return self.fuel.for_edges(vessel, chosen, ratio)


def _worst_confidence(fuels: tuple[ResolvedFuelRate, ...]) -> str:
    """Lowest fuel confidence on the route; empty for a route without edges."""
    worst = max((fuel.confidence for fuel in fuels), key=CONFIDENCE_ORDER.index, default=None)
    return worst.value if worst is not None else ""


def _fuel_audit(fuels: tuple[ResolvedFuelRate, ...]) -> dict[str, npt.NDArray[Any]]:
    """Fuel audit columns for the edges of one route.

    The source rows are a JSON list, as in the supplied-route results. The capacity scale is
    empty unless the rate was borrowed from another vessel class.
    """
    rows: dict[int, tuple[str, str, str, str, float]] = {}
    for fuel in fuels:
        if id(fuel) not in rows:
            scale = fuel.proxy_capacity_scale
            rows[id(fuel)] = (
                fuel.requested_waterway_cemt_class,
                fuel.selected_vessel_rws_class,
                fuel.selected_waterway_cemt_class,
                json.dumps(fuel.source_row_ids),
                np.nan if scale is None else scale,
            )
    values = [rows[id(fuel)] for fuel in fuels]
    return {
        name: np.array(
            [value[position] for value in values],
            dtype=np.float64 if name == "fuel_proxy_capacity_scale" else object,
        )
        for position, name in enumerate(FUEL_AUDIT_COLUMNS)
    }


def _paths(predecessors: npt.NDArray[np.int32], origin: int, destination: int) -> list[int]:
    nodes = [destination]
    while nodes[-1] != origin:
        nodes.append(int(predecessors[nodes[-1]]))
    nodes.reverse()
    return nodes


def _searches(
    context: RoutingContext, weights: npt.NDArray[np.float64], origins: list[int]
) -> Iterator[tuple[int, npt.NDArray[np.float64], npt.NDArray[np.int32]]]:
    """Run Dijkstra for blocks of origins; yield distances and predecessors per origin."""
    matrix = context.network.search_matrix(weights)
    block = context.settings.origins_per_search
    for start in range(0, len(origins), block):
        chunk = origins[start : start + block]
        distances, predecessors = dijkstra(
            matrix, directed=True, indices=chunk, return_predecessors=True
        )
        for row, origin in enumerate(chunk):
            yield origin, distances[row], predecessors[row]


def _record_edges(
    output: RoutingOutput,
    trip_index: int,
    edges: npt.NDArray[np.int64],
    nodes: list[int],
    profile: PenaltyProfile,
    price: RoutePrice,
) -> None:
    count = len(edges)
    columns = output.edges
    columns["voyage_index"].append(np.full(count, trip_index, dtype=np.int64))
    columns["seq"].append(np.arange(count, dtype=np.int64))
    columns["edge_index"].append(edges)
    columns["from_node"].append(np.asarray(nodes[:-1], dtype=np.int64))
    columns["to_node"].append(np.asarray(nodes[1:], dtype=np.int64))
    for kind, name in zip(PenaltyType, PENALTY_COLUMNS, strict=True):
        columns[name].append(profile.hours[kind][edges])
    columns["penalty_total_h"].append(profile.total_h[edges])
    columns["reported_time_h"].append(price.arcs.reported_time_h)
    columns["distance_cost_eur"].append(price.arcs.distance_cost_eur)
    columns["time_cost_eur"].append(price.arcs.time_cost_eur)
    columns["fuel_cost_eur"].append(
        price.arcs.sailing_fuel_cost_eur + price.arcs.idle_fuel_cost_eur
    )
    columns["reported_cost_eur"].append(price.arcs.reported_variable_cost_eur)
    columns["choice_cost_eur"].append(price.arcs.choice_cost_eur)
    columns["fuel_l"].append(price.arcs.sailing_fuel_l + price.arcs.idle_fuel_l)
    columns["fuel_rate_l_per_km"].append(np.array([f.fuel_rate_l_per_km for f in price.fuels]))
    columns["fuel_method"].append(np.array([f.method.value for f in price.fuels], dtype=object))
    columns["fuel_confidence"].append(
        np.array([f.confidence.value for f in price.fuels], dtype=object)
    )
    for name, values in _fuel_audit(price.fuels).items():
        columns[name].append(values)


TRIP_PENALTY_FIELDS = (
    "voyage_index",
    "seq",
    "edge_index",
    "penalty_type",
    "structure_id",
    "structure_type",
    "required_m",
    "limit_m",
    "penalty_h",
    "source",
)
"""One unmet limit or preference on one sailed section of one trip, as routing records it."""


def record_penalties(
    output: RoutingOutput, edges: npt.NDArray[np.int64], profile: PenaltyProfile, row: Any
) -> int:
    """Record every unmet limit and preference on the route. Return the sections with one.

    A limit with a penalty of 0 hours is recorded too, so the outputs show it was not met.
    """
    penalised = 0
    trip = int(row.voyage_index)
    for seq, edge in enumerate(edges.tolist()):
        details = profile.details.get(edge)
        if not details:
            continue
        penalised += 1
        for d in details:
            structure_type = d.structure_type.value if d.structure_type else ""
            key = (
                edge,
                d.penalty_type.value,
                d.structure_id or "",
                structure_type,
                d.limit_m,
                d.penalty_h,
                d.source,
            )
            output._add_penalised(key, 1, float(row.cargo_t), {row.vessel_rws_class})
            output.trip_penalties.append(
                (
                    trip,
                    seq,
                    edge,
                    d.penalty_type.value,
                    d.structure_id or "",
                    structure_type,
                    d.required_m,
                    d.limit_m,
                    d.penalty_h,
                    d.source,
                )
            )
    return penalised


def key_weights(
    context: RoutingContext, caches: RoutingCaches, first: Any
) -> npt.NDArray[np.float64]:
    """Search weight per edge for the routing key of ``first``, a row of the trip table."""
    metric = context.settings.metric
    vessel, is_loaded = str(first.vessel_rws_class), bool(first.is_loaded)
    profile = caches.profile(vessel, is_loaded)
    if metric is RouteCostMetric.TRAVEL_COST_EUR:
        rates = context.cost_inputs.rates_for(vessel, str(first.appearance))
        fuels = caches.fuel_rates(vessel, float(first.routing_loading_ratio))
        return search_weights(
            metric,
            context.travel,
            profile.total_h,
            rates=rates,
            scenario=context.cost_inputs.scenario,
            fuel_rate_l_per_km=np.array([f.fuel_rate_l_per_km for f in fuels]),
        )
    return search_weights(metric, context.travel, profile.total_h)


def record_route(
    context: RoutingContext,
    caches: RoutingCaches,
    output: RoutingOutput,
    row: Any,
    nodes: list[int],
    route_weight: float,
    record: dict[str, Any],
    profile: PenaltyProfile,
    *,
    fixed_time_adjustment_h: npt.NDArray[np.float64] | None = None,
    extra_edge_columns: dict[str, npt.NDArray[Any]] | None = None,
    extra_trip_fields: dict[str, Any] | None = None,
) -> None:
    """Price one chosen route with the exact load and append it to ``output``.

    ``fixed_time_adjustment_h`` holds one value per route edge and is added to the reported
    fixed time of that edge, for time a simulation realised on this trip only. The
    ``extra_*`` arguments add columns to the edge and trip rows.
    """
    vessel = str(row.vessel_rws_class)
    edges = np.asarray(context.network.path_edges(nodes), dtype=np.int64)
    travel, penalty_h, price_edges = context.travel, profile.total_h, edges
    if fixed_time_adjustment_h is not None:
        travel = EdgeTravel(
            context.travel.distance_km[edges],
            context.travel.speed_km_per_h[edges],
            context.travel.reported_fixed_time_h[edges] + fixed_time_adjustment_h,
        )
        penalty_h, price_edges = profile.total_h[edges], np.arange(len(edges))
    try:
        price = price_route(
            price_edges,
            travel,
            penalty_h,
            caches.fuel_rates(vessel, float(row.loading_ratio), edges),
            context.cost_inputs.rates_for(vessel, str(row.appearance)),
            context.cost_inputs.scenario,
            TripCostInput(cargo_t=float(row.cargo_t), is_loaded=bool(row.is_loaded)),
        )
    except IWWRouteAssignmentError as error:
        output.trips.append(record | {"status": TripStatus.COST_FAIL.value, "detail": str(error)})
        return
    _record_edges(output, int(row.voyage_index), edges, nodes, profile, price)
    for name, values in (extra_edge_columns or {}).items():
        output.edges.setdefault(name, []).append(values)
    output.trips.append(
        record
        | {
            "status": TripStatus.SUCCESS.value,
            "detail": "",
            "n_edges": len(edges),
            "distance_km": float(context.travel.distance_km[edges].sum()),
            "route_weight": route_weight,
            "reported_time_h": float(price.arcs.reported_time_h.sum()),
            "choice_time_h": float(price.arcs.choice_time_h.sum()),
            "fuel_l": float((price.arcs.sailing_fuel_l + price.arcs.idle_fuel_l).sum()),
            "lock_passages": int(context.lock_count[edges].sum()),
            "distance_cost_eur": float(price.arcs.distance_cost_eur.sum()),
            "time_cost_eur": float(price.arcs.time_cost_eur.sum()),
            "fuel_cost_eur": float(
                (price.arcs.sailing_fuel_cost_eur + price.arcs.idle_fuel_cost_eur).sum()
            ),
            "fixed_cost_eur": price.trip.fixed_cost_eur,
            "reported_total_cost_eur": price.trip.reported_total_cost_eur,
            "choice_total_cost_eur": price.trip.choice_total_cost_eur,
            "total_cost_eur": price.trip.choice_total_cost_eur,
            "penalty_total_h": float(profile.total_h[edges].sum()),
            "penalised_section_count": record_penalties(output, edges, profile, row),
            "fuel_lowest_confidence": _worst_confidence(price.fuels),
            "cost_rate_source": context.cost_inputs.rates_for(vessel, str(row.appearance)).source,
        }
        | (extra_trip_fields or {})
    )


def route_group(
    context: RoutingContext, rows: pd.DataFrame, caches: RoutingCaches
) -> RoutingOutput:
    """Route every trip that shares one routing key."""
    output = RoutingOutput()
    metric = context.settings.metric
    first = rows.iloc[0]
    vessel, is_loaded = str(first.vessel_rws_class), bool(first.is_loaded)
    profile = caches.profile(vessel, is_loaded)
    base = {"route_metric": metric.value}

    try:
        weights = key_weights(context, caches, first)
    except IWWRouteAssignmentError as error:
        for trip_index in rows["voyage_index"].tolist():
            output.trips.append(
                {
                    "voyage_index": trip_index,
                    "status": TripStatus.COST_FAIL.value,
                    "detail": f"route search weights: {error}",
                }
                | base
            )
        return output

    by_origin = {int(cast(Any, o)): g for o, g in rows.groupby("origin_node", sort=True)}
    for origin, distances, predecessors in _searches(context, weights, sorted(by_origin)):
        for row in cast(Iterable[Any], by_origin[origin].itertuples(index=False)):
            record = {"voyage_index": row.voyage_index} | base
            destination = int(row.destination_node)
            if not np.isfinite(distances[destination]):
                output.trips.append(
                    record | {"status": TripStatus.NO_PATH.value, "detail": "no path in network"}
                )
                continue
            nodes = _paths(predecessors, int(origin), destination)
            record_route(
                context,
                caches,
                output,
                row,
                nodes,
                float(distances[destination]),
                record,
                profile,
            )
    return output


_WORKER_CONTEXT: RoutingContext | None = None
_WORKER_CACHES: RoutingCaches | None = None


def _init_worker(context: RoutingContext) -> None:
    global _WORKER_CONTEXT, _WORKER_CACHES
    _WORKER_CONTEXT, _WORKER_CACHES = context, RoutingCaches(context)


def _route_task(groups: list[pd.DataFrame]) -> RoutingOutput:
    if _WORKER_CONTEXT is None or _WORKER_CACHES is None:
        raise RuntimeError("Routing worker was not initialised")
    output = RoutingOutput()
    for rows in groups:
        output.extend(route_group(_WORKER_CONTEXT, rows, _WORKER_CACHES))
    return output


def route_trips(context: RoutingContext, pending: pd.DataFrame) -> RoutingOutput:
    """Route pending trips, in worker processes when ``n_workers > 1``.

    Groups are processed in sorted routing-key order, so results do not depend on input
    order or on the number of workers.
    """
    groups = [rows for _, rows in pending.groupby("routing_key", sort=True)]
    output = RoutingOutput()
    workers = context.settings.n_workers
    if workers == 1 or len(groups) < 2:
        caches = RoutingCaches(context)
        for rows in groups:
            output.extend(route_group(context, rows, caches))
        return output

    from concurrent.futures import ProcessPoolExecutor

    # Each worker keeps its own caches, so a vessel state is profiled once per worker.
    tasks = [[rows] for rows in groups]
    with ProcessPoolExecutor(
        max_workers=workers, initializer=_init_worker, initargs=(context,)
    ) as executor:
        for result in executor.map(_route_task, tasks):
            output.extend(result)
    return output
