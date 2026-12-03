"""Hand-calculated verification cases for traffic assignment.

Network: route 1 A-B-D is 20 km at 10 km/h (2 h), route 2 A-C-D is 30 km at 20 km/h
(1.5 h), all on CEMT class I. Vessel M1, capacity 350 t, beam 5.05 m. Rates: hourly
30 EUR/h (labour 10, maintenance 2, insurance 1, interest 4 % x 0.5, depreciation 4,
port 5, other 6), 10 EUR/km, loading 2 EUR/t, unloading 3 EUR/t, waiting labour 7 EUR/h.
Scenario: fuel 2 EUR/l, waiting 2 h. Fuel M1 on class I: 4, 6 and 8 l/km at loading
ratio 0, 0.5 and 1.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import geopandas as gpd
import numpy as np
from shapely import Point

from iww_route_assignment import (
    ArcRestriction,
    AssignmentNetwork,
    AssignmentSettings,
    AssignmentTrips,
    CostInputs,
    CostRates,
    FuelConsumptionObservation,
    LoadingAnchors,
    NetworkEdge,
    RouteCostMetric,
    ScenarioCostParameters,
    StructureType,
    TableFuelConsumptionProvider,
    TripObservation,
    VesselCatalogue,
    VesselReference,
    assign_traffic,
)

M1 = VesselReference("M1", "I", 350.0, 5.05, 38.5, 2.2, 1.0)
NETWORK = AssignmentNetwork(
    (
        NetworkEdge("A|B", "A", "B", 10.0, 10.0, waterway_cemt_class="I"),
        NetworkEdge("B|D", "B", "D", 10.0, 10.0, waterway_cemt_class="I"),
        NetworkEdge("A|C", "A", "C", 15.0, 20.0, waterway_cemt_class="I"),
        NetworkEdge("C|D", "C", "D", 15.0, 20.0, waterway_cemt_class="I"),
    ),
    ("A", "B", "C", "D"),
    np.array([(5.0, 52.0), (5.1, 52.05), (5.1, 51.95), (5.2, 52.0)]),
    (None, None, None, None),
)
COST_INPUTS = CostInputs(
    (
        CostRates(
            "droge_bulk",
            "M1",
            10.0,
            7.0,
            2.0,
            10.0,
            1.0,
            0.5,
            4.0,
            5.0,
            6.0,
            2.0,
            3.0,
            "verification-case",
        ),
    ),
    TableFuelConsumptionProvider(
        [
            FuelConsumptionObservation(
                "m1-i",
                "M1",
                "I",
                4.0,
                6.0,
                8.0,
                "verification-case",
                # Round positions keep the hand calculations short: empty, half full, full.
                LoadingAnchors(0.0, 0.5, 1.0),
                "verification-case",
            )
        ],
        [M1],
    ),
    ScenarioCostParameters(
        fuel_price_eur_per_l=2.0,
        interest_rate_percent=4.0,
        cargo_waiting_time_h=2.0,
        idle_fuel_factor=0.1,
    ),
)
CATALOGUE = VesselCatalogue((M1,))


def _trips(*cargo_t: float) -> AssignmentTrips:
    trips = tuple(
        TripObservation(
            f"trip-{i}",
            "NLAAA",
            "NLDDD",
            None,
            350.0,
            cargo,
            None,
            "",
            "verification-case",
            vessel_rws_class="M1",
            appearance="droge_bulk",
            appearance_source="verification-case",
        )
        for i, cargo in enumerate(cargo_t)
    )
    count = len(trips)
    return AssignmentTrips(
        trips,
        gpd.GeoSeries([Point(4.99, 52.0)] * count, crs="EPSG:4326"),
        gpd.GeoSeries([Point(5.21, 52.0)] * count, crs="EPSG:4326"),
    )


def _route(result: Any, trip_index: int = 0) -> str:
    edges = result.trip_edges
    return "-".join(["A", *edges.loc[edges["voyage_index"] == trip_index, "to_node"]])


def metric_choice_actual() -> dict[str, Any]:
    trips = _trips(0.0)
    time = assign_traffic(
        trips,
        NETWORK,
        COST_INPUTS,
        CATALOGUE,
        settings=AssignmentSettings(metric=RouteCostMetric.TRAVEL_TIME),
    )
    cost = assign_traffic(trips, NETWORK, COST_INPUTS, CATALOGUE)
    return {
        "time_route": _route(time),
        "time_route_weight_h": time.trips.loc[0, "route_weight"],
        "cost_route": _route(cost),
        "cost_route_weight_eur": cost.trips.loc[0, "route_weight"],
    }


def reported_cost_actual() -> dict[str, Any]:
    trip_row = assign_traffic(_trips(175.0), NETWORK, COST_INPUTS, CATALOGUE).trips.iloc[0]
    return {
        "fuel_l": trip_row["fuel_l"],
        "fixed_cost_eur": trip_row["fixed_cost_eur"],
        "reported_total_cost_eur": trip_row["reported_total_cost_eur"],
    }


def penalty_actual() -> dict[str, Any]:
    lock = ArcRestriction("C|D", "DELOCK", StructureType.LOCK, "verification-case", max_beam_m=4.55)
    closed = ArcRestriction(
        "B|D", "NLLOCK", StructureType.LOCK, "verification-case", max_beam_m=4.0
    )
    trip_row = assign_traffic(
        _trips(0.0),
        NETWORK,
        COST_INPUTS,
        CATALOGUE,
        [lock, closed],
        settings=AssignmentSettings(metric=RouteCostMetric.TRAVEL_TIME),
    ).trips.iloc[0]
    return {
        "penalty_total_h": trip_row["penalty_total_h"],
        "choice_time_h": trip_row["choice_time_h"],
        "reported_time_h": trip_row["reported_time_h"],
    }


def rounded_load_actual() -> dict[str, Any]:
    trip_table = assign_traffic(
        _trips(170.0),
        NETWORK,
        COST_INPUTS,
        CATALOGUE,
        settings=AssignmentSettings(routing_ratio_step=0.5),
    ).trips
    return {
        "routing_loading_ratio": trip_table.loc[0, "routing_loading_ratio"],
        "fuel_l": trip_table.loc[0, "fuel_l"],
        "reported_total_cost_eur": trip_table.loc[0, "reported_total_cost_eur"],
    }


# A class without fuel rows -------------------------------------------------------------------
# M2 has the size of M1 and twice its capacity, cost rates of its own and no fuel row. M1 is
# the only class with fuel rows, so M2 borrows from it whatever the stand-in weights are.
M2 = VesselReference("M2", "I", 700.0, 5.05, 38.5, 2.2, 1.0)
_M1_RATES = COST_INPUTS.rates[0]
_M1_FUEL_ROW = FuelConsumptionObservation(
    "m1-i", "M1", "I", 4.0, 6.0, 8.0, "verification-case", LoadingAnchors(0.0, 0.5, 1.0), "case"
)


def _trips_of(vessel: str, *cargo_t: float, destination: tuple[float, float]) -> AssignmentTrips:
    trips = tuple(
        TripObservation(
            f"trip-{i}",
            "NLAAA",
            "NLDDD",
            None,
            350.0,
            cargo,
            None,
            "",
            "verification-case",
            vessel_rws_class=vessel,
            appearance="droge_bulk",
            appearance_source="verification-case",
        )
        for i, cargo in enumerate(cargo_t)
    )
    count = len(trips)
    return AssignmentTrips(
        trips,
        gpd.GeoSeries([Point(4.99, 52.0)] * count, crs="EPSG:4326"),
        gpd.GeoSeries([Point(destination)] * count, crs="EPSG:4326"),
    )


def borrowed_fuel_actual() -> dict[str, Any]:
    cost_inputs = CostInputs(
        (_M1_RATES, replace(_M1_RATES, vessel_rws_class="M2")),
        TableFuelConsumptionProvider([_M1_FUEL_ROW], [M1, M2]),
        COST_INPUTS.scenario,
    )
    result = assign_traffic(
        _trips_of("M2", 175.0, destination=(5.21, 52.0)),
        NETWORK,
        cost_inputs,
        VesselCatalogue((M1, M2)),
    )
    trip_row, edge = result.trips.iloc[0], result.trip_edges.iloc[0]
    return {
        "route": _route(result),
        "fuel_method": edge["fuel_method"],
        "fuel_selected_vessel_rws_class": edge["fuel_selected_vessel_rws_class"],
        "fuel_source_row_ids": edge["fuel_source_row_ids"],
        "fuel_proxy_capacity_scale": edge["fuel_proxy_capacity_scale"],
        "fuel_rate_l_per_km": edge["fuel_rate_l_per_km"],
        "fuel_l": trip_row["fuel_l"],
        "route_weight_eur": trip_row["route_weight"],
        "reported_total_cost_eur": trip_row["reported_total_cost_eur"],
        "fuel_lowest_confidence": trip_row["fuel_lowest_confidence"],
    }


def priced_penalty_actual() -> dict[str, Any]:
    lock = ArcRestriction("B|D", "DELOCK", StructureType.LOCK, "verification-case", max_beam_m=4.55)
    result = assign_traffic(_trips(0.0), NETWORK, COST_INPUTS, CATALOGUE, [lock])
    trip_row, edges = result.trips.iloc[0], result.trip_edges
    return {
        "route": _route(result),
        "penalty_total_h": trip_row["penalty_total_h"],
        "penalised_section_count": trip_row["penalised_section_count"],
        "reported_time_h": trip_row["reported_time_h"],
        "choice_time_h": trip_row["choice_time_h"],
        "route_weight_eur": trip_row["route_weight"],
        "reported_total_cost_eur": trip_row["reported_total_cost_eur"],
        "choice_total_cost_eur": trip_row["choice_total_cost_eur"],
        "total_cost_eur": trip_row["total_cost_eur"],
        "edge_b_d_penalty_beam_h": edges.loc[edges["arc_id"] == "B|D", "penalty_beam_h"].iloc[0],
        "edge_b_d_choice_cost_eur": edges.loc[edges["arc_id"] == "B|D", "choice_cost_eur"].iloc[0],
        "edge_b_d_reported_cost_eur": edges.loc[edges["arc_id"] == "B|D", "reported_cost_eur"].iloc[
            0
        ],
    }


def no_sailing_actual() -> dict[str, Any]:
    """Origin and destination both lie at node A."""
    result = assign_traffic(
        _trips_of("M1", 175.0, destination=(4.99, 52.0)), NETWORK, COST_INPUTS, CATALOGUE
    )
    trip_row = result.trips.iloc[0]
    return {
        "status": trip_row["status"],
        "n_edges": trip_row["n_edges"],
        "sailed_edge_rows": len(result.trip_edges),
        "used_edge_rows": len(result.intensity),
        "distance_km": trip_row["distance_km"],
        "reported_time_h": trip_row["reported_time_h"],
        "fuel_l": trip_row["fuel_l"],
        "fixed_cost_eur": trip_row["fixed_cost_eur"],
        "reported_total_cost_eur": trip_row["reported_total_cost_eur"],
        "total_cost_eur": trip_row["total_cost_eur"],
        "fuel_lowest_confidence": trip_row["fuel_lowest_confidence"],
    }


def loading_positions_actual() -> dict[str, Any]:
    """Fuel figures that belong to loading ratios 0.45, 0.75 and 0.90, as in STREAM."""
    row = replace(_M1_FUEL_ROW, loading_anchors=LoadingAnchors(0.45, 0.75, 0.90))
    cost_inputs = CostInputs(
        (_M1_RATES,), TableFuelConsumptionProvider([row], [M1]), COST_INPUTS.scenario
    )
    result = assign_traffic(
        _trips_of("M1", 0.0, 210.0, 350.0, destination=(5.21, 52.0)),
        NETWORK,
        cost_inputs,
        CATALOGUE,
    )
    first = result.trip_edges.groupby("voyage_index").first()
    actual: dict[str, Any] = {}
    for index, name in enumerate(("empty", "loaded_0_60", "full")):
        actual[f"{name}_fuel_rate_l_per_km"] = first.loc[index, "fuel_rate_l_per_km"]
        actual[f"{name}_fuel_method"] = first.loc[index, "fuel_method"]
        actual[f"{name}_reported_total_cost_eur"] = result.trips.loc[
            index, "reported_total_cost_eur"
        ]
    return actual


def no_path_actual() -> dict[str, Any]:
    """The destination lies on a section that is not connected to the origin."""
    network = AssignmentNetwork(
        (*NETWORK.edges, NetworkEdge("E|F", "E", "F", 10.0, 10.0, waterway_cemt_class="I")),
        ("A", "B", "C", "D", "E", "F"),
        np.array([(5.0, 52.0), (5.1, 52.05), (5.1, 51.95), (5.2, 52.0), (6.0, 52.0), (6.1, 52.0)]),
        (None,) * 5,
    )
    result = assign_traffic(
        _trips_of("M1", 175.0, destination=(6.11, 52.0)), network, COST_INPUTS, CATALOGUE
    )
    trip_row = result.trips.iloc[0]
    return {
        "status": trip_row["status"],
        "detail": trip_row["detail"],
        "network_components": result.summary["network_components"],
        "sailed_edge_rows": len(result.trip_edges),
        "filled_cost_columns": int(
            trip_row[["distance_km", "fuel_l", "reported_total_cost_eur", "total_cost_eur"]]
            .notna()
            .sum()
        ),
    }
