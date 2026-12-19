"""The independent output audit on the synthetic run: clean as written, loud when changed.

The audit must pass on an untouched run and must fail on the right check when one output
value is changed. The second part shows that a passed audit means something.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pandas as pd
import pytest

import iww_route_assignment.io.output_audit as output_audit
from iww_route_assignment import (
    AssignmentRun,
    NavigabilityPenalties,
    ValidationError,
    run_assignment,
)
from iww_route_assignment.io import audit_assignment_outputs, audit_failures, explain_trip

from .conftest import WorkflowFiles, workflow_config, workflow_paths

TRIP_A = "ivs_trips_test:2026:a"


def _audit(files: WorkflowFiles, folder: Path) -> pd.DataFrame:
    return audit_assignment_outputs(
        files.trips, files.graph, files.reference, folder, files.structures
    )


def _failed(checks: pd.DataFrame) -> str:
    return audit_failures(checks).to_string()


@pytest.fixture
def run(tmp_path: Path, workflow_files: WorkflowFiles) -> AssignmentRun:
    return run_assignment(workflow_paths(workflow_files), workflow_config(), tmp_path / "out")


def test_audit_module_shares_no_code_with_what_it_checks() -> None:
    tree = ast.parse(Path(output_audit.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            imported.add(node.module)
        elif isinstance(node, ast.ImportFrom | ast.Import):
            names = (
                [node.module] if isinstance(node, ast.ImportFrom) else [a.name for a in node.names]
            )
            assert not any(str(name).startswith("iww_route_assignment") for name in names)
    # Only the exception type comes from the package.
    assert imported == {"exceptions"}


@pytest.mark.parametrize("metric", ["travel_cost_eur", "travel_time"])
def test_untouched_run_passes_every_check(
    tmp_path: Path, workflow_files: WorkflowFiles, metric: str
) -> None:
    folder = tmp_path / metric
    run_assignment(workflow_paths(workflow_files), workflow_config(metric), folder)
    checks = _audit(workflow_files, folder)
    assert checks["passed"].all(), _failed(checks)
    assert tuple(checks.columns) == output_audit.CHECK_COLUMNS
    assert checks["check_id"].is_unique
    # Every sailed-section column and every trip result column has a check of its own.
    edge_checked = set(checks.loc[checks["table"] == "voyage_edges", "column"])
    assert set(output_audit.EDGE_RULES) <= edge_checked
    trip_checked = set(checks.loc[checks["table"] == "voyages", "column"])
    assert set(output_audit.VOYAGE_RESULT_COLUMNS) <= trip_checked
    # Four routed trips, eight sailed sections, all searched again.
    assert checks.set_index("check_id").loc["G07", "rows_tested"] == 4
    assert checks.set_index("check_id").loc["C11", "rows_tested"] == 8


def _change(file: Path, column: str, row: int, factor: float) -> None:
    table = pd.read_parquet(file)
    table.loc[row, column] = table.loc[row, column] * factor
    table.to_parquet(file, index=False)


@pytest.mark.parametrize(
    ("table", "column", "expected_check"),
    [
        ("voyage_edges", "fuel_rate_l_per_km", "C27"),
        ("voyage_edges", "distance_km", "C07"),
        ("voyage_edges", "time_cost_eur", "C22"),
        ("voyage_edges", "choice_cost_eur", "C25"),
        ("voyages", "fixed_cost_eur", "E10"),
        ("voyages", "reported_total_cost_eur", "E11"),
        ("voyages", "route_weight", "G07"),
        ("voyages", "cargo_t", "B12"),
        ("voyages", "origin_snap_m", "B17"),
    ],
)
def test_one_changed_value_fails_the_check_of_its_column(
    run: AssignmentRun,
    workflow_files: WorkflowFiles,
    table: str,
    column: str,
    expected_check: str,
) -> None:
    folder = run.output_files["trips"].parent
    _change(folder / f"{table}.parquet", column, 0, 1.01)
    checks = _audit(workflow_files, folder).set_index("check_id")
    failed = checks.loc[expected_check]
    assert failed["column"] == column
    assert failed["rows_failed"] == 1
    assert failed["largest_deviation"] > 0
    assert TRIP_A in failed["worst_example"]


def test_a_detour_fails_the_route_checks(run: AssignmentRun, workflow_files: WorkflowFiles) -> None:
    # Send trip a over A-C-D, with every value of those sections as trip h has them.
    folder = run.output_files["trips"].parent
    edges = pd.read_parquet(folder / "voyage_edges.parquet")
    by_time = run_assignment(workflow_paths(workflow_files), workflow_config("travel_time"))
    detour = by_time.result.trip_edges[by_time.result.trip_edges["trip_id"] == TRIP_A]
    assert detour["arc_id"].tolist() == ["A|C", "C|D"]
    rest = edges[edges["trip_id"] != TRIP_A]
    pd.concat([detour[edges.columns], rest], ignore_index=True).to_parquet(
        folder / "voyage_edges.parquet", index=False
    )
    checks = _audit(workflow_files, folder).set_index("check_id")
    # The route is connected and every section value is right, but it is not the cheapest.
    assert checks.loc[["G03", "G04", "G05", "G06"], "passed"].all()
    assert checks.loc["G08", "rows_failed"] == 1
    assert TRIP_A in checks.loc["G08", "worst_example"]
    assert not checks.loc["E02", "passed"]  # the trip distance no longer matches its sections


def test_a_changed_input_file_is_seen(run: AssignmentRun, workflow_files: WorkflowFiles) -> None:
    # The audit reads the inputs itself. A cost table that differs from the one the run read
    # makes the cost columns fail.
    rates = workflow_files.reference / "cost_rates.csv"
    rates.write_text(
        rates.read_text(encoding="utf-8").replace(",10,7,2,10,", ",10,7,2,11,"), "utf-8"
    )
    checks = _audit(workflow_files, run.output_files["trips"].parent).set_index("check_id")
    assert not checks.loc["C21", "passed"]  # distance_cost_eur
    assert checks.loc["C20", "passed"]  # reported_time_h does not depend on it


def test_audit_needs_the_recorded_settings(
    run: AssignmentRun, workflow_files: WorkflowFiles
) -> None:
    folder = run.output_files["trips"].parent
    record = json.loads((folder / "run_metadata.json").read_text(encoding="utf-8"))
    del record["fuel_proxy_weights"]
    (folder / "run_metadata.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValidationError, match="fuel_proxy_weights"):
        _audit(workflow_files, folder)
    (folder / "run_metadata.json").unlink()
    with pytest.raises(ValidationError, match="run_metadata.json"):
        _audit(workflow_files, folder)


def test_explain_trip_lists_expected_beside_output(
    run: AssignmentRun, workflow_files: WorkflowFiles
) -> None:
    folder = run.output_files["trips"].parent
    tables = explain_trip(
        workflow_files.trips,
        workflow_files.graph,
        workflow_files.reference,
        folder,
        TRIP_A,
        workflow_files.structures,
    )
    sections = tables["sections"]
    assert sections["arc_id"].tolist() == ["A|B", "B|D"]
    # Trip a: M1, 175 t of 350 t, so 6 l/km. Hourly rate 30 EUR/h. B-D has one lock of 0.5 h.
    assert sections["fuel_rate_l_per_km__expected"].tolist() == [6.0, 6.0]
    assert sections["hourly_rate_eur_per_h"].tolist() == [30.0, 30.0]
    assert sections["reported_time_h__expected"].tolist() == [1.0, 1.5]
    assert sections["fuel_l__expected"].tolist() == pytest.approx([60.0, 63.0])
    assert sections["reported_cost_eur__expected"].tolist() == pytest.approx([250.0, 271.0])
    assert (sections["reported_cost_eur__output"] == sections["reported_cost_eur__expected"]).all()
    assert "general:M1:I: 4, 6, 8 l/km at 0, 0.5, 1" in sections["fuel_rows_read"].iloc[0]
    assert "draught at NLLOCK1 (lock), limit 2 m, 0 h" in sections["limits_not_met"].iloc[1]
    trip = tables["trip"].set_index(["part", "field"])["value"]
    assert trip[("source row", "Lading")] == "175"
    assert trip[("output", "reported_total_cost_eur")] == pytest.approx(1410.0)
    assert trip[("derived", "hourly_rate_eur_per_h")] == 30.0
    with pytest.raises(ValidationError, match="No trip"):
        explain_trip(
            workflow_files.trips, workflow_files.graph, workflow_files.reference, folder, "none"
        )


def test_penalty_tables_are_checked_and_a_changed_penalty_fails(
    tmp_path: Path, workflow_files: WorkflowFiles
) -> None:
    folder = tmp_path / "penalties"
    config = workflow_config(penalties=NavigabilityPenalties(draught_h=0.1))
    run_assignment(workflow_paths(workflow_files), config, folder, write_map=False)
    checks = _audit(workflow_files, folder).set_index("check_id")
    assert checks["passed"].all(), _failed(checks.reset_index())
    penalty = checks[checks["table"] == "voyage_penalties"]
    summary = checks[checks["table"] == "penalised_voyages"]
    assert penalty.set_index("column").loc["penalty_h", "rows_tested"] == 3
    assert summary.set_index("column").loc["penalty_cost_eur", "rows_tested"] == 3
    _change(folder / "voyage_penalties.parquet", "penalty_h", 0, 2.0)
    changed = _audit(workflow_files, folder)
    failed = audit_failures(changed)
    assert set(failed["column"]) == {"penalty_h"}
    assert TRIP_A in failed["worst_example"].iloc[0]


def test_audit_stops_cleanly_on_output_it_cannot_check(
    run: AssignmentRun, workflow_files: WorkflowFiles
) -> None:
    folder = run.output_files["trips"].parent
    # Output of an older version, without the weir penalty column.
    edges = pd.read_parquet(folder / "voyage_edges.parquet")
    edges.drop(columns="penalty_weir_h").to_parquet(folder / "voyage_edges.parquet", index=False)
    checks = _audit(workflow_files, folder).set_index("check_id")
    assert not checks.loc["A02", "passed"] and "C07" not in checks.index
    # A run with the lock simulation is refused as a whole.
    summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    (folder / "summary.json").write_text(json.dumps(summary | {"simulation": {}}), "utf-8")
    refused = _audit(workflow_files, folder)
    assert refused["check_id"].tolist() == ["A00"] and not refused["passed"].any()
