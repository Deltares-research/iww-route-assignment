"""The written output tables: every column name, its order, its kind and where it may be empty.

The column lists are written out here and not imported from the package, so a renamed, moved,
added or dropped column fails this test until the list and ``docs/assignment.md`` are updated.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
import pytest

from iww_route_assignment import AssignmentRun, NavigabilityPenalties, run_assignment

from .conftest import WorkflowFiles, workflow_config, workflow_paths

PENALTIES = (
    "penalty_beam_h",
    "penalty_length_h",
    "penalty_draught_h",
    "penalty_air_draught_h",
    "penalty_undetermined_h",
    "penalty_cemt_h",
    "penalty_sea_h",
    "penalty_weir_h",
)
# Filled by trip preparation, for every trip.
VOYAGE_INPUT_COLUMNS = (
    "voyage_index",
    "trip_id",
    "departure_time",
    "source_vessel_class",
    "vessel_rws_class",
    "appearance",
    "appearance_source",
    "is_loaded",
    "cargo_t",
    "capacity_t",
    "loading_ratio",
    "loading_ratio_source",
    "status",
    "detail",
    "origin_node",
    "origin_node_id",
    "origin_snap_m",
    "origin_node_distance_m",
    "destination_node",
    "destination_node_id",
    "destination_snap_m",
    "destination_node_distance_m",
    "routing_loading_ratio",
    "route_metric",
)
# Filled for a routed trip only.
VOYAGE_RESULT_COLUMNS = (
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
VOYAGE_COLUMNS = VOYAGE_INPUT_COLUMNS + VOYAGE_RESULT_COLUMNS
EDGE_COLUMNS = (
    "voyage_index",
    "trip_id",
    "seq",
    "edge_index",
    "arc_id",
    "from_node",
    "to_node",
    "distance_km",
    "speed_km_per_h",
    "lock_count",
    "lock_time_h",
    *PENALTIES,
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
    "fuel_requested_waterway_cemt_class",
    "fuel_selected_vessel_rws_class",
    "fuel_selected_waterway_cemt_class",
    "fuel_source_row_ids",
    "fuel_proxy_capacity_scale",
    "vessel_rws_class",
    "cargo_t",
    "is_loaded",
)
INTENSITY_COLUMNS = (
    "edge_index",
    "arc_id",
    "section_code",
    "name",
    "cemt_class",
    "length_km",
    "lock_count",
    "geometry",
    "trip_count",
    "trip_count_empty",
    "cargo_t",
    *PENALTIES,
    "penalty_total_h",
    "reported_time_h",
    "distance_cost_eur",
    "time_cost_eur",
    "fuel_cost_eur",
    "reported_cost_eur",
    "choice_cost_eur",
    "fuel_l",
)
PENALISED_COLUMNS = (
    "edge_index",
    "penalty_type",
    "structure_id",
    "structure_type",
    "limit_m",
    "penalty_h",
    "source",
    "trips",
    "cargo_t",
    "vessel_classes",
    "arc_id",
    "section_code",
    "name",
    "geometry",
)
REJECTION_COLUMNS = ("source_row_id", "reason", "detail")
SUMMARY_KEYS = {
    "trips",
    "status_counts",
    "route_metric",
    "network_edges",
    "network_nodes",
    "network_components",
    "restriction_arcs",
    "missing_vessel_classes",
    "missing_cost_rates",
    "trip_rejections",
    "excluded_duplicate_rows",
    "metadata",
}
RUN_METADATA_KEYS = {
    "generated_at",
    "source_revision",
    "python",
    "platform",
    "input_files",
    "input_sha256",
    "config",
    "fuel_proxy_weights",
    "network_report",
    "summary",
}
TEXT_COLUMNS = {
    "trip_id",
    "departure_time",
    "source_vessel_class",
    "vessel_rws_class",
    "appearance",
    "appearance_source",
    "loading_ratio_source",
    "status",
    "detail",
    "origin_node_id",
    "destination_node_id",
    "route_metric",
    "fuel_lowest_confidence",
    "cost_rate_source",
    "arc_id",
    "from_node",
    "to_node",
    "fuel_method",
    "fuel_confidence",
    "fuel_requested_waterway_cemt_class",
    "fuel_selected_vessel_rws_class",
    "fuel_selected_waterway_cemt_class",
    "fuel_source_row_ids",
    "section_code",
    "name",
    "cemt_class",
    "penalty_type",
    "structure_id",
    "structure_type",
    "source",
    "vessel_classes",
    "geometry",
}
ENUMERATIONS = {
    "status": {"success", "no_path", "snap_fail", "vessel_fail", "cost_fail"},
    "route_metric": {"travel_cost_eur", "travel_time"},
    "fuel_method": {
        "observed",
        "loading_interpolated",
        "waterway_interpolated",
        "waterway_proxy",
        "vessel_proxy",
    },
    "fuel_confidence": {"high", "medium", "low", "fallback"},
    "fuel_lowest_confidence": {"high", "medium", "low", "fallback", ""},
    "penalty_type": {
        "beam",
        "length",
        "draught",
        "air_draught",
        "undetermined",
        "cemt",
        "sea",
        "weir",
    },
}


@pytest.fixture
def run(tmp_path: Path, workflow_files: WorkflowFiles) -> AssignmentRun:
    return run_assignment(workflow_paths(workflow_files), workflow_config(), tmp_path / "out")


def _check_kinds(table: pd.DataFrame) -> None:
    for name in table.columns:
        numeric = pd.api.types.is_numeric_dtype(table[name]) or pd.api.types.is_bool_dtype(
            table[name]
        )
        assert numeric != (name in TEXT_COLUMNS), f"{name} has dtype {table[name].dtype}"
    for name, allowed in ENUMERATIONS.items():
        if name in table.columns:
            assert set(table[name].dropna()) <= allowed, name


def test_written_tables_have_exactly_the_documented_columns(run: AssignmentRun) -> None:
    files = run.output_files
    tables = {
        "trips": (pd.read_parquet(files["trips"]), VOYAGE_COLUMNS),
        "trip_edges": (pd.read_parquet(files["trip_edges"]), EDGE_COLUMNS),
        "intensity": (gpd.read_parquet(files["intensity"]), INTENSITY_COLUMNS),
        "penalised": (gpd.read_file(files["gpkg"], layer="penalised_edges"), PENALISED_COLUMNS),
        "rejections": (pd.read_csv(files["rejections"]), REJECTION_COLUMNS),
    }
    for name, (table, expected) in tables.items():
        assert tuple(table.columns) == expected, name
        assert len(table) > 0, name
        if name != "rejections":
            _check_kinds(table)
    # The tables in memory are the tables on file.
    assert tuple(run.result.trips.columns) == VOYAGE_COLUMNS
    assert tuple(run.result.trip_edges.columns) == EDGE_COLUMNS
    assert tuple(run.result.intensity.columns) == INTENSITY_COLUMNS
    assert tuple(run.result.penalised.columns) == PENALISED_COLUMNS
    layer = gpd.read_file(files["gpkg"], layer="intensity")
    assert tuple(layer.columns) == (*(c for c in INTENSITY_COLUMNS if c != "geometry"), "geometry")

    assert set(json.loads(files["summary"].read_text(encoding="utf-8"))) == SUMMARY_KEYS
    assert set(json.loads(files["run_metadata"].read_text(encoding="utf-8"))) == RUN_METADATA_KEYS


def test_result_columns_are_filled_for_routed_trips_and_empty_otherwise(
    run: AssignmentRun,
) -> None:
    trips = pd.read_parquet(run.output_files["trips"])
    routed = trips["status"] == "success"
    assert routed.sum() == 4 and (~routed).sum() == 2
    assert not trips.loc[routed].isna().any().any()
    assert trips.loc[~routed, list(VOYAGE_RESULT_COLUMNS)].isna().all().all()
    # Every trip, routed or not, says which metric the run used and why it failed.
    assert trips["route_metric"].eq("travel_cost_eur").all()
    assert trips.loc[routed, "detail"].eq("").all()
    assert trips.loc[~routed, "detail"].str.len().gt(0).all()

    edges = pd.read_parquet(run.output_files["trip_edges"])
    # Only the capacity scale may be empty: it exists for a borrowed fuel rate alone.
    borrowed = edges["fuel_method"] == "vessel_proxy"
    assert edges["fuel_proxy_capacity_scale"].notna().eq(borrowed).all()
    assert not edges.drop(columns="fuel_proxy_capacity_scale").isna().any().any()
    assert set(edges["voyage_index"]) == set(trips.loc[routed, "voyage_index"])
    intensity = gpd.read_parquet(run.output_files["intensity"])
    assert not intensity.isna().any().any()


def test_fuel_audit_names_the_source_row_of_an_observed_rate(run: AssignmentRun) -> None:
    edges = run.result.trip_edges
    # M1 has its own row for class I, so nothing is borrowed.
    assert set(edges["fuel_selected_vessel_rws_class"]) == {"M1"}
    assert set(edges["fuel_requested_waterway_cemt_class"]) == {"I"}
    assert set(edges["fuel_selected_waterway_cemt_class"]) == {"I"}
    fuel_rows = pd.read_csv(Path(__file__).parents[1] / "fixtures" / "fuel_observations.csv")
    row = fuel_rows[
        (fuel_rows["vessel_rws_class"] == "M1") & (fuel_rows["waterway_cemt_class"] == "I")
    ]
    assert set(edges["fuel_source_row_ids"]) == {json.dumps([row["source_row_id"].iloc[0]])}
    assert edges["fuel_proxy_capacity_scale"].isna().all()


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
    *PENALTIES,
    "penalty_total_h",
    "sections_with_penalty_hours",
    "reported_total_cost_eur",
    "penalty_cost_eur",
    "choice_total_cost_eur",
    "limits_with_penalty",
)


def test_penalty_tables_list_each_unmet_limit_and_each_penalised_trip(
    tmp_path: Path, workflow_files: WorkflowFiles
) -> None:
    # The lock sill on B-D is 2.0 m deep. The loaded trips a, c and h draw 2.2 m and keep
    # A-B-D: 0.1 h each is too little to change the route. Empty trip b draws 1.0 m.
    config = workflow_config(penalties=NavigabilityPenalties(draught_h=0.1))
    run = run_assignment(workflow_paths(workflow_files), config, tmp_path / "out", write_map=False)
    penalties = pd.read_parquet(run.output_files["trip_penalties"])
    assert tuple(penalties.columns) == TRIP_PENALTY_COLUMNS
    assert [str(t).rsplit(":", 1)[-1] for t in penalties["trip_id"]] == ["a", "c", "h"]
    first = penalties.iloc[0]
    assert (first["seq"], first["arc_id"], first["section_code"]) == (1, "B|D", "NL02")
    assert (first["penalty_type"], first["structure_id"], first["structure_type"]) == (
        "draught",
        "NLLOCK1",
        "lock",
    )
    assert (first["required_m"], first["limit_m"], first["penalty_h"]) == pytest.approx(
        (2.2, 2.0, 0.1)
    )
    assert bool(first["is_loaded"]) and first["vessel_rws_class"] == "M1"

    table = pd.read_csv(run.output_files["penalised_trips"])
    assert tuple(table.columns) == PENALISED_TRIP_COLUMNS
    assert [str(t).rsplit(":", 1)[-1] for t in table["trip_id"]] == ["a", "c", "h"]
    a = table.iloc[0]
    assert (a["penalty_draught_h"], a["penalty_total_h"], a["penalty_beam_h"]) == pytest.approx(
        (0.1, 0.1, 0.0)
    )
    assert a["sections_with_penalty_hours"] == 1
    # Trip a without penalties: 1410 EUR. 0.1 h at 30 EUR/h adds 3 EUR.
    assert a["reported_total_cost_eur"] == pytest.approx(1410.0)
    assert a["penalty_cost_eur"] == pytest.approx(3.0)
    assert a["choice_total_cost_eur"] == pytest.approx(1413.0)
    assert a["limits_with_penalty"] == "draught NLLOCK1 2 m"


def test_penalty_tables_without_penalty_hours(run: AssignmentRun) -> None:
    # By default the draught limit costs 0 h: the limit is listed, no trip has penalty hours.
    penalties = pd.read_parquet(run.output_files["trip_penalties"])
    assert set(penalties["penalty_type"]) == {"draught"}
    assert penalties["penalty_h"].eq(0).all()
    table = pd.read_csv(run.output_files["penalised_trips"])
    assert tuple(table.columns) == PENALISED_TRIP_COLUMNS and table.empty
