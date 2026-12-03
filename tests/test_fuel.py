from pathlib import Path

import pytest

from iww_route_assignment import (
    Confidence,
    DuplicateFuelObservationError,
    FallbackFuelConsumptionProvider,
    FuelConsumptionObservation,
    FuelCoverageError,
    FuelProxyWeights,
    FuelResolutionMethod,
    FuelResolutionPolicy,
    LoadingAnchors,
    LoadingCategory,
    TableFuelConsumptionProvider,
    ValidationError,
    VesselReference,
)
from iww_route_assignment.assignment import FuelRates
from iww_route_assignment.io import (
    load_fuel_observations_csv,
    load_vessel_references_csv,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_exact_lookup() -> None:
    provider = _provider()
    result = provider.resolve("M1", "I", loading_category=LoadingCategory.HEAVY)
    assert result.fuel_rate_l_per_km == 8.0
    assert result.method is FuelResolutionMethod.OBSERVED
    assert result.confidence is Confidence.HIGH
    assert result.source_row_ids == ("general:M1:I",)


def test_loading_interpolation() -> None:
    result = _provider().resolve("M1", "I", loading_ratio=0.25)
    assert result.fuel_rate_l_per_km == 5.0
    assert result.lower_loading_category is LoadingCategory.LIGHT
    assert result.upper_loading_category is LoadingCategory.MEDIUM
    assert result.loading_interpolation_fraction == 0.5
    assert result.method is FuelResolutionMethod.LOADING_INTERPOLATED


def test_conflicting_sources_are_not_silently_merged() -> None:
    from dataclasses import replace

    observation = load_fuel_observations_csv(FIXTURES / "fuel_observations.csv")[0]
    other = replace(observation, source_row_id="other", diesel_medium_l_per_km=50.0)
    with pytest.raises(DuplicateFuelObservationError):
        TableFuelConsumptionProvider((observation, other))


def test_bounded_waterway_interpolation_uses_cemt_rank() -> None:
    result = _provider().resolve("M1", "II", loading_category=LoadingCategory.LIGHT)
    assert result.fuel_rate_l_per_km == pytest.approx(4.5)
    assert result.waterway_interpolation_fraction == pytest.approx(0.25)
    assert result.lower_waterway_cemt_class == "I"
    assert result.upper_waterway_cemt_class == "Va"
    assert result.method is FuelResolutionMethod.WATERWAY_INTERPOLATED
    assert result.confidence is Confidence.MEDIUM


def test_strict_policy_rejects_out_of_bounds_waterway() -> None:
    provider = _provider(policy=FuelResolutionPolicy.STRICT)
    with pytest.raises(FuelCoverageError, match="bounded waterway coverage"):
        provider.resolve("M1", "0", loading_category=LoadingCategory.LIGHT)


def test_audited_policy_uses_nearest_boundary_without_extrapolation() -> None:
    result = _provider().resolve("M1", "0", loading_category=LoadingCategory.LIGHT)
    assert result.fuel_rate_l_per_km == 4.0
    assert result.selected_waterway_cemt_class == "I"
    assert result.method is FuelResolutionMethod.WATERWAY_PROXY
    assert result.confidence is Confidence.LOW


def test_nearest_vessel_proxy_exposes_distance_terms() -> None:
    result = _provider().resolve("M3", "Va", loading_category=LoadingCategory.LIGHT)
    assert result.selected_vessel_rws_class == "M2"
    # The M2 light figure on Va is 10. The M3 holds 700 t and the M2 550 t, so the borrowed
    # rate is sized by 700 / 550 = 1.272727: 12.72727 l/km.
    assert result.fuel_rate_l_per_km == pytest.approx(10.0 * 700 / 550)
    assert result.fuel_rate_l_per_km == pytest.approx(12.72727, abs=1e-5)
    assert result.proxy_capacity_scale == pytest.approx(1.272727, abs=1e-6)
    assert result.method is FuelResolutionMethod.VESSEL_PROXY
    assert result.proxy_distance is not None
    assert dict(result.proxy_distance_terms)["log_capacity"] > 0
    assert result.proxy_weights_version == "v3"


def _family_case() -> tuple[TableFuelConsumptionProvider, TableFuelConsumptionProvider]:
    anchors = LoadingAnchors(0.4, 0.65, 0.8)

    def row(vessel: str, light: float) -> FuelConsumptionObservation:
        return FuelConsumptionObservation(
            f"t:{vessel}", vessel, "VIb", light, light, light, "synthetic", anchors, "synthetic"
        )

    observations = (row("BII-4", 30.0), row("C3b", 20.0))
    references = (
        VesselReference("BII-2b", "VIa", 5601.0, 22.8, 105.0, 4.0, 2.2),
        VesselReference("BII-4", "VIb", 11186.0, 22.8, 193.0, 4.0, 1.8),
        VesselReference("C3b", "VIa", 5454.0, 22.8, 105.0, 3.5, 1.5),
    )
    return (
        TableFuelConsumptionProvider(observations, references),
        TableFuelConsumptionProvider(
            observations, references, proxy_weights=FuelProxyWeights(family_mismatch=3.0)
        ),
    )


def test_a_closer_class_of_another_family_is_chosen() -> None:
    # Distance from BII-2b, weights 1, 1, 1, 0.5, 0.5, 0.5, 0.25, rank range 10:
    #   BII-4 (same family): 0 + 1/10 + ln(11186/5601) + 0 + 0.5*88/105 + 0 + 0.25*0.4/2.2
    #                        = 0.1 + 0.69172 + 0.41905 + 0.04545 = 1.25622
    #   C3b (other family):  1 + 0 + ln(5601/5454) + 0 + 0 + 0.5*0.5/4.0 + 0.25*0.7/2.2
    #                        = 1 + 0.02660 + 0.0625 + 0.07955 = 1.16864
    # C3b is closer. Its 20 l/km is sized by 5601 / 5454 = 1.026953: 20.53906 l/km.
    default, strict_family = _family_case()
    result = default.resolve("BII-2b", "VIb", loading_ratio=0.5)
    assert result.selected_vessel_rws_class == "C3b"
    assert result.proxy_distance == pytest.approx(1.16864, abs=1e-5)
    assert dict(result.proxy_distance_terms)["family_mismatch"] == 1.0
    assert result.fuel_rate_l_per_km == pytest.approx(20.53906, abs=1e-5)
    # With a family weight of 3 the same-family BII-4 wins: 30 x 5601 / 11186 = 15.02145.
    other = strict_family.resolve("BII-2b", "VIb", loading_ratio=0.5)
    assert other.selected_vessel_rws_class == "BII-4"
    assert other.fuel_rate_l_per_km == pytest.approx(15.02145, abs=1e-5)


def test_proxy_selection_is_independent_of_input_row_order() -> None:
    observations = load_fuel_observations_csv(FIXTURES / "fuel_observations.csv")
    references = load_vessel_references_csv(FIXTURES / "vessel_references.csv")
    forward = TableFuelConsumptionProvider(observations, references)
    reverse = TableFuelConsumptionProvider(reversed(observations), reversed(references))
    request = ("M3", "Va")
    assert forward.resolve(*request, loading_category=LoadingCategory.LIGHT) == reverse.resolve(
        *request, loading_category=LoadingCategory.LIGHT
    )


def test_source_is_preserved_during_vessel_proxy() -> None:
    result = _provider().resolve("M3", "Va", loading_category=LoadingCategory.LIGHT)
    assert result.selected_vessel_rws_class == "M2"
    assert result.source_row_ids == ("general:M2:Va",)
    assert result.fuel_rate_l_per_km == pytest.approx(12.72727, abs=1e-5)


def test_unknown_vessel_without_reference_fails_actionably() -> None:
    with pytest.raises(FuelCoverageError, match="no vessel reference"):
        _provider().resolve("UNKNOWN", "I", loading_category=LoadingCategory.LIGHT)


def test_duplicate_profile_key_is_rejected() -> None:
    observation = load_fuel_observations_csv(FIXTURES / "fuel_observations.csv")[0]
    duplicate = FuelConsumptionObservation(
        source_row_id="other-row",
        vessel_rws_class=observation.vessel_rws_class,
        waterway_cemt_class=observation.waterway_cemt_class,
        diesel_light_l_per_km=1.0,
        diesel_medium_l_per_km=2.0,
        diesel_heavy_l_per_km=3.0,
        source_dataset="other",
        loading_anchors=observation.loading_anchors,
        loading_source="other",
    )
    with pytest.raises(DuplicateFuelObservationError, match="Duplicate fuel observation"):
        TableFuelConsumptionProvider((observation, duplicate))


@pytest.mark.parametrize(
    ("ratio", "category"),
    [(None, None), (0.5, LoadingCategory.MEDIUM)],
)
def test_exactly_one_loading_selector_is_required(
    ratio: float | None, category: LoadingCategory | None
) -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        _provider().resolve(
            "M1",
            "I",
            loading_ratio=ratio,
            loading_category=category,
        )


def test_loading_ratio_is_clamped_and_recorded() -> None:
    result = _provider().resolve("M1", "I", loading_ratio=1.2)
    assert result.raw_loading_ratio == 1.2
    assert result.applied_loading_ratio == 1.0
    assert result.fuel_rate_l_per_km == 8.0
    assert "clamped" in result.notes[0]


def test_fallback_provider_is_labelled() -> None:
    primary = _provider(policy=FuelResolutionPolicy.STRICT)
    fallback = _provider(policy=FuelResolutionPolicy.AUDITED_PROXY)
    provider = FallbackFuelConsumptionProvider(primary, fallback)
    result = provider.resolve("M1", "0", loading_category=LoadingCategory.LIGHT)
    assert result.method is FuelResolutionMethod.STREAM_FALLBACK
    assert result.confidence is Confidence.FALLBACK


def _provider(
    *, policy: FuelResolutionPolicy = FuelResolutionPolicy.AUDITED_PROXY
) -> TableFuelConsumptionProvider:
    return TableFuelConsumptionProvider(
        load_fuel_observations_csv(FIXTURES / "fuel_observations.csv"),
        load_vessel_references_csv(FIXTURES / "vessel_references.csv"),
        policy=policy,
    )


# Loading positions per row ---------------------------------------------------------------
# Round figures at the STREAM positions: the M8 group at 0.40, 0.65 and 0.80, the M6 group
# at 0.45, 0.75 and 0.90. Every expected value below is worked out by hand in the comment.
LARGE = LoadingAnchors(0.40, 0.65, 0.80)
SMALL = LoadingAnchors(0.45, 0.75, 0.90)
POSITIONED = (
    FuelConsumptionObservation("m8:Va", "M8", "Va", 6.0, 8.0, 9.0, "synthetic", LARGE, "synthetic"),
    FuelConsumptionObservation(
        "m8:VIb", "M8", "VIb", 9.0, 11.0, 12.0, "synthetic", LARGE, "synthetic"
    ),
    FuelConsumptionObservation("m6:IV", "M6", "IV", 5.0, 6.5, 7.0, "synthetic", SMALL, "synthetic"),
)
POSITIONED_REFERENCES = (
    VesselReference("M8", "Va", 2689.0, 11.4, 110.0, 3.5, 1.4),
    VesselReference("M6", "IV", 1497.0, 9.5, 85.0, 2.9, 1.2),
    VesselReference("M7", "IV", 2026.0, 9.5, 105.0, 3.0, 1.2),
)


def _positioned() -> TableFuelConsumptionProvider:
    return TableFuelConsumptionProvider(POSITIONED, POSITIONED_REFERENCES)


def test_ratio_between_two_positions_is_read_on_the_straight_line() -> None:
    # 0.50 lies between 0.40 and 0.65: (0.50 - 0.40) / 0.25 = 0.4, so 6 + 0.4 x (8 - 6) = 6.8.
    low = _positioned().resolve("M8", "Va", loading_ratio=0.50)
    assert low.fuel_rate_l_per_km == pytest.approx(6.8)
    assert (low.lower_loading_category, low.upper_loading_category) == (
        LoadingCategory.LIGHT,
        LoadingCategory.MEDIUM,
    )
    assert low.loading_interpolation_fraction == pytest.approx(0.4)
    assert low.applied_loading_ratio == 0.50
    assert low.method is FuelResolutionMethod.LOADING_INTERPOLATED
    assert low.notes == ()
    # 0.70 lies between 0.65 and 0.80: (0.70 - 0.65) / 0.15 = 1/3, so 8 + 1/3 x (9 - 8).
    high = _positioned().resolve("M8", "Va", loading_ratio=0.70)
    assert high.fuel_rate_l_per_km == pytest.approx(8.0 + 1.0 / 3.0)
    assert high.loading_interpolation_fraction == pytest.approx(1.0 / 3.0)


@pytest.mark.parametrize(
    ("ratio", "rate", "applied"),
    [
        (0.0, 6.0, 0.40),  # an empty trip reads the light figure
        (0.2, 6.0, 0.40),
        (0.95, 9.0, 0.80),
        (1.0, 9.0, 0.80),  # a full trip reads the heavy figure
        (1.2, 9.0, 0.80),
    ],
)
def test_ratio_outside_the_positions_reads_the_nearest_figure(
    ratio: float, rate: float, applied: float
) -> None:
    result = _positioned().resolve("M8", "Va", loading_ratio=ratio)
    assert result.fuel_rate_l_per_km == rate
    assert result.raw_loading_ratio == ratio
    assert result.applied_loading_ratio == applied
    assert result.loading_interpolation_fraction == 0.0
    assert result.method is FuelResolutionMethod.OBSERVED
    assert "outside the loading anchors 0.4 to 0.8" in result.notes[0]
    assert f"clamped to {applied:g}" in result.notes[0]


@pytest.mark.parametrize(
    ("ratio", "rate", "category"),
    [
        (0.40, 6.0, LoadingCategory.LIGHT),
        (0.65, 8.0, LoadingCategory.MEDIUM),
        (0.80, 9.0, LoadingCategory.HEAVY),
    ],
)
def test_ratio_on_a_position_reads_the_figure_itself(
    ratio: float, rate: float, category: LoadingCategory
) -> None:
    result = _positioned().resolve("M8", "Va", loading_ratio=ratio)
    assert result.fuel_rate_l_per_km == rate
    assert result.lower_loading_category is category
    assert result.upper_loading_category is category
    assert result.method is FuelResolutionMethod.OBSERVED
    assert result.notes == ()
    by_name = _positioned().resolve("M8", "Va", loading_category=category)
    assert by_name.fuel_rate_l_per_km == rate
    assert by_name.applied_loading_ratio == ratio
    assert by_name.raw_loading_ratio is None


def test_each_vessel_class_uses_its_own_positions() -> None:
    # The same ratio 0.60 on two classes.
    # M8, positions 0.40 and 0.65: (0.60 - 0.40) / 0.25 = 0.8, so 6 + 0.8 x 2 = 7.6.
    assert _positioned().resolve("M8", "Va", loading_ratio=0.60).fuel_rate_l_per_km == (
        pytest.approx(7.6)
    )
    # M6, positions 0.45 and 0.75: (0.60 - 0.45) / 0.30 = 0.5, so 5 + 0.5 x 1.5 = 5.75.
    assert _positioned().resolve("M6", "IV", loading_ratio=0.60).fuel_rate_l_per_km == (
        pytest.approx(5.75)
    )


def test_a_borrowed_class_brings_its_own_positions() -> None:
    # The M7 has no rows and borrows the M6. Its ratio 0.60 is read at the M6 positions: 5.75.
    # The M7 holds 2,026 t and the M6 1,497 t: 2026 / 1497 = 1.353373, so 5.75 x 1.353373 = 7.78190.
    result = _positioned().resolve("M7", "IV", loading_ratio=0.60)
    assert result.selected_vessel_rws_class == "M6"
    assert result.fuel_rate_l_per_km == pytest.approx(7.78190, abs=1e-5)
    assert result.method is FuelResolutionMethod.VESSEL_PROXY
    assert result.confidence is Confidence.LOW


def test_waterway_interpolation_reads_both_rows_at_their_positions() -> None:
    # Ratio 0.50: Va reads 6.8 (above). VIb reads 9 + 0.4 x (11 - 9) = 9.8.
    # VIa has rank 7, between Va (5) and VIb (8): 6.8 + 2/3 x (9.8 - 6.8) = 8.8.
    result = _positioned().resolve("M8", "VIa", loading_ratio=0.50)
    assert result.fuel_rate_l_per_km == pytest.approx(8.8)
    assert result.method is FuelResolutionMethod.WATERWAY_INTERPOLATED
    assert result.waterway_interpolation_fraction == pytest.approx(2.0 / 3.0)
    assert result.loading_interpolation_fraction == pytest.approx(0.4)


def test_positions_do_not_depend_on_input_row_order() -> None:
    forward = TableFuelConsumptionProvider(POSITIONED, POSITIONED_REFERENCES)
    backward = TableFuelConsumptionProvider(
        tuple(reversed(POSITIONED)), tuple(reversed(POSITIONED_REFERENCES))
    )
    for vessel, waterway, ratio in (("M8", "VIa", 0.5), ("M7", "IV", 0.6), ("M8", "IV", 0.0)):
        assert forward.resolve(vessel, waterway, loading_ratio=ratio) == backward.resolve(
            vessel, waterway, loading_ratio=ratio
        )


def test_rows_of_one_class_must_share_their_positions() -> None:
    from dataclasses import replace

    other = replace(POSITIONED[1], loading_anchors=SMALL)
    with pytest.raises(ValidationError, match="different loading anchors"):
        TableFuelConsumptionProvider((POSITIONED[0], other))


def test_cached_edge_rates_equal_single_lookups() -> None:
    provider = _positioned()
    rates = FuelRates(provider)
    classes = ("Va", "VIa", "VIb", "IV", "Va")
    for ratio in (0.0, 0.5, 0.73, 1.0):
        batch = rates.for_edges("M8", classes, ratio)
        single = tuple(provider.resolve("M8", cemt, loading_ratio=ratio) for cemt in classes)
        assert batch == single


def test_a_borrowed_rate_is_sized_by_the_capacity_ratio() -> None:
    # The stand-in holds 100 t and reads 8 l/km. A ship of 400 t borrows it:
    # 400 / 100 = 4, so 32 l/km. A ship of 25 t: 25 / 100 = 0.25, so 2 l/km.
    row = FuelConsumptionObservation(
        "s:I", "M1", "I", 6.0, 8.0, 9.0, "synthetic", LARGE, "synthetic"
    )
    references = (
        VesselReference("M1", "I", 100.0, 5.0, 40.0, 2.0, 1.0),
        VesselReference("M2", "I", 400.0, 5.0, 40.0, 2.0, 1.0),
        VesselReference("M3", "I", 25.0, 5.0, 40.0, 2.0, 1.0),
    )
    provider = TableFuelConsumptionProvider((row,), references)
    bigger = provider.resolve("M2", "I", loading_ratio=0.65)
    smaller = provider.resolve("M3", "I", loading_ratio=0.65)
    own = provider.resolve("M1", "I", loading_ratio=0.65)
    assert (bigger.fuel_rate_l_per_km, bigger.proxy_capacity_scale) == (32.0, 4.0)
    assert (smaller.fuel_rate_l_per_km, smaller.proxy_capacity_scale) == (2.0, 0.25)
    assert (own.fuel_rate_l_per_km, own.proxy_capacity_scale) == (8.0, None)
    assert "times 4 for the difference in capacity" in bigger.notes[-1]
    # Exponent 0 switches the scaling off. Exponent 0.5 takes the square root of the ratio.
    unscaled = TableFuelConsumptionProvider(
        (row,), references, proxy_weights=FuelProxyWeights(capacity_scaling_exponent=0.0)
    )
    root = TableFuelConsumptionProvider(
        (row,), references, proxy_weights=FuelProxyWeights(capacity_scaling_exponent=0.5)
    )
    assert unscaled.resolve("M2", "I", loading_ratio=0.65).fuel_rate_l_per_km == 8.0
    assert root.resolve("M2", "I", loading_ratio=0.65).fuel_rate_l_per_km == 16.0


@pytest.mark.parametrize("exponent", [-0.1, 1.1, float("nan"), float("inf")])
def test_capacity_scaling_exponent_must_lie_between_zero_and_one(exponent: float) -> None:
    with pytest.raises(ValidationError, match="capacity_scaling_exponent"):
        FuelProxyWeights(capacity_scaling_exponent=exponent)
