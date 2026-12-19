"""Scores, metrics, flow comparison and the comparison map, on numbers worked out by hand.

Three counted sections 1, 2 and 3. Trip x was seen on 1 and 2 and is assigned to 1 and 3:
one hit, one missed, one extra. Trip y was seen on 1 and is assigned to 1: one hit.
Trip z was seen on 2 only and has no route, so it is not compared.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely import LineString

from iww_route_assignment.validation import (
    bootstrap_difference,
    compare_edge_flows,
    compare_period,
    comparison_map_data,
    edge_metrics,
    period_change,
    reroute_effect,
    summarise,
    symmetric_difference_percent,
    trip_key,
    trip_summary,
    undirected_key,
    write_comparison_map,
)
from iww_route_assignment.validation.maps import TEMPLATE_FILE


def _waypoints() -> pd.DataFrame:
    rows = [
        ("x", "2026-03-01 08:00", 1),
        ("x", "2026-03-01 09:00", 2),
        ("y", "2026-03-02 08:00", 1),
        ("z", "2026-03-03 08:00", 2),
        ("x", "2026-03-01 10:00", None),  # a counting point outside the network
        ("y", "2026-03-02 09:00", 3),  # makes section 3 a counted section; y is not assigned there
    ]
    frame = pd.DataFrame(rows, columns=["trip", "time", "edge_index"])
    frame["time"] = pd.to_datetime(frame["time"])
    frame["edge_index"] = frame["edge_index"].astype("Int64")
    return frame


def _assigned() -> pd.DataFrame:
    return pd.DataFrame(
        {"trip": ["x", "x", "x", "y"], "seq": [0, 1, 2, 0], "edge_index": [1, 3, 9, 1]}
    )


def _network() -> gpd.GeoDataFrame:
    index = [1, 2, 3, 9]
    return gpd.GeoDataFrame(
        {
            "edge_index": index,
            "arc_id": [f"N{i}|N{i + 1}" for i in index],
            "name": ["One", "Two", "Three", "Nine"],
            "section_code": ["S1", "S2", "S3", "S9"],
        },
        geometry=[LineString([(5 + i / 100, 52), (5 + (i + 1) / 100, 52)]) for i in index],
        index=pd.Index(index, name="edge_index"),
        crs="EPSG:4326",
    )


def test_keys_ignore_prefix_and_direction() -> None:
    ids = pd.Series(["ivs:2026:abc", "ivs_trips_extended_2026:2026:abc"])
    assert trip_key(ids).tolist() == ["abc", "abc"]
    keys = undirected_key(pd.Series(["B", "A"]), pd.Series(["A", "B"]))
    assert keys.tolist() == ["A|B", "A|B"]


def test_pairs_are_hit_missed_or_extra_on_counted_sections_only() -> None:
    result = compare_period(_waypoints(), _assigned())
    assert sorted(result.observed_trips) == ["x", "y", "z"]
    assert sorted(result.matched) == ["x", "y"]  # z has no route
    # Section 9 has no counting point, so x being assigned there is not an extra.
    assert result.edges.index.tolist() == [1, 2, 3]
    assert result.edges["observed"].tolist() == [2, 1, 1]
    assert result.edges["assigned"].tolist() == [2, 0, 1]
    assert result.edges[["hit", "missed", "extra"]].to_numpy().tolist() == [
        [2, 0, 0],
        [0, 1, 0],
        [0, 1, 1],
    ]
    x, y = result.trips.loc["x"], result.trips.loc["y"]
    # x: 1 hit, 1 missed, 1 extra: recall 1/2, precision 1/2, F1 = 2 / (2 + 1 + 1).
    assert (x["recall"], x["precision"], x["f1"]) == pytest.approx((0.5, 0.5, 0.5))
    # y: 1 hit, 1 missed (section 3): recall 1/2, precision 1, F1 = 2 / 3.
    assert (y["recall"], y["precision"], y["f1"]) == pytest.approx((0.5, 1.0, 2 / 3))


def test_period_is_taken_from_the_first_waypoint() -> None:
    start, end = pd.Timestamp("2026-03-02"), pd.Timestamp("2026-03-03")
    result = compare_period(_waypoints(), _assigned(), start, end)
    assert list(result.observed_trips) == ["y"]  # x starts the day before, z on the end day
    assert list(result.matched) == ["y"]


def test_edge_metrics_by_hand() -> None:
    # Observed 100, 50, 0 and modelled 80, 60, 10. Differences 20, 10, 10.
    metrics = edge_metrics([100, 50, 0], [80, 60, 10], minimum=20)
    assert metrics["mae"] == pytest.approx(40 / 3)
    # Weighted by observed: (20 x 100 + 10 x 50 + 10 x 0) / 150.
    assert metrics["wmae"] == pytest.approx(2500 / 150)
    assert metrics["wape"] == pytest.approx(40 / 150)
    assert metrics["ratio"] == pytest.approx(1.0)
    r = np.corrcoef([100, 50, 0], [80, 60, 10])[0, 1]
    assert metrics["pearson_r"] == pytest.approx(r) and metrics["r2"] == pytest.approx(r * r)
    # Two sections have at least 20 observed trips: both are 20 % off.
    assert metrics["within_10"] == 0.0 and metrics["within_25"] == 1.0
    flat = edge_metrics([5, 5], [1, 9])
    assert np.isnan(flat["pearson_r"])  # no variation in the observed counts


def test_summary_and_bootstrap() -> None:
    table = summarise(compare_period(_waypoints(), _assigned()))
    assert table["observed passages (trip x section)"] == 4
    assert table["assigned passages on counted sections"] == 3
    assert table["pooled recall (hit / observed passages)"] == pytest.approx(2 / 4)
    assert table["pooled precision (hit / assigned passages)"] == pytest.approx(2 / 3)
    assert table["MAE per section (trips)"] == pytest.approx(1 / 3)
    difference, low, high = bootstrap_difference(
        [0.2, 0.4, np.nan], [0.6, 0.8], np.random.default_rng(1), 200
    )
    assert difference == pytest.approx(0.4) and low <= difference <= high


def test_reroute_effect_compares_planned_with_sailed() -> None:
    result = compare_period(_waypoints(), _assigned())
    # Had x sailed its planned route over 1 and 2, it would have matched fully: F1 1.0.
    planned = pd.DataFrame({"trip": ["x", "x"], "edge_index": [1, 2]})
    effect = reroute_effect(result, planned, pd.Index(["x", "unknown"]))
    assert effect.index.tolist() == ["x"]
    assert effect.loc["x", "f1_planned"] == pytest.approx(1.0)
    assert effect.loc["x", "f1_sailed"] == pytest.approx(0.5)
    assert effect.loc["x", "effect"] == "worse"


def test_flow_comparison_by_hand() -> None:
    a = pd.Series({1: 100.0, 2: 50.0, 3: 0.0})
    b = pd.Series({1: 100.0, 2: 150.0, 9: 10.0})
    assert symmetric_difference_percent(
        pd.Series([50.0, 0.0]), pd.Series([150.0, 0.0])
    ).tolist() == [
        100.0,
        0.0,
    ]
    flows = compare_edge_flows(a, b, _network(), "first", "second")
    table = flows.edges
    assert table.index.tolist() == [1, 2, 3, 9]
    assert table["diff"].tolist() == [0.0, 100.0, 0.0, 10.0]
    # 50 against 150: +100 on a mean of 100. 0 against 10: +10 on a mean of 5, the cap of 200 %.
    assert table["diff_pct"].tolist() == [0.0, 100.0, 0.0, 200.0]
    assert table["category"].tolist() == ["equal", "b_higher", "both_zero", "only_b"]
    limited = compare_edge_flows(a, b, _network(), "first", "second", sections=pd.Index([1, 2]))
    assert limited.edges.index.tolist() == [1, 2]
    assert limited.metrics["mae"] == pytest.approx(50.0)


def test_comparison_map_holds_sections_points_penalties_and_trips(tmp_path: Path) -> None:
    network = _network()
    flows = compare_edge_flows(
        pd.Series({1: 2.0, 2: 1.0}),
        pd.Series({1: 2.0}),
        network,
        "observed",
        "run",
        sections=pd.Index([1, 2]),
    )
    points = pd.DataFrame(
        {
            "object_id": ["P1"],
            "name": ["Lock <A>"],
            "type": ["SLUIS"],
            "latitude": [52.0],
            "longitude": [5.01],
            "edge_index": pd.array([1], dtype="Int64"),
            "trips": [2],
        }
    )
    penalties = {
        2: {
            "n": 1,
            "rows": [
                {
                    "trip": "x",
                    "cls": "M8",
                    "load": "empty",
                    "cargo_t": 0.0,
                    "od": "NLRTM to BEANR",
                    "kind": "beam",
                    "h": 1000.0,
                }
            ],
        }
    }
    trips = [
        {
            "id": "x",
            "group": "poor match",
            "cls": "M8",
            "load": "empty",
            "cargo_t": 0.0,
            "od": "",
            "km": 3.0,
            "penalty_h": 0.0,
            "hit": 1,
            "missed": 1,
            "extra": 0,
            "e": [1, 9],
            "w": [[52.0, 5.01, "hit", "Lock", "01-03 08:00"]],
        }
    ]
    data = comparison_map_data(
        flows, network, title="Case", points=points, penalties=penalties, trips=trips, note="n"
    )
    assert [e["i"] for e in data["edges"]] == [1, 2]
    assert data["edges"][1] == {
        "i": 2,
        "g": [[52.0, 5.02], [52.0, 5.03]],
        "name": "Two",
        "a": 1,
        "b": 0,
        "d": -1,
        "p": -200.0,
        "pen": penalties[2],
    }
    # Sections outside the comparison are background. One on an example route keeps its index.
    assert [e.get("i") for e in data["background"]] == [None, 9]
    assert data["points"][0] == {
        "name": "Lock <A>",
        "type": "SLUIS",
        "ll": [52.0, 5.01],
        "trips": 2,
        "in": True,
    }
    assert data["metrics"]["mae"] == 0.5 and (data["a"], data["b"]) == ("observed", "run")
    target = write_comparison_map(
        flows,
        network,
        tmp_path / "m" / "map.html",
        title="a</script>b",
        points=points,
        penalties=penalties,
        trips=trips,
    )
    html = target.read_text(encoding="utf-8")
    assert "__DATA__" not in html and "a</script>b" not in html
    assert html.count("</script>") == TEMPLATE_FILE.read_text(encoding="utf-8").count("</script>")
    line = next(row for row in html.splitlines() if row.startswith("const DATA = "))
    embedded = json.loads(
        line.removeprefix("const DATA = ").removesuffix(";").replace("<\\/", "</")
    )
    assert embedded["trips"] == trips


def test_period_change_by_hand() -> None:
    """Section 2 has one observed trip. First it is not assigned (-100 %), then it is (0 %)."""
    first = compare_period(_waypoints(), _assigned())
    also_two = pd.concat(
        [_assigned(), pd.DataFrame({"trip": ["x"], "seq": [3], "edge_index": [2]})]
    )
    second = compare_period(_waypoints(), also_two)
    change = period_change(first, second, minimum=1)
    assert list(change.index) == [1, 2, 3]
    assert change.loc[2, "rel_diff_first"] == -1.0
    assert change.loc[2, "rel_diff_second"] == 0.0
    assert change["rel_diff_change"].tolist() == [0.0, 1.0, 0.0]
    assert change.loc[1, ["observed_first", "assigned_second"]].tolist() == [2, 2]
    # Only section 1 has two observed trips in both periods.
    assert list(period_change(first, second, minimum=2).index) == [1]


def test_trip_summary_by_hand() -> None:
    """Trip x: three waypoints over two hours, seen on 1 and 2, assigned to 1, 3 and 9."""
    voyage = {"vessel_rws_class": "M8", "cargo_t": 1000.0, "distance_km": 12.5}
    summary = trip_summary("x", [1, 3, 9], _waypoints(), voyage)
    assert summary.name == "x"
    assert summary["vessel class"] == "M8" and summary["assigned distance (km)"] == 12.5
    assert summary["lock reroutes"] is None
    assert summary["assigned sections"] == 3
    assert summary["waypoints"] == 3
    assert summary["first to last waypoint (h)"] == 2.0
    assert summary["observed sections hit"] == 1
    assert summary["observed sections missed"] == 1
    assert summary["waypoints outside the network"] == 1
