from dataclasses import replace

import pytest

from iww_route_assignment import (
    ArcTravelInput,
    FuelConsumptionObservation,
    FuelProxyWeights,
    LoadingAnchors,
    LoadingCategory,
    ScenarioCostParameters,
    TripCostInput,
    ValidationError,
    VesselReference,
)
from iww_route_assignment.domain import normalise_cemt_class, normalise_rws_class


def test_class_aliases_are_normalised() -> None:
    assert normalise_rws_class(" BII-6B ") == "BII-6b"
    assert normalise_cemt_class("VIB") == "VIb"


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("BII-2B", "BII-2b"),
        ("bii-2b", "BII-2b"),
        ("BII-6l", "BII-6l"),
        ("BII-6L", "BII-6l"),
        ("C3L", "C3l"),
        ("c2b", "C2b"),
        ("m8", "M8"),
        # Different codes stay different; no unverified crosswalk is implied.
        ("B04", "B04"),
        ("BO4", "BO4"),
        ("BIIa-1", "BIIa-1"),
        ("BII-1", "BII-1"),
    ],
)
def test_convoy_suffix_case_is_canonical(label: str, expected: str) -> None:
    assert normalise_rws_class(label) == expected


def test_fuel_has_no_goods_type_field() -> None:
    from dataclasses import fields

    assert "vessel_profile" not in {field.name for field in fields(FuelConsumptionObservation)}


@pytest.mark.parametrize("field", ["distance_km", "lock_waiting_time_h"])
def test_arc_rejects_negative_physical_values(field: str) -> None:
    values = {"distance_km": 1.0, "realised_speed_km_per_h": 10.0, field: -1.0}
    with pytest.raises(ValidationError, match="non-negative"):
        ArcTravelInput(**values)


@pytest.mark.parametrize("speed", [0.0, -1.0, float("nan"), float("inf")])
def test_arc_requires_positive_finite_speed(speed: float) -> None:
    with pytest.raises(ValidationError, match="greater than zero"):
        ArcTravelInput(distance_km=1.0, realised_speed_km_per_h=speed)


def test_empty_trip_rejects_cargo() -> None:
    with pytest.raises(ValidationError, match="empty trip"):
        TripCostInput(cargo_t=1.0, is_loaded=False)


def test_scenario_rejects_idle_factor_above_one() -> None:
    with pytest.raises(ValidationError, match="must not exceed 1"):
        ScenarioCostParameters(1.0, 3.0, 2.0, idle_fuel_factor=1.1)


def test_loading_anchors_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="light < medium < heavy"):
        LoadingAnchors(light=0.0, medium=1.0, heavy=0.5)


@pytest.mark.parametrize(
    "values",
    [
        (0.4, 0.4, 0.8),  # light equal to medium
        (-0.1, 0.5, 0.8),  # below 0
        (0.4, 0.65, 1.1),  # above 1
        (0.4, float("nan"), 0.8),
        (0.4, 0.65, float("inf")),
    ],
)
def test_loading_anchors_reject_unordered_and_non_finite_values(
    values: tuple[float, float, float],
) -> None:
    with pytest.raises(ValidationError, match="Loading anchor"):
        LoadingAnchors(*values)


def test_loading_anchors_have_no_default_and_accept_the_bounds() -> None:
    with pytest.raises(TypeError):
        LoadingAnchors()  # type: ignore[call-arg]
    bounds = LoadingAnchors(0.0, 0.5, 1.0)
    assert (bounds.light, bounds.medium, bounds.heavy) == (0.0, 0.5, 1.0)
    assert bounds.value_for(LoadingCategory.MEDIUM) == 0.5


def test_fuel_observation_requires_positions_and_their_source() -> None:
    values = ("row", "M1", "I", 1.0, 2.0, 3.0, "test")
    with pytest.raises(ValidationError, match="loading_anchors must be a LoadingAnchors"):
        FuelConsumptionObservation(*values, (0.4, 0.65, 0.8), "test")  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="loading_source"):
        FuelConsumptionObservation(*values, LoadingAnchors(0.4, 0.65, 0.8), " ")


def test_proxy_weights_require_a_positive_component() -> None:
    weights = FuelProxyWeights()
    values = {
        field: 0.0
        for field in (
            "family_mismatch",
            "cemt_rank",
            "log_capacity",
            "beam",
            "length",
            "draught_loaded",
            "draught_empty",
        )
    }
    with pytest.raises(ValidationError, match="At least one"):
        replace(weights, **values)


def test_fuel_observation_normalises_keys() -> None:
    observation = FuelConsumptionObservation(
        source_row_id="row",
        vessel_rws_class="BII-6B",
        waterway_cemt_class="VIC",
        diesel_light_l_per_km=1.0,
        diesel_medium_l_per_km=2.0,
        diesel_heavy_l_per_km=3.0,
        source_dataset="test",
        loading_anchors=LoadingAnchors(0.4, 0.65, 0.8),
        loading_source="test",
    )
    assert observation.vessel_rws_class == "BII-6b"
    assert observation.waterway_cemt_class == "VIc"


def test_vessel_reference_rejects_missing_physical_values() -> None:
    with pytest.raises(ValidationError, match="capacity_t"):
        VesselReference("M1", "I", 0.0, 5.0, 40.0, 2.0, 1.0)
