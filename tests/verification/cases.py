"""Hand-calculated verification cases for the cost and fuel formulas.

Each case states the requirement it verifies, the arithmetic performed by hand
and the expected values. The expected values are written out in full so that a
reviewer can repeat the calculation without running the code.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from iww_route_assignment import (
    ArcTravelInput,
    CostRates,
    FuelConsumptionObservation,
    LoadingAnchors,
    LoadingCategory,
    ScenarioCostParameters,
    TableFuelConsumptionProvider,
    TripCostInput,
    VesselReference,
    calculate_arc_cost,
    calculate_arc_costs,
    calculate_trip_fixed_cost,
    combine_trip_cost,
)

TOLERANCE = 1e-9


@dataclass(frozen=True, slots=True)
class VerificationCase:
    """One verifiable claim with its hand calculation and expected values."""

    case_id: str
    requirement: str
    description: str
    hand_calculation: str
    expected: Mapping[str, Any]
    compute: Callable[[], Mapping[str, Any]]


RATES = CostRates(
    appearance="droge_bulk",
    vessel_rws_class="M1",
    labour_eur_per_h=20.0,
    labour_waiting_eur_per_h=15.0,
    maintenance_eur_per_h=5.0,
    maintenance_eur_per_km=2.0,
    insurance_eur_per_h=3.0,
    interest_eur_per_percent_h=1.0,
    depreciation_eur_per_h=10.0,
    port_dues_eur_per_h=4.0,
    other_eur_per_h=6.0,
    loading_eur_per_t=1.0,
    unloading_eur_per_t=2.0,
    source="verification-case",
)

SCENARIO = ScenarioCostParameters(
    fuel_price_eur_per_l=1.5,
    interest_rate_percent=4.0,
    cargo_waiting_time_h=2.0,
    idle_fuel_factor=0.2,
)

ARC = ArcTravelInput(
    distance_km=60.0,
    realised_speed_km_per_h=12.0,
    lock_service_time_h=0.5,
    lock_waiting_time_h=0.25,
    bridge_service_time_h=0.25,
    real_delay_time_h=0.0,
    calibration_delay_time_h=0.5,
    relaxation_penalty_time_h=0.5,
)

# The loading positions of the M1 in STREAM: light, medium and heavy figures belong to a
# ship that is 45 %, 75 % and 90 % full on a loaded trip.
M1_POSITIONS = LoadingAnchors(light=0.45, medium=0.75, heavy=0.90)

OBSERVATIONS = (
    FuelConsumptionObservation(
        source_row_id="verification:M1:I",
        vessel_rws_class="M1",
        waterway_cemt_class="I",
        diesel_light_l_per_km=4.0,
        diesel_medium_l_per_km=6.0,
        diesel_heavy_l_per_km=8.0,
        source_dataset="verification-case",
        loading_anchors=M1_POSITIONS,
        loading_source="verification-case",
    ),
    FuelConsumptionObservation(
        source_row_id="verification:M1:Va",
        vessel_rws_class="M1",
        waterway_cemt_class="Va",
        diesel_light_l_per_km=6.0,
        diesel_medium_l_per_km=8.0,
        diesel_heavy_l_per_km=10.0,
        source_dataset="verification-case",
        loading_anchors=M1_POSITIONS,
        loading_source="verification-case",
    ),
    FuelConsumptionObservation(
        source_row_id="verification:M1:I:container",
        vessel_rws_class="M1",
        waterway_cemt_class="I",
        diesel_light_l_per_km=5.0,
        diesel_medium_l_per_km=7.0,
        diesel_heavy_l_per_km=9.0,
        source_dataset="verification-case",
        loading_anchors=M1_POSITIONS,
        loading_source="verification-case",
    ),
)

REFERENCES = (
    VesselReference("M1", "I", 350.0, 5.05, 38.5, 2.2, 1.0),
    VesselReference("M2", "II", 550.0, 6.6, 50.0, 2.5, 1.2),
)

PROVIDER = TableFuelConsumptionProvider(OBSERVATIONS[:2], REFERENCES)


def _arc_cost_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "I", loading_category=LoadingCategory.MEDIUM)
    result = calculate_arc_cost(ARC, RATES, SCENARIO, fuel)
    return {
        "movement_time_h": result.movement_time_h,
        "reported_fixed_time_h": result.reported_fixed_time_h,
        "reported_time_h": result.reported_time_h,
        "choice_time_h": result.choice_time_h,
        "distance_cost_eur": result.distance_cost_eur,
        "time_cost_eur": result.time_cost_eur,
        "sailing_fuel_l": result.sailing_fuel_l,
        "idle_fuel_l": result.idle_fuel_l,
        "sailing_fuel_cost_eur": result.sailing_fuel_cost_eur,
        "idle_fuel_cost_eur": result.idle_fuel_cost_eur,
        "reported_variable_cost_eur": result.reported_variable_cost_eur,
        "choice_only_cost_eur": result.choice_only_cost_eur,
        "choice_cost_eur": result.choice_cost_eur,
    }


def _interest_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "I", loading_category=LoadingCategory.MEDIUM)
    result = calculate_arc_cost(ARC, RATES, SCENARIO, fuel)
    return {"interest_cost_eur": result.interest_cost_eur}


def _fixed_cost_actual() -> dict[str, Any]:
    loaded = calculate_trip_fixed_cost(TripCostInput(500.0, True), RATES, SCENARIO)
    empty = calculate_trip_fixed_cost(TripCostInput(0.0, False), RATES, SCENARIO)
    return {
        "loading_cost_eur": loaded.loading_cost_eur,
        "unloading_cost_eur": loaded.unloading_cost_eur,
        "cargo_waiting_cost_eur": loaded.cargo_waiting_cost_eur,
        "total_fixed_cost_eur": loaded.total_fixed_cost_eur,
        "empty_total_fixed_cost_eur": empty.total_fixed_cost_eur,
    }


def _trip_total_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "I", loading_category=LoadingCategory.MEDIUM)
    arc = calculate_arc_cost(ARC, RATES, SCENARIO, fuel)
    fixed = calculate_trip_fixed_cost(TripCostInput(500.0, True), RATES, SCENARIO)
    trip = combine_trip_cost((arc, arc), fixed)
    return {
        "arc_reported_cost_eur": trip.arc_reported_cost_eur,
        "reported_total_cost_eur": trip.reported_total_cost_eur,
        "choice_total_cost_eur": trip.choice_total_cost_eur,
        "total_cost_eur": trip.total_cost_eur,
    }


def _loading_interpolation_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "I", loading_ratio=0.60)
    return {
        "fuel_rate_l_per_km": fuel.fuel_rate_l_per_km,
        "method": fuel.method.value,
        "confidence": fuel.confidence.value,
    }


def _loading_outside_positions_actual() -> dict[str, Any]:
    empty = PROVIDER.resolve("M1", "I", loading_ratio=0.0)
    part = PROVIDER.resolve("M1", "I", loading_ratio=0.30)
    full = PROVIDER.resolve("M1", "I", loading_ratio=1.0)
    return {
        "empty_fuel_rate_l_per_km": empty.fuel_rate_l_per_km,
        "empty_applied_loading_ratio": empty.applied_loading_ratio,
        "part_loaded_fuel_rate_l_per_km": part.fuel_rate_l_per_km,
        "full_fuel_rate_l_per_km": full.fuel_rate_l_per_km,
        "full_applied_loading_ratio": full.applied_loading_ratio,
        "method": full.method.value,
    }


def _waterway_interpolation_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "III", loading_category=LoadingCategory.MEDIUM)
    return {
        "fuel_rate_l_per_km": fuel.fuel_rate_l_per_km,
        "method": fuel.method.value,
        "confidence": fuel.confidence.value,
    }


def _profile_separation_actual() -> dict[str, Any]:
    general = PROVIDER.resolve("M1", "I", loading_category=LoadingCategory.HEAVY)
    container = TableFuelConsumptionProvider(OBSERVATIONS[2:]).resolve(
        "M1", "I", loading_category=LoadingCategory.HEAVY
    )
    return {
        "general_fuel_rate_l_per_km": general.fuel_rate_l_per_km,
        "container_fuel_rate_l_per_km": container.fuel_rate_l_per_km,
    }


def _batch_equivalence_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "I", loading_category=LoadingCategory.MEDIUM)
    scalar = calculate_arc_cost(ARC, RATES, SCENARIO, fuel)
    batch = calculate_arc_costs((ARC, ARC), RATES, SCENARIO, (fuel, fuel))
    return {
        "batch_length": len(batch),
        "maximum_absolute_difference": max(
            abs(item.reported_variable_cost_eur - scalar.reported_variable_cost_eur)
            for item in batch
        ),
    }


def _empty_trip_actual() -> dict[str, Any]:
    fuel = PROVIDER.resolve("M1", "I", loading_category=LoadingCategory.LIGHT)
    arc = calculate_arc_cost(ARC, RATES, SCENARIO, fuel)
    fixed = calculate_trip_fixed_cost(TripCostInput(0.0, False), RATES, SCENARIO)
    total = combine_trip_cost((arc, arc), fixed)
    return {
        "fixed_cost_eur": total.fixed_cost_eur,
        "total_cost_eur": total.total_cost_eur,
        "reported_total_cost_eur": total.reported_total_cost_eur,
    }


CASES: tuple[VerificationCase, ...] = (
    VerificationCase(
        case_id="V-COST-005",
        requirement="Total remains populated with zero fixed cost",
        description="An empty two-arc trip retains operating cost and supplied penalties.",
        hand_calculation=(
            "per arc: 120 + 312 + sailing fuel 4 l/km x 60 km x 1.5 = 360 "
            "+ idle fuel 4 x 12 km/h x 0.2 x 1 h x 1.5 = 14.4, so 806.4; "
            "reported = 1612.8; penalty = 2 x 52; total = 1716.8; fixed = 0"
        ),
        expected={
            "fixed_cost_eur": 0.0,
            "total_cost_eur": 1716.8,
            "reported_total_cost_eur": 1612.8,
        },
        compute=_empty_trip_actual,
    ),
    VerificationCase(
        case_id="V-COST-001",
        requirement="Arc time and cost decomposition",
        description="Reported and choice cost for one arc with locks and a bridge.",
        hand_calculation=(
            "movement = 60 / 12 = 5 h; fixed = 0.5 + 0.25 + 0.25 = 1 h; reported = 6 h; "
            "choice only = 0.5 + 0.5 = 1 h; distance cost = 2 x 60 = 120; "
            "time cost = (20 + 5 + 3 + 4 x 1 + 10 + 4 + 6) x 6 = 52 x 6 = 312; "
            "sailing fuel = 6 l/km x 60 km = 360 l at 1.5 = 540; "
            "idle fuel = 6 l/km x 12 km/h x 0.2 x 1 h = 14.4 l at 1.5 = 21.6; "
            "reported variable = 120 + 312 + 540 + 21.6 = 993.6; "
            "choice only cost = 52 x 1 = 52; choice cost = 1045.6"
        ),
        expected={
            "movement_time_h": 5.0,
            "reported_fixed_time_h": 1.0,
            "reported_time_h": 6.0,
            "choice_time_h": 7.0,
            "distance_cost_eur": 120.0,
            "time_cost_eur": 312.0,
            "sailing_fuel_l": 360.0,
            "idle_fuel_l": 14.4,
            "sailing_fuel_cost_eur": 540.0,
            "idle_fuel_cost_eur": 21.6,
            "reported_variable_cost_eur": 993.6,
            "choice_only_cost_eur": 52.0,
            "choice_cost_eur": 1045.6,
        },
        compute=_arc_cost_actual,
    ),
    VerificationCase(
        case_id="V-COST-002",
        requirement="Interest is charged per percentage point",
        description="Interest cost multiplies the rate by the interest percentage, not a fraction.",
        hand_calculation="interest = 4 percentage points x 1.0 EUR per point-hour x 6 h = 24",
        expected={"interest_cost_eur": 24.0},
        compute=_interest_actual,
    ),
    VerificationCase(
        case_id="V-COST-003",
        requirement="Route-independent trip cost",
        description="Loading, unloading and cargo waiting apply once, and only to loaded trips.",
        hand_calculation=(
            "loading = 1 x 500 = 500; unloading = 2 x 500 = 1000; waiting = 15 x 2 = 30; "
            "total = 1530; an empty trip pays nothing"
        ),
        expected={
            "loading_cost_eur": 500.0,
            "unloading_cost_eur": 1000.0,
            "cargo_waiting_cost_eur": 30.0,
            "total_fixed_cost_eur": 1530.0,
            "empty_total_fixed_cost_eur": 0.0,
        },
        compute=_fixed_cost_actual,
    ),
    VerificationCase(
        case_id="V-COST-004",
        requirement="Trip total adds fixed cost once",
        description="Two identical arcs plus one fixed trip cost.",
        hand_calculation=(
            "arc reported = 2 x 993.6 = 1987.2; total reported = 1987.2 + 1530 = 3517.2; "
            "arc choice = 2 x 1045.6 = 2091.2; total choice = 2091.2 + 1530 = 3621.2"
        ),
        expected={
            "arc_reported_cost_eur": 1987.2,
            "reported_total_cost_eur": 3517.2,
            "choice_total_cost_eur": 3621.2,
            "total_cost_eur": 3621.2,
        },
        compute=_trip_total_actual,
    ),
    VerificationCase(
        case_id="V-FUEL-001",
        requirement="Loading-ratio interpolation between the positions of the row",
        description=(
            "The M1 figures belong to loading ratios 0.45, 0.75 and 0.90. A ratio of 0.60 lies "
            "halfway between the light and medium positions."
        ),
        hand_calculation=(
            "fraction = (0.60 - 0.45) / (0.75 - 0.45) = 0.5; rate = 4 + 0.5 x (6 - 4) = 5 l/km"
        ),
        expected={
            "fuel_rate_l_per_km": 5.0,
            "method": "loading_interpolated",
            "confidence": "high",
        },
        compute=_loading_interpolation_actual,
    ),
    VerificationCase(
        case_id="V-FUEL-004",
        requirement="A ratio outside the positions reads the nearest figure",
        description=(
            "Below the light position 0.45 the light figure applies, above the heavy position "
            "0.90 the heavy figure. Nothing is extrapolated."
        ),
        hand_calculation=(
            "empty, ratio 0: below 0.45, so light = 4 l/km, read at 0.45; "
            "ratio 0.30: below 0.45, so 4 l/km; "
            "full, ratio 1: above 0.90, so heavy = 8 l/km, read at 0.90"
        ),
        expected={
            "empty_fuel_rate_l_per_km": 4.0,
            "empty_applied_loading_ratio": 0.45,
            "part_loaded_fuel_rate_l_per_km": 4.0,
            "full_fuel_rate_l_per_km": 8.0,
            "full_applied_loading_ratio": 0.90,
            "method": "observed",
        },
        compute=_loading_outside_positions_actual,
    ),
    VerificationCase(
        case_id="V-FUEL-002",
        requirement="Waterway-class interpolation",
        description="Class III lies halfway between the observed classes I and Va.",
        hand_calculation=(
            "ranks I = 1, III = 3, Va = 5; fraction = (3 - 1) / (5 - 1) = 0.5; "
            "rate = 6 + 0.5 x (8 - 6) = 7 l/km"
        ),
        expected={
            "fuel_rate_l_per_km": 7.0,
            "method": "waterway_interpolated",
            "confidence": "medium",
        },
        compute=_waterway_interpolation_actual,
    ),
    VerificationCase(
        case_id="V-FUEL-003",
        requirement="Fuel sources require explicit selection",
        description="Separate providers explicitly select different source datasets; no merging.",
        hand_calculation=(
            "selected general-source heavy = 8 l/km; selected alternate-source heavy = 9 l/km"
        ),
        expected={
            "general_fuel_rate_l_per_km": 8.0,
            "container_fuel_rate_l_per_km": 9.0,
        },
        compute=_profile_separation_actual,
    ),
    VerificationCase(
        case_id="V-NUM-001",
        requirement="Scalar and batch paths agree",
        description="The vectorised batch reproduces the readable scalar result exactly.",
        hand_calculation="difference between batch and scalar reported cost = 0",
        expected={"batch_length": 2, "maximum_absolute_difference": 0.0},
        compute=_batch_equivalence_actual,
    ),
)


def _assignment_cases() -> tuple[VerificationCase, ...]:
    from . import assignment_cases as a

    return (
        VerificationCase(
            case_id="V-ASSIGN-001",
            requirement="Route search minimises the chosen metric",
            description="Time picks the faster route, cost picks the cheaper route.",
            hand_calculation=(
                "time: A-B-D 2.0 h, A-C-D 1.5 h, so A-C-D. "
                "cost, empty M1 at 4 l/km: A-B-D 10 x 20 + 30 x 2 + 4 x 20 x 2 = 420; "
                "A-C-D 10 x 30 + 30 x 1.5 + 4 x 30 x 2 = 585, so A-B-D at 420"
            ),
            expected={
                "time_route": "A-C-D",
                "time_route_weight_h": 1.5,
                "cost_route": "A-B-D",
                "cost_route_weight_eur": 420.0,
            },
            compute=a.metric_choice_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-002",
            requirement="Reported route cost comes from the cost function, fixed cost once",
            description="A half-loaded trip on A-B-D, priced with its exact load.",
            hand_calculation=(
                "fuel 6 l/km x 20 km = 120 l; arcs 10 x 20 + 30 x 2 + 120 x 2 = 500; "
                "fixed 2 x 175 + 3 x 175 + 7 x 2 = 889; total 500 + 889 = 1389"
            ),
            expected={"fuel_l": 120.0, "fixed_cost_eur": 889.0, "reported_total_cost_eur": 1389.0},
            compute=a.reported_cost_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-003",
            requirement="Penalties steer route choice and never enter reported values",
            description=(
                "A Dutch lock 4.0 m wide on B-D and a German lock 4.55 m wide on C-D. Beam 5.05 m."
            ),
            hand_calculation=(
                "B-D: Dutch, flat 1000 h, so A-B-D choice 2 + 1000 h. "
                "C-D: abroad, 5 h x (5.05 - 4.55) = 2.5 h, so A-C-D choice 1.5 + 2.5 = 4.0 h; "
                "reported time stays 1.5 h"
            ),
            expected={"penalty_total_h": 2.5, "choice_time_h": 4.0, "reported_time_h": 1.5},
            compute=a.penalty_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-004",
            requirement="A rounded search load leaves reported cost exact",
            description="170 t of 350 t searches at ratio 0.5 and is priced at 170/350.",
            hand_calculation=(
                "ratio 170/350 = 0.485714; fuel 4 + 2 x 0.485714 / 0.5 = 5.942857 l/km; "
                "fuel 20 km x 5.942857 = 118.857143 l; arcs 200 + 60 + 237.714286 = 497.714286; "
                "fixed 2 x 170 + 3 x 170 + 7 x 2 = 864; total 1361.714286"
            ),
            expected={
                "routing_loading_ratio": 0.5,
                "fuel_l": 20 * (4 + 2 * (170 / 350) / 0.5),
                "reported_total_cost_eur": 200 + 60 + 2 * 20 * (4 + 2 * (170 / 350) / 0.5) + 864,
            },
            compute=a.rounded_load_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-005",
            requirement="A borrowed fuel rate is sized by capacity and traceable in the outputs",
            description=(
                "M2 (700 t) has no fuel row and borrows from M1 (350 t), the only class with "
                "fuel rows. It carries 175 t against a trip capacity of 350 t."
            ),
            hand_calculation=(
                "ratio 175/350 = 0.5, M1 reads 6 l/km; scale 700/350 = 2, so 12 l/km. "
                "A-B-D 10 x 20 + 30 x 2 + 12 x 20 x 2 = 740; "
                "A-C-D 10 x 30 + 30 x 1.5 + 12 x 30 x 2 = 1065, so A-B-D at 740. "
                "fuel 12 x 20 = 240 l; fixed 2 x 175 + 3 x 175 + 7 x 2 = 889; total 1629"
            ),
            expected={
                "route": "A-B-D",
                "fuel_method": "vessel_proxy",
                "fuel_selected_vessel_rws_class": "M1",
                "fuel_source_row_ids": '["m1-i"]',
                "fuel_proxy_capacity_scale": 2.0,
                "fuel_rate_l_per_km": 12.0,
                "fuel_l": 240.0,
                "route_weight_eur": 740.0,
                "reported_total_cost_eur": 1629.0,
                "fuel_lowest_confidence": "low",
            },
            compute=a.borrowed_fuel_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-006",
            requirement="Under the cost metric a penalty is priced at the hourly rate, in choice "
            "cost only",
            description="A German lock 4.55 m wide on B-D. Empty M1, beam 5.05 m, cost metric.",
            hand_calculation=(
                "penalty 5 h x (5.05 - 4.55) = 2.5 h, priced 30 x 2.5 = 75. "
                "A-B-D reported 200 + 60 + 4 x 20 x 2 = 420, choice 420 + 75 = 495; "
                "A-C-D 300 + 45 + 240 = 585, so A-B-D. "
                "section B-D reported 100 + 30 + 80 = 210, choice 285. "
                "reported time 2 h, choice time 4.5 h"
            ),
            expected={
                "route": "A-B-D",
                "penalty_total_h": 2.5,
                "penalised_section_count": 1,
                "reported_time_h": 2.0,
                "choice_time_h": 4.5,
                "route_weight_eur": 495.0,
                "reported_total_cost_eur": 420.0,
                "choice_total_cost_eur": 495.0,
                "total_cost_eur": 495.0,
                "edge_b_d_penalty_beam_h": 2.5,
                "edge_b_d_choice_cost_eur": 285.0,
                "edge_b_d_reported_cost_eur": 210.0,
            },
            compute=a.priced_penalty_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-007",
            requirement="A trip that starts and ends at one node sails nothing and keeps its "
            "fixed cost",
            description="Origin and destination both snap to node A. 175 t on board.",
            hand_calculation=(
                "no section, so 0 km, 0 h, 0 l; fixed 2 x 175 + 3 x 175 + 7 x 2 = 889; total 889"
            ),
            expected={
                "status": "success",
                "n_edges": 0,
                "sailed_edge_rows": 0,
                "used_edge_rows": 0,
                "distance_km": 0.0,
                "reported_time_h": 0.0,
                "fuel_l": 0.0,
                "fixed_cost_eur": 889.0,
                "reported_total_cost_eur": 889.0,
                "total_cost_eur": 889.0,
                "fuel_lowest_confidence": "",
            },
            compute=a.no_sailing_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-008",
            requirement="Fuel is read at the loading ratios its row states, never outside them",
            description=(
                "The M1 figures 4, 6 and 8 l/km belong to loading ratios 0.45, 0.75 and 0.90. "
                "Trips: empty, 210 t and 350 t of 350 t, all on A-B-D."
            ),
            hand_calculation=(
                "empty: below 0.45, reads 4 l/km; 200 + 60 + 4 x 20 x 2 = 420. "
                "210 t: ratio 0.6, 4 + 2 x (0.6 - 0.45) / 0.3 = 5 l/km; 200 + 60 + 200 = 460; "
                "fixed 5 x 210 + 14 = 1064; total 1524. "
                "350 t: ratio 1 above 0.90, reads 8 l/km; 200 + 60 + 320 = 580; "
                "fixed 5 x 350 + 14 = 1764; total 2344"
            ),
            expected={
                "empty_fuel_rate_l_per_km": 4.0,
                "empty_fuel_method": "observed",
                "empty_reported_total_cost_eur": 420.0,
                "loaded_0_60_fuel_rate_l_per_km": 5.0,
                "loaded_0_60_fuel_method": "loading_interpolated",
                "loaded_0_60_reported_total_cost_eur": 1524.0,
                "full_fuel_rate_l_per_km": 8.0,
                "full_fuel_method": "observed",
                "full_reported_total_cost_eur": 2344.0,
            },
            compute=a.loading_positions_actual,
        ),
        VerificationCase(
            case_id="V-ASSIGN-009",
            requirement="A trip without a connected route is reported, not priced",
            description="The destination lies on section E-F, which no section joins to A.",
            hand_calculation=(
                "two network parts, no route from A to F: status no_path, no sailed section, "
                "no cost value"
            ),
            expected={
                "status": "no_path",
                "detail": "no path in network",
                "network_components": 2,
                "sailed_edge_rows": 0,
                "filled_cost_columns": 0,
            },
            compute=a.no_path_actual,
        ),
    )


CASES = CASES + _assignment_cases()
