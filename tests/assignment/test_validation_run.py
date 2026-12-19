"""The validation module on the outputs of the synthetic run, with made-up waypoints.

Routed trips a, b, c and h sail A-B-D by cost. Waypoints: a was seen on A-B and B-D (both on
its route), b on A-B and on A-C (one on, one off), h on A-C and C-D (none on its route).
"""

from __future__ import annotations

from pathlib import Path

import matplotlib
import pandas as pd
import pytest

from iww_route_assignment import NavigabilityPenalties, ValidationError, run_assignment
from iww_route_assignment.validation import (
    compare_edge_flows,
    compare_period,
    counting_points,
    example_trips,
    load_network_edges,
    load_run,
    load_waypoints,
    penalty_rows,
    plots,
    write_comparison_map,
)

from .conftest import WorkflowFiles, workflow_config, workflow_paths

matplotlib.use("Agg")

SEEN = [
    ("a", "01Mar2026:08:10:00", "A", "B", "P1", 52.02, 5.05),
    ("a", "01Mar2026:09:10:00", "D", "B", "P2", 52.03, 5.15),  # nodes in the other order
    ("b", "10Mar2026:09:40:00", "A", "B", "P1", 52.02, 5.05),
    ("b", "10Mar2026:10:40:00", "A", "C", "P3", 51.98, 5.05),
    ("h", "27Feb2026:23:59:00", "A", "C", "P3", 51.98, 5.05),
    ("h", "28Feb2026:01:00:00", "C", "D", "P4", 51.98, 5.15),
    ("h", "28Feb2026:02:00:00", "X", "Y", "P5", 51.90, 5.30),  # a section outside the network
    (None, "28Feb2026:02:00:00", "A", "B", "P1", 52.02, 5.05),  # no trip id: dropped
]


@pytest.fixture
def case(tmp_path: Path, workflow_files: WorkflowFiles):
    config = workflow_config(penalties=NavigabilityPenalties(draught_h=0.1))
    run_assignment(workflow_paths(workflow_files), config, tmp_path / "out", write_map=False)
    columns = [
        "Pseudo_ReisID",
        "v05_06_Begindt_evenement",
        "source",
        "target",
        "OBJECT ID",
        "Latitude",
        "Longitude",
    ]
    frame = pd.DataFrame(SEEN, columns=columns)
    frame["naam"] = "Point " + frame["OBJECT ID"]
    frame["type"] = "BLOK"
    file = tmp_path / "waypoints.parquet"
    frame.to_parquet(file)
    network = load_network_edges(workflow_files.graph, workflow_files.structures)
    return load_run(tmp_path / "out", "run"), load_waypoints(file, network), network


def test_run_and_waypoints_are_loaded_on_the_full_network(case) -> None:
    run, waypoints, network = case
    assert network["arc_id"].tolist() == ["A|B", "A|C", "B|D", "C|D"]  # also the unused ones
    assert sorted(run.voyages.index) == ["a", "b", "c", "d", "g", "h"]  # ids without prefix
    assert sorted(run.assigned["trip"].unique()) == ["a", "b", "c", "h"]
    assert not run.with_locks and run.tables == {}
    assert run.edge_flows().to_dict() == {0: 4, 2: 4}
    assert run.edge_flows(pd.Index(["a"])).to_dict() == {0: 1, 2: 1}
    assert len(waypoints) == 7  # the row without a trip id is dropped
    edge = dict(zip(waypoints["object_id"], waypoints["edge_index"], strict=False))
    assert (edge["P1"], edge["P2"], edge["P3"], edge["P4"]) == (0, 2, 1, 3)
    assert pd.isna(edge["P5"])
    assert waypoints["time"].iloc[0] == pd.Timestamp("2026-03-01 08:10")
    points = counting_points(waypoints).set_index("object_id")
    assert points.loc["P1", "trips"] == 2 and points.loc["P3", "name"] == "Point P3"
    with pytest.raises(ValidationError, match="No run outputs"):
        load_run(run.folder / "missing", "x")


def test_scores_of_the_case(case) -> None:
    run, waypoints, _ = case
    result = compare_period(waypoints, run.assigned)
    assert sorted(result.matched) == ["a", "b", "h"]
    # a: 2 hits. b: 1 hit, 1 missed (A-C), 1 extra (B-D). h: 2 missed, 2 extra.
    scores = result.trips[["hit", "missed", "extra"]]
    assert scores.loc["a"].tolist() == [2, 0, 0]
    assert scores.loc["b"].tolist() == [1, 1, 1]
    assert scores.loc["h"].tolist() == [0, 2, 2]
    assert result.edges["observed"].tolist() == [2, 2, 1, 1]  # A-B, A-C, B-D, C-D
    assert result.edges["assigned"].tolist() == [3, 0, 3, 0]


def test_penalty_rows_examples_map_and_figures(case, tmp_path: Path) -> None:
    run, waypoints, network = case
    result = compare_period(waypoints, run.assigned)
    # Loaded trips a, c and h meet the 2.0 m lock sill on B-D with 2.2 m: 0.1 h each.
    rows = penalty_rows(run, {"a": "NLAAA to NLDDD"}, per_section=2)
    assert list(rows) == [2] and rows[2]["n"] == 3 and len(rows[2]["rows"]) == 2
    first = rows[2]["rows"][0]
    assert (first["cls"], first["load"], first["kind"], first["h"]) == (
        "M1",
        "loaded",
        "draught",
        0.0,
    )
    assert {r["od"] for r in rows[2]["rows"]} <= {"NLAAA to NLDDD", ""}
    trips = example_trips(result, run, waypoints, minimum_edges=2)
    by_id = {t["id"]: t for t in trips}
    assert by_id["a"]["group"] == "perfect match" and by_id["a"]["e"] == [0, 2]
    assert by_id["b"]["group"] == "partial match"
    assert by_id["h"]["group"] == "poor match with penalties"
    assert [w[2] for w in by_id["h"]["w"]] == ["missed", "missed", "outside"]
    chosen = example_trips(result, run, waypoints, selected={"mine": ["h", "a", "nobody"]})
    assert [(t["group"], t["id"]) for t in chosen] == [("mine", "h"), ("mine", "a")]
    assert chosen[1]["e"] == by_id["a"]["e"]
    flows = compare_edge_flows(
        result.edges["observed"],
        result.edges["assigned"],
        network,
        "observed",
        "run",
        sections=result.edges.index,
    )
    target = write_comparison_map(
        flows,
        network,
        tmp_path / "map.html",
        title="Case",
        points=counting_points(waypoints),
        penalties=rows,
        trips=trips,
    )
    assert target.stat().st_size > 5000

    figures = [
        plots.plot_scatter_and_histogram("case", result, minimum=1),
        plots.plot_largest_differences("case", result, network, n=2),
        plots.plot_score_distributions({"case": result}),
        plots.plot_trip("b", by_id["b"]["e"], waypoints, network, "b", planned=[1, 3]),
        plots.plot_trip(
            "a",
            by_id["a"]["e"],
            waypoints,
            network,
            "a",
            locks=pd.DataFrame({"edge_index": [0], "wait_min": [12.0]}),
        ),
    ]
    assert all(len(figure.axes) >= 1 for figure in figures)
