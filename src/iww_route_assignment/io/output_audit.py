"""Recompute the outputs of an assignment run from its input files, column by column.

The audit answers one question: does every value in the written tables follow from the
input files and the recorded settings by the documented rules. It reads the trip register,
the EuRIS graph and structures, the reference tables and the output folder. It takes its
settings from ``run_metadata.json`` of the run.

It is independent on purpose. It imports nothing from the cost, fuel, navigability or
assignment code and restates every rule in plain pandas and numpy, with a different
shortest-path implementation (networkx). A wrong value in the outputs therefore cannot be
hidden by the same error in the audit, unless the rule itself is misunderstood twice.

:func:`audit_assignment_outputs` returns one row per check. :func:`explain_trip` returns
the numbers behind one trip, section by section, for a calculation on paper.
"""

from __future__ import annotations

import json
import pickle
import re
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite, log
from pathlib import Path
from typing import Any, cast

import geopandas as gpd
import networkx as nx
import numpy as np
import numpy.typing as npt
import pandas as pd
import pyarrow.parquet as pq  # type: ignore[import-untyped]
import shapely
from shapely import LineString, STRtree

from ..exceptions import ValidationError

RELATIVE_TOLERANCE = 1e-9
ABSOLUTE_TOLERANCE = 1e-9
"""Numerical tolerances. They absorb the order of additions, nothing else."""

SNAP_TOLERANCE_M = 1e-6
BATCH_ROWS = 400_000

CHECK_COLUMNS = (
    "check_id",
    "table",
    "column",
    "rule",
    "rows_tested",
    "rows_failed",
    "largest_deviation",
    "worst_example",
    "passed",
)

CEMT_ORDER = ("0", "I", "II", "III", "IV", "Va", "Vb", "VIa", "VIb", "VIc", "VII")
_CEMT_SPELLINGS = {"IVA": "IV", "VA": "Va", "VB": "Vb", "VIA": "VIa", "VIB": "VIb", "VIC": "VIc"}
_CONVOY_LABEL = re.compile(r"^(BII-\d|C\d)([LB])$")
_FIRST_NUMBER = re.compile(r"[-+]?\d*\.\d+|\d+")
SPEED_ATTRIBUTES = ("maxspeed_up", "maxspeed_down", "maxspeed", "calspeed_up", "calspeed_down")
SEGMENT_APPEARANCE = {
    "tankvaart": ("natte_bulk", "mapping:ivs-segment-v1"),
    "droge bulkvaart": ("droge_bulk", "mapping:ivs-segment-v1"),
    "containervaart": ("container", "mapping:ivs-segment-v1"),
    "overig": ("overig", "assumption:ivs-segment-overig-is-overig-v1"),
}
EMPTY_TRIP_APPEARANCE = ("overig", "assumption:empty-trip-appearance-v1")
SIZE_KEYS = ("network_edges", "network_nodes", "network_components")
PENALTY_TYPES = (
    "beam",
    "length",
    "draught",
    "air_draught",
    "undetermined",
    "cemt",
    "sea",
    "weir",
)
CONFIDENCE_ORDER = ("high", "medium", "low", "fallback")

PENALTY_TYPES_FOR_COLUMNS = (
    "beam",
    "length",
    "draught",
    "air_draught",
    "undetermined",
    "cemt",
    "sea",
    "weir",
)
VOYAGE_COLUMNS = (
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
VOYAGE_RESULT_COLUMNS = VOYAGE_COLUMNS[24:]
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
    *(f"penalty_{kind}_h" for kind in PENALTY_TYPES),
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
INTENSITY_SUMS = (
    *(f"penalty_{kind}_h" for kind in PENALTY_TYPES),
    "penalty_total_h",
    "reported_time_h",
    "distance_cost_eur",
    "time_cost_eur",
    "fuel_cost_eur",
    "reported_cost_eur",
    "choice_cost_eur",
    "fuel_l",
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
    *INTENSITY_SUMS,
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
    *(f"penalty_{kind}_h" for kind in PENALTY_TYPES_FOR_COLUMNS),
    "penalty_total_h",
    "sections_with_penalty_hours",
    "reported_total_cost_eur",
    "penalty_cost_eur",
    "choice_total_cost_eur",
    "limits_with_penalty",
)
SUMMARY_KEYS = frozenset(
    {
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
)
ALLOWED_VALUES = {
    "status": {"success", "no_path", "snap_fail", "vessel_fail", "cost_fail"},
    "route_metric": {"travel_cost_eur", "travel_time"},
    "fuel_method": {
        "observed",
        "loading_interpolated",
        "waterway_interpolated",
        "waterway_proxy",
        "vessel_proxy",
    },
    "fuel_confidence": set(CONFIDENCE_ORDER),
    "appearance": {"container", "droge_bulk", "natte_bulk", "overig", ""},
}


# Small restatements of the label and number rules ------------------------------------------


def _number(value: Any) -> float | None:
    """A finite number from 12, '12.0' or '12 km/h'. Anything else is no number."""
    if value is None:
        return None
    if isinstance(value, str):
        match = _FIRST_NUMBER.search(value)
        if match is None:
            return None
        value = match.group(0)
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def _positive(value: Any, scale: float = 1.0) -> float | None:
    number = _number(value)
    return number * scale if number is not None and number > 0 else None


def _text(value: Any) -> str:
    if value is None or (isinstance(value, float) and not isfinite(value)) or value is pd.NA:
        return ""
    return str(value).strip()


def _cemt(label: Any) -> str | None:
    """Canonical CEMT class, or None for a label outside the supported list."""
    text = _text(label)
    canonical = _CEMT_SPELLINGS.get(text.upper(), text)
    return canonical if canonical in CEMT_ORDER else None


def _vessel_label(label: Any) -> str:
    """Canonical vessel class: letter case only, never one code read as another."""
    text = _text(label)
    upper = text.upper()
    if upper.startswith("M") and upper[1:].isdigit():
        return upper
    convoy = _CONVOY_LABEL.match(upper)
    return f"{convoy.group(1)}{convoy.group(2).lower()}" if convoy else text


def _family(label: str) -> str:
    return {"M": "motor_vessel", "B": "push_convoy", "C": "coupled_convoy"}.get(label[:1], "other")


# Check collection --------------------------------------------------------------------------


@dataclass(slots=True)
class _Checks:
    """Collects check results. One check may be fed in several batches."""

    rows: dict[str, dict[str, Any]] = field(default_factory=dict)

    def add(
        self,
        check_id: str,
        table: str,
        column: str,
        rule: str,
        failed: Any,
        labels: Any = None,
        deviation: npt.NDArray[np.float64] | None = None,
    ) -> None:
        mask = np.asarray(failed, dtype=bool)
        row = self.rows.setdefault(
            check_id,
            {
                "check_id": check_id,
                "table": table,
                "column": column,
                "rule": rule,
                "rows_tested": 0,
                "rows_failed": 0,
                "largest_deviation": 0.0,
                "worst_example": "",
            },
        )
        row["rows_tested"] += int(mask.size)
        row["rows_failed"] += int(mask.sum())
        worst: int | None = None
        if deviation is not None and mask.size:
            finite = np.where(np.isfinite(deviation), deviation, np.inf)
            position = int(np.argmax(finite))
            if finite[position] > row["largest_deviation"]:
                row["largest_deviation"] = float(finite[position])
                worst = position if mask[position] else None
        if worst is None and mask.any() and not row["worst_example"]:
            worst = int(np.flatnonzero(mask)[0])
        if worst is not None and labels is not None:
            row["worst_example"] = str(np.asarray(labels, dtype=object)[worst])

    def close(
        self,
        check_id: str,
        table: str,
        column: str,
        rule: str,
        actual: Any,
        expected: Any,
        labels: Any = None,
        *,
        atol: float = ABSOLUTE_TOLERANCE,
    ) -> None:
        """Numbers agree within the tolerance. Two empty values agree."""
        a = np.asarray(actual, dtype=np.float64)
        e = np.broadcast_to(np.asarray(expected, dtype=np.float64), a.shape)
        both_empty = np.isnan(a) & np.isnan(e)
        with np.errstate(invalid="ignore"):
            deviation = np.where(both_empty, 0.0, np.abs(a - e))
            good = both_empty | (deviation <= atol + RELATIVE_TOLERANCE * np.abs(e))
        if labels is not None and not np.all(good):
            texts = np.asarray(labels, dtype=object)
            labels = [
                f"{t}: output {x!r}, expected {y!r}" for t, x, y in zip(texts, a, e, strict=False)
            ]
        self.add(check_id, table, column, rule, ~good, labels, np.nan_to_num(deviation, nan=np.inf))

    def same(
        self,
        check_id: str,
        table: str,
        column: str,
        rule: str,
        actual: Any,
        expected: Any,
        labels: Any = None,
    ) -> None:
        """Texts, flags or whole numbers are identical. Two empty values agree."""
        a = pd.Series(np.asarray(actual, dtype=object))
        e = pd.Series(np.broadcast_to(np.asarray(expected, dtype=object), a.shape))
        good = ((a == e) | (a.isna() & e.isna())).to_numpy(dtype=bool)
        if labels is not None and not np.all(good):
            texts = np.asarray(labels, dtype=object)
            labels = [
                f"{t}: output {x!r}, expected {y!r}" for t, x, y in zip(texts, a, e, strict=False)
            ]
        self.add(check_id, table, column, rule, ~good, labels)

    def fact(self, check_id: str, table: str, column: str, rule: str, ok: bool, note: str) -> None:
        """One yes-or-no statement about a whole table."""
        self.add(check_id, table, column, rule, [not ok], [note])

    def table(self) -> pd.DataFrame:
        frame = pd.DataFrame(list(self.rows.values()), columns=list(CHECK_COLUMNS[:-1]))
        frame["passed"] = frame["rows_failed"] == 0
        return frame


# Inputs, restated --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class _Limit:
    structure_type: str
    structure_id: str
    source: str
    max_length_m: float | None = None
    max_beam_m: float | None = None
    max_draught_m: float | None = None
    max_air_draught_m: float | None = None


@dataclass(frozen=True, slots=True, eq=False)
class _Network:
    """The routing network read straight from the graph file, in edge order."""

    node_ids: tuple[str, ...]
    node_xy: npt.NDArray[np.float64]
    table: pd.DataFrame
    lines: tuple[Any, ...]
    limits: tuple[tuple[_Limit, ...], ...]
    components: npt.NDArray[np.int64]
    component_count: int
    cemt: tuple[str | None, ...]
    water_names: tuple[str, ...]
    places: tuple[str, ...]
    weir_canals: tuple[bool, ...]


def _max(values: Sequence[float | None]) -> float | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None


def _structure_limits(
    folder: Path | None,
) -> tuple[dict[str, list[_Limit]], dict[str, set[str]]]:
    """Limits per section code from locks and bridges, and the locks on each section.

    A lock takes its widest gate, longest usable length and deepest chamber. A bridge takes
    its widest opening. A bridge with an operable opening has no height limit, otherwise the
    highest opening counts: ``dim_height`` in m, else ``cl_height``, else ``mheightcmc`` in cm.
    """
    by_section: dict[str, list[_Limit]] = defaultdict(list)
    section_locks: dict[str, set[str]] = defaultdict(set)
    if folder is None:
        return by_section, section_locks
    links = pd.read_parquet(
        folder / "edges.geoparquet", columns=["section_id", "lock_id", "bridge_id"]
    )
    chambers = pd.read_parquet(folder / "chambers.geoparquet")
    openings = pd.read_parquet(folder / "openings.geoparquet")
    locks: dict[str, _Limit] = {}
    for lock_id, rows in chambers.groupby(chambers["lock_id"].map(_text), sort=True):
        if not lock_id:
            continue
        locks[str(lock_id)] = _Limit(
            "lock",
            str(lock_id),
            "euris:chambers:dim_gate_width,dim_usable_length,mdraughtcm",
            max_length_m=_max([_positive(v) for v in rows["dim_usable_length"]]),
            max_beam_m=_max([_positive(v) for v in rows["dim_gate_width"]]),
            max_draught_m=_max([_positive(v, 0.01) for v in rows["mdraughtcm"]]),
        )
    bridges: dict[str, _Limit] = {}
    for bridge_id, rows in openings.groupby(openings["bridge_id"].map(_text), sort=True):
        if not bridge_id:
            continue
        movable = any(_number(v) == 1 for v in rows["operable"])
        heights = [
            _positive(a) or _positive(b, 0.01) or _positive(c, 0.01)
            for a, b, c in zip(
                rows["dim_height"], rows["cl_height"], rows["mheightcmc"], strict=False
            )
        ]
        bridges[str(bridge_id)] = _Limit(
            "bridge",
            str(bridge_id),
            "euris:openings:dim_gate_width,dim_height|cl_height|mheightcmc",
            max_beam_m=_max([_positive(v) for v in rows["dim_gate_width"]]),
            max_air_draught_m=None if movable else _max(heights),
        )
    seen: set[tuple[str, str]] = set()
    for section, lock_id, bridge_id in zip(
        links["section_id"].map(_text),
        links["lock_id"].map(_text),
        links["bridge_id"].map(_text),
        strict=False,
    ):
        if not section:
            continue
        if lock_id:
            section_locks[section].add(lock_id)
            lock = locks.get(lock_id)
            if lock is not None and (section, lock_id) not in seen:
                seen.add((section, lock_id))
                if lock.max_beam_m or lock.max_length_m or lock.max_draught_m:
                    by_section[section].append(lock)
        if bridge_id in bridges and (section, bridge_id) not in seen:
            seen.add((section, bridge_id))
            bridge = bridges[bridge_id]
            if bridge.max_beam_m or bridge.max_air_draught_m:
                by_section[section].append(bridge)
    return by_section, section_locks


def _read_network(graph_path: Path, structures: Path | None, rules: Mapping[str, Any]) -> _Network:
    with graph_path.open("rb") as stream:
        graph = pickle.load(stream)  # noqa: S301 - the trusted graph file the run itself read
    section_limits, section_locks = _structure_limits(structures)
    node_ids = [str(node) for node in graph.nodes]
    node_xy = np.array([(d["geometry"].x, d["geometry"].y) for _, d in graph.nodes(data=True)])
    position = {node: index for index, node in enumerate(node_ids)}
    rows: list[dict[str, Any]] = []
    lines: list[Any] = []
    limits: list[tuple[_Limit, ...]] = []
    lock_time = float(rules["lock_passage_time_h"])
    # A run made before weir canals existed recorded no pattern, so it marks none.
    weir_text = rules.get("weir_canal_pattern")
    weir = re.compile(weir_text, re.IGNORECASE) if weir_text else None
    for u, v, data in graph.edges(data=True):
        code = _text(data.get("code"))
        arc_id = f"{u}|{v}"
        speed = 10.0
        for name in SPEED_ATTRIBUTES:
            value = _number(data.get(name))
            if value is not None and value > 0:
                speed = max(1.0, value)
                break
        cemt = _cemt(data.get("cemt"))
        lock_count = len(section_locks.get(code, ())) if code else 0
        rows.append(
            {
                "arc_id": arc_id,
                "u": position[str(u)],
                "v": position[str(v)],
                "distance_km": float(_number(data.get("length_m")) or 0.0) / 1000.0,
                "speed_km_per_h": speed,
                "section_code": code,
                "name": _text(data.get("name")),
                "water_name": next(
                    (_text(data.get(k)) for k in ("water_name", "ww_name") if _text(data.get(k))),
                    "",
                ),
                "cemt_class": cemt if cemt is not None and cemt != "0" else None,
                "lock_count": lock_count,
                "lock_time_h": lock_time * lock_count,
            }
        )
        line = data.get("geometry")
        lines.append(line if line is not None and not getattr(line, "is_empty", True) else None)
        found = []
        beam = _positive(data.get("dim_structural_width")) or _positive(data.get("mwidthcm"), 0.01)
        draught = _positive(data.get("mdraughtcm"), 0.01)
        length = _positive(data.get("mlengthcm"), 0.01) if rules.get("fairway_length") else None
        if beam or draught or length:
            source = "euris:fairway:mwidthcm,mdraughtcm" + (",mlengthcm" if length else "")
            found.append(_Limit("waterway", code or arc_id, source, length, beam, draught))
        found.extend(section_limits.get(code, ()) if code else ())
        limits.append(tuple(found))
    table = pd.DataFrame(rows)
    plain = nx.Graph()
    plain.add_nodes_from(range(len(node_ids)))
    plain.add_edges_from(zip(table["u"], table["v"], strict=False))
    components = np.zeros(len(node_ids), dtype=np.int64)
    parts = list(nx.connected_components(plain))
    for number, part in enumerate(parts):
        components[list(part)] = number
    return _Network(
        tuple(node_ids),
        node_xy,
        table,
        tuple(lines),
        tuple(limits),
        components,
        len(parts),
        tuple(row["cemt_class"] for row in rows),
        tuple(row["water_name"].strip().casefold() for row in rows),
        tuple(row["section_code"] or row["arc_id"] for row in rows),
        tuple(bool(weir and weir.search(f"{row['name']} | {row['water_name']}")) for row in rows),
    )


@dataclass(frozen=True, slots=True, eq=False)
class _Reference:
    """The reference tables, keyed for lookup."""

    vessels: pd.DataFrame
    cost_rates: dict[tuple[str, str], pd.Series]
    fuel: pd.DataFrame
    states: dict[tuple[str, bool], dict[str, float | None]]


def _read_reference(folder: Path) -> _Reference:
    vessels = pd.read_csv(folder / "vessel_references.csv")
    vessels["label"] = vessels["rws_class"].map(_vessel_label)
    vessels["cemt"] = vessels["cemt_class"].map(_cemt)
    vessels = vessels.set_index("label")
    rates: dict[tuple[str, str], pd.Series] = {}
    for _, row in pd.read_csv(folder / "cost_rates.csv").iterrows():
        key = (
            _vessel_label(row["rws_class"]).casefold(),
            str(row["appearance"]).strip().casefold(),
        )
        if key in rates:
            raise ValidationError(f"Two cost-rate rows for {key!r}")
        rates[key] = row
    if not vessels.index.is_unique:
        raise ValidationError("Two vessel references for one class")
    fuel = pd.read_csv(folder / "fuel_observations.csv", dtype={"source_row_id": str})
    fuel["label"] = fuel["vessel_rws_class"].map(_vessel_label)
    fuel["cemt"] = fuel["waterway_cemt_class"].map(_cemt)
    fuel["rank"] = fuel["cemt"].map(CEMT_ORDER.index)
    states: dict[tuple[str, bool], dict[str, float | None]] = {}
    states_file = folder / "navigability_vessels.csv"
    if states_file.is_file():
        records: Any = pd.read_csv(states_file).to_dict("records")
        for row in records:
            label, _, state = str(row["vessel_id"]).rpartition("-")
            if state in {"loaded", "empty"} and label:
                air = row.get("air_draught_m")
                states[(_vessel_label(label), state == "loaded")] = {
                    "length_m": float(row["length_m"]),
                    "beam_m": float(row["beam_m"]),
                    "draught_m": float(row["draught_m"]),
                    "air_draught_m": None if pd.isna(air) else float(air),
                }
    return _Reference(vessels, rates, fuel, states)


# The run -----------------------------------------------------------------------------------


@dataclass(slots=True, eq=False)
class _Run:
    """Inputs, settings and outputs of one run, with the rules that connect them."""

    folder: Path
    meta: dict[str, Any]
    summary: dict[str, Any]
    network: _Network
    reference: _Reference
    source_rows: pd.DataFrame
    dataset: str
    voyages: pd.DataFrame
    checks: _Checks = field(default_factory=_Checks)
    _profiles: dict[tuple[str, bool], Any] = field(default_factory=dict)
    _fuel_choice: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    _stand_in: dict[str, tuple[str, float]] = field(default_factory=dict)
    _states: dict[tuple[str, bool], dict[str, float | None]] = field(default_factory=dict)

    @property
    def config(self) -> dict[str, Any]:
        return self.meta["config"]  # type: ignore[no-any-return]

    @property
    def metric(self) -> str:
        return str(self.config["settings"]["metric"])

    # Vessel dimensions and penalties -------------------------------------------------------

    def vessel_state(self, vessel: str, loaded: bool) -> dict[str, float | None]:
        """Dimensions for the limit check: the loaded or empty state, else the class sizes."""
        key = (vessel, loaded)
        if key not in self._states:
            state = self.reference.states.get(key)
            if state is None:
                row: Any = self.reference.vessels.loc[vessel]
                draught = row["draught_loaded_m"] if loaded else row["draught_empty_m"]
                state = {
                    "length_m": float(row["length_m"]),
                    "beam_m": float(row["beam_m"]),
                    "draught_m": float(draught),
                    "air_draught_m": None,
                }
            self._states[key] = state
        return self._states[key]

    def edge_penalties(
        self, edge: int, vessel: str, loaded: bool
    ) -> list[tuple[str, str, str, float | None, float, str, float | None]]:
        """Penalties on one section: type, structure, its type, limit, hours, source and the
        vessel value plus margin, which is empty for an unknown value and for a preference.

        One penalty per limit type, set by the tightest limit. A limit is not met when the
        vessel value plus its margin is above it. Equal is met.
        """
        settings = self.config["penalties"]
        margins = settings["margins"]
        state = self.vessel_state(vessel, loaded)
        tests = (
            ("length", "max_length_m", "length_m", 0.0),
            ("beam", "max_beam_m", "beam_m", margins["beam_clearance_m"]),
            ("draught", "max_draught_m", "draught_m", margins["under_keel_clearance_m"]),
            ("air_draught", "max_air_draught_m", "air_draught_m", margins["air_clearance_m"]),
        )
        unmet: dict[str, list[tuple[float, str, _Limit, float]]] = defaultdict(list)
        unknown: list[tuple[str, str, _Limit, float]] = []
        for limit in self.network.limits[edge]:
            for kind, limit_name, vessel_name, margin in tests:
                limit_m = getattr(limit, limit_name)
                if limit_m is None:
                    continue
                value = state[vessel_name]
                if value is None:
                    unknown.append((kind, limit.structure_id, limit, limit_m))
                elif value + margin > limit_m + 1e-9:
                    unmet[kind].append((limit_m, limit.structure_id, limit, value + margin))
        found: list[tuple[str, str, str, float | None, float, str, float | None]] = []
        for kind in sorted(unmet):  # alphabetical: air_draught, beam, draught, length
            limit_m, _, limit, required = min(unmet[kind], key=lambda item: (item[0], item[1]))
            if kind == "beam":
                countries = {c.upper() for c in settings["flat_beam_countries"]}
                flat = limit.structure_id[:2].upper() in countries
                hours = (
                    settings["beam_h"]
                    if flat
                    else settings["beam_abroad_h_per_m"] * (required - limit_m)
                )
            else:
                hours = settings[f"{kind}_h"]
            found.append(
                (
                    kind,
                    limit.structure_id,
                    limit.structure_type,
                    limit_m,
                    hours,
                    limit.source,
                    required,
                )
            )
        if unknown:
            kind, _, limit, limit_m = min(unknown, key=lambda item: (item[0], item[1]))
            found.append(
                (
                    "undetermined",
                    limit.structure_id,
                    limit.structure_type,
                    limit_m,
                    settings["undetermined_h"],
                    limit.source,
                    None,
                )
            )
        preferences = self.config["preferences"]
        own = self.reference.vessels.at[vessel, "cemt"]
        where = self.network.places[edge]
        waterway = self.network.cemt[edge]
        if waterway is not None and CEMT_ORDER.index(own) > CEMT_ORDER.index(waterway):
            found.append(
                (
                    "cemt",
                    where,
                    "waterway",
                    None,
                    preferences["cemt_h"],
                    "preference:vessel-cemt-above-waterway-cemt",
                    None,
                )
            )
        sea = {name.strip().casefold() for name in preferences["sea_water_names"]}
        if self.network.water_names[edge] in sea:
            found.append(
                (
                    "sea",
                    where,
                    "waterway",
                    None,
                    preferences["sea_h"],
                    "preference:sea-water-name",
                    None,
                )
            )
        if self.network.weir_canals[edge]:
            found.append(
                (
                    "weir",
                    where,
                    "weir",
                    None,
                    preferences.get("weir_h", 0.0),
                    "preference:weir-canal-not-navigable",
                    None,
                )
            )
        return found

    def profile(
        self, vessel: str, loaded: bool
    ) -> tuple[npt.NDArray[np.float64], dict[int, list[Any]]]:
        """Penalty hours per type and section for one vessel state, and their details."""
        key = (vessel, loaded)
        if key not in self._profiles:
            hours = np.zeros((len(PENALTY_TYPES), len(self.network.table)))
            details: dict[int, list[Any]] = {}
            for edge in range(len(self.network.table)):
                found = self.edge_penalties(edge, vessel, loaded)
                if found:
                    details[edge] = found
                    for item in found:
                        hours[PENALTY_TYPES.index(item[0]), edge] += item[4]
            self._profiles[key] = (hours, details)
        return self._profiles[key]  # type: ignore[no-any-return]

    # Fuel ----------------------------------------------------------------------------------

    def stand_in(self, vessel: str) -> tuple[str, float]:
        """The class whose fuel rows a class without rows borrows, and the size factor.

        The nearest class with fuel rows by the weighted distance of the recorded weights.
        Equal distances go to the first label in alphabetical order.
        """
        if vessel not in self._stand_in:
            weights = self.meta["fuel_proxy_weights"]
            vessels: Any = self.reference.vessels
            target: Any = vessels.loc[vessel]
            candidates = sorted(set(self.reference.fuel["label"]) & set(vessels.index))
            best: tuple[float, str] | None = None
            for label in candidates:
                other: Any = vessels.loc[label]
                distance = (
                    weights["family_mismatch"] * float(_family(label) != _family(vessel))
                    + weights["cemt_rank"]
                    * abs(CEMT_ORDER.index(target["cemt"]) - CEMT_ORDER.index(other["cemt"]))
                    / (len(CEMT_ORDER) - 1)
                    + weights["log_capacity"] * abs(log(other["capacity_t"] / target["capacity_t"]))
                    + weights["beam"] * abs(other["beam_m"] - target["beam_m"]) / target["beam_m"]
                    + weights["length"]
                    * abs(other["length_m"] - target["length_m"])
                    / target["length_m"]
                    + weights["draught_loaded"]
                    * abs(other["draught_loaded_m"] - target["draught_loaded_m"])
                    / target["draught_loaded_m"]
                    + weights["draught_empty"]
                    * abs(other["draught_empty_m"] - target["draught_empty_m"])
                    / target["draught_empty_m"]
                )
                if best is None or (distance, label) < best:
                    best = (distance, label)
            if best is None:
                raise ValidationError(f"No class with fuel rows to stand in for {vessel!r}")
            scale = (target["capacity_t"] / vessels.loc[best[1], "capacity_t"]) ** weights[
                "capacity_scaling_exponent"
            ]
            self._stand_in[vessel] = (best[1], float(scale))
        return self._stand_in[vessel]

    def fuel_choice(self, vessel: str, cemt: str) -> dict[str, Any]:
        """Which fuel rows serve a vessel class on a waterway class.

        Its own rows where it has any, else those of its stand-in. The row of the waterway
        class itself, else the two rows around it by class rank, else the nearest row, the
        lower class first.
        """
        key = (vessel, cemt)
        if key not in self._fuel_choice:
            fuel = self.reference.fuel
            selected, scale = vessel, np.nan
            if not (fuel["label"] == vessel).any():
                selected, scale = self.stand_in(vessel)
            rows = fuel[fuel["label"] == selected].sort_values(["rank", "source_row_id"])
            rank = CEMT_ORDER.index(cemt)
            exact = rows[rows["rank"] == rank]
            below, above = rows[rows["rank"] < rank], rows[rows["rank"] > rank]
            fraction = 0.0
            if len(exact):
                used, kind, waterway = exact.iloc[[0]], "exact", cemt
            elif len(below) and len(above):
                used = pd.concat([below.iloc[[-1]], above.iloc[[0]]])
                kind, waterway = "between", cemt
                low, high = used["rank"].iloc[0], used["rank"].iloc[1]
                fraction = (rank - low) / (high - low)
            else:
                order = rows.assign(gap=(rows["rank"] - rank).abs()).sort_values(
                    ["gap", "rank", "source_row_id"]
                )
                used, kind = order.iloc[[0]], "nearest"
                waterway = str(used["cemt"].iloc[0])
            self._fuel_choice[key] = {
                "selected_vessel": selected,
                "selected_waterway": waterway,
                "rows": used.to_dict("records"),
                "row_ids": json.dumps(list(used["source_row_id"])),
                "kind": kind,
                "fraction": fraction,
                "scale": scale,
            }
        return self._fuel_choice[key]

    @staticmethod
    def _row_rate(row: Mapping[str, Any], ratio: npt.NDArray[np.float64]) -> tuple[Any, Any]:
        """Fuel of one row at a loading ratio, and whether the ratio lies on a stated position.

        Straight lines between the light, medium and heavy figures at the loading ratios the
        row states. Outside them the nearest figure is read.
        """
        positions = np.array(
            [row["loading_light_ratio"], row["loading_medium_ratio"], row["loading_heavy_ratio"]]
        )
        figures = np.array(
            [
                row["diesel_light_l_per_km"],
                row["diesel_medium_l_per_km"],
                row["diesel_heavy_l_per_km"],
            ]
        )
        applied = np.clip(ratio, positions[0], positions[2])
        on_position = np.isclose(applied[:, None], positions[None, :], rtol=1e-9, atol=0.0).any(
            axis=1
        )
        return np.interp(applied, positions, figures), on_position

    def fuel_rates(
        self, vessel: str, cemt: npt.NDArray[Any], ratio: npt.NDArray[np.float64]
    ) -> pd.DataFrame:
        """Expected fuel rate, method, confidence and source columns for sections of one class."""
        size = len(cemt)
        out = {
            "rate": np.full(size, np.nan),
            "method": np.empty(size, dtype=object),
            "confidence": np.empty(size, dtype=object),
            "selected_vessel": np.empty(size, dtype=object),
            "selected_waterway": np.empty(size, dtype=object),
            "row_ids": np.empty(size, dtype=object),
            "scale": np.full(size, np.nan),
        }
        for label in pd.unique(cemt):
            mask = cemt == label
            choice = self.fuel_choice(vessel, str(label))
            rates = [self._row_rate(row, ratio[mask]) for row in choice["rows"]]
            if choice["kind"] == "between":
                rate = rates[0][0] + choice["fraction"] * (rates[1][0] - rates[0][0])
                method: Any = "waterway_interpolated"
                confidence = "medium"
            elif choice["kind"] == "exact":
                rate = rates[0][0]
                method = np.where(rates[0][1], "observed", "loading_interpolated")
                confidence = "high"
            else:
                rate, method, confidence = rates[0][0], "waterway_proxy", "low"
            if choice["selected_vessel"] != vessel:
                rate = rate * choice["scale"]
                method, confidence = "vessel_proxy", "low"
            out["rate"][mask] = rate
            out["method"][mask] = method
            out["confidence"][mask] = confidence
            out["selected_vessel"][mask] = choice["selected_vessel"]
            out["selected_waterway"][mask] = choice["selected_waterway"]
            out["row_ids"][mask] = choice["row_ids"]
            out["scale"][mask] = choice["scale"]
        return pd.DataFrame(out)

    # Cost ----------------------------------------------------------------------------------

    def rate_row(self, vessel: str, appearance: str) -> pd.Series | None:
        """The one cost-rate row of a vessel class and appearance, whatever the letter case."""
        return self.reference.cost_rates.get((vessel.casefold(), appearance.strip().casefold()))

    def hourly_rate(self, row: Any) -> float:
        """Hourly rate: the hourly cost columns, interest per percentage point."""
        interest = self.config["scenario"]["interest_rate_percent"]
        return float(
            row["labor_h"]
            + row["maint_h"]
            + row["insurance_h"]
            + interest * row["interest_pct_h"]
            + row["depreciation_h"]
            + row["harbor_h"]
            + row["other_h"]
        )

    def expected_edges(self, edges: pd.DataFrame, trips: pd.DataFrame) -> pd.DataFrame:
        """Every value of sailed sections, from the inputs alone.

        ``edges`` needs ``voyage_index`` and ``edge_index``. ``trips`` holds one row per trip,
        indexed by ``voyage_index``, with the vessel class, appearance, cargo and loading ratios.
        """
        scenario = self.config["scenario"]
        net = self.network.table.iloc[edges["edge_index"].to_numpy()].reset_index(drop=True)
        trip = trips.loc[edges["voyage_index"].to_numpy()].reset_index(drop=True)
        out = pd.DataFrame(
            {
                "arc_id": net["arc_id"],
                "distance_km": net["distance_km"],
                "speed_km_per_h": net["speed_km_per_h"],
                "lock_count": net["lock_count"],
                "lock_time_h": net["lock_time_h"],
            }
        )
        hours = np.zeros((len(PENALTY_TYPES), len(edges)))
        sections = np.zeros(len(edges), dtype=bool)
        fuel_parts = []
        search_rate = np.full(len(edges), np.nan)
        edge_index = edges["edge_index"].to_numpy()
        waterway_class = np.asarray(self.network.cemt, dtype=object)
        for (vessel, loaded), rows in trip.groupby(["vessel_rws_class", "is_loaded"], sort=False):
            at = rows.index.to_numpy()
            profile, details = self.profile(str(vessel), bool(loaded))
            hours[:, at] = profile[:, edge_index[at]]
            sections[at] = np.isin(edge_index[at], list(details))
            own = str(self.reference.vessels.at[str(vessel), "cemt"])
            cemt = waterway_class[edge_index[at]]
            requested = np.where(pd.isna(cemt), own, cemt).astype(object)
            fuel = self.fuel_rates(str(vessel), requested, rows["loading_ratio"].to_numpy())
            fuel["requested_waterway"] = requested
            fuel.index = at
            fuel_parts.append(fuel)
            search_rate[at] = self.fuel_rates(
                str(vessel), requested, rows["routing_loading_ratio"].to_numpy()
            )["rate"].to_numpy()
        fuel = pd.concat(fuel_parts).sort_index() if fuel_parts else pd.DataFrame()
        for position, kind in enumerate(PENALTY_TYPES):
            out[f"penalty_{kind}_h"] = hours[position]
        out["penalty_total_h"] = hours.sum(axis=0)
        out["penalised_section"] = sections
        out["hourly_rate_eur_per_h"] = trip["hourly_rate_eur_per_h"]
        out["reported_time_h"] = out["distance_km"] / out["speed_km_per_h"] + out["lock_time_h"]
        out["distance_cost_eur"] = trip["maint_km"] * out["distance_km"]
        out["time_cost_eur"] = out["hourly_rate_eur_per_h"] * out["reported_time_h"]
        out["fuel_rate_l_per_km"] = fuel["rate"].to_numpy()
        idle_km = out["speed_km_per_h"] * scenario["idle_fuel_factor"] * out["lock_time_h"]
        out["fuel_l"] = out["fuel_rate_l_per_km"] * (out["distance_km"] + idle_km)
        out["fuel_cost_eur"] = out["fuel_l"] * scenario["fuel_price_eur_per_l"]
        out["reported_cost_eur"] = (
            out["distance_cost_eur"] + out["time_cost_eur"] + out["fuel_cost_eur"]
        )
        priced_penalty = out["hourly_rate_eur_per_h"] * out["penalty_total_h"]
        out["choice_cost_eur"] = out["reported_cost_eur"] + priced_penalty
        out["fuel_method"] = fuel["method"].to_numpy()
        out["fuel_confidence"] = fuel["confidence"].to_numpy()
        out["fuel_requested_waterway_cemt_class"] = fuel["requested_waterway"].to_numpy()
        out["fuel_selected_vessel_rws_class"] = fuel["selected_vessel"].to_numpy()
        out["fuel_selected_waterway_cemt_class"] = fuel["selected_waterway"].to_numpy()
        out["fuel_source_row_ids"] = fuel["row_ids"].to_numpy()
        out["fuel_proxy_capacity_scale"] = fuel["scale"].to_numpy()
        # What the route search adds up: time with penalties, or the choice cost with the
        # fuel of the rounded loading ratio.
        if self.metric == "travel_time":
            out["search_weight"] = out["reported_time_h"] + out["penalty_total_h"]
        else:
            search_fuel = search_rate * (out["distance_km"] + idle_km)
            out["search_weight"] = (
                out["distance_cost_eur"]
                + out["time_cost_eur"]
                + search_fuel * scenario["fuel_price_eur_per_l"]
                + priced_penalty
            )
        return out

    def search_weights(
        self, vessel: str, loaded: bool, appearance: str, ratio: float
    ) -> npt.NDArray[np.float64]:
        """The search weight of every network section for one group of trips."""
        count = len(self.network.table)
        row = self.rate_row(vessel, appearance)
        trips = pd.DataFrame(
            {
                "vessel_rws_class": [vessel],
                "is_loaded": [loaded],
                "loading_ratio": [ratio],
                "routing_loading_ratio": [ratio],
                "hourly_rate_eur_per_h": [np.nan if row is None else self.hourly_rate(row)],
                "maint_km": [np.nan if row is None else row["maint_km"]],
            }
        )
        edges = pd.DataFrame(
            {"voyage_index": np.zeros(count, dtype=int), "edge_index": np.arange(count)}
        )
        return self.expected_edges(edges, trips)["search_weight"].to_numpy()


# Reading -----------------------------------------------------------------------------------


def _read_source_rows(path: Path, config: Mapping[str, Any]) -> pd.DataFrame:
    """The trip register as text, with the period filter and the sample of the run."""
    frame = (
        pd.read_parquet(path).astype("string")
        if path.suffix.lower() == ".parquet"
        else pd.read_csv(path, dtype="string")
    )
    start, end = config.get("period_start"), config.get("period_end")
    if start is not None or end is not None:
        column = config["settings"].get("departure_column") or "Eerste_Tijdstip"
        times = pd.to_datetime(frame[column], errors="coerce")
        keep = times.notna()
        if start is not None:
            keep &= times >= pd.Timestamp(start)
        if end is not None:
            keep &= times < pd.Timestamp(end)
        frame = frame[keep]
    size = config.get("sample_size")
    if size is not None and size < len(frame):
        frame = frame.sample(n=size, random_state=config.get("sample_seed", 1))
    return frame


def _load(
    trips: Path, graph: Path, reference: Path, structures: Path | None, output_dir: Path
) -> _Run:
    meta_file = output_dir / "run_metadata.json"
    if not meta_file.is_file():
        raise ValidationError(f"{meta_file} not found: the audit reads the settings of the run")
    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if not meta.get("fuel_proxy_weights"):
        raise ValidationError(
            "run_metadata.json has no fuel_proxy_weights. The run predates that record. Run again."
        )
    config = meta["config"]
    if config.get("ivs_format", "extended_2026") != "extended_2026":
        raise ValidationError("The audit reads the extended_2026 trip layout only")
    return _Run(
        folder=output_dir,
        meta=meta,
        summary=json.loads((output_dir / "summary.json").read_text(encoding="utf-8")),
        network=_read_network(graph, structures, config["limit_rules"]),
        reference=_read_reference(reference),
        source_rows=_read_source_rows(trips, config),
        dataset=str(config.get("dataset_label") or trips.stem).strip(),
        voyages=pd.read_parquet(output_dir / "voyages.parquet"),
    )


# Checks ------------------------------------------------------------------------------------


def _numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce")


def _check_schema(run: _Run) -> None:
    c, v = run.checks, run.voyages
    c.fact(
        "A01",
        "voyages",
        "(all)",
        "column names and order are the documented ones",
        tuple(v.columns) == VOYAGE_COLUMNS,
        f"found {list(v.columns)}",
    )
    edge_names = tuple(pq.ParquetFile(run.folder / "voyage_edges.parquet").schema_arrow.names)
    c.fact(
        "A02",
        "voyage_edges",
        "(all)",
        "column names and order are the documented ones",
        edge_names == EDGE_COLUMNS,
        f"found {list(edge_names)}",
    )
    rejections = pd.read_csv(run.folder / "trip_rejections.csv")
    c.fact(
        "A03",
        "trip_rejections",
        "(all)",
        "column names and order are the documented ones",
        tuple(rejections.columns) == REJECTION_COLUMNS,
        f"found {list(rejections.columns)}",
    )
    c.fact(
        "A04",
        "summary.json",
        "(keys)",
        "holds exactly the documented keys",
        set(run.summary) == SUMMARY_KEYS,
        f"found {sorted(run.summary)}",
    )
    for number, name in enumerate(("status", "route_metric", "appearance"), start=5):
        allowed = ALLOWED_VALUES[name]
        c.add(
            f"A{number:02d}",
            "voyages",
            name,
            f"one of {sorted(allowed)}",
            ~v[name].fillna("").isin(allowed),
            v["trip_id"],
        )
    routed = v["status"] == "success"
    results = v[list(VOYAGE_RESULT_COLUMNS)]
    c.add(
        "A08",
        "voyages",
        "result columns",
        "all filled for a routed trip",
        results[routed].isna().any(axis=1),
        v.loc[routed, "trip_id"],
    )
    c.add(
        "A09",
        "voyages",
        "result columns",
        "all empty for a trip without a route",
        results[~routed].notna().any(axis=1),
        v.loc[~routed, "trip_id"],
    )
    inputs = [
        name
        for name in VOYAGE_COLUMNS[:24]
        if name not in ("vessel_rws_class", "loading_ratio", "routing_loading_ratio")
    ]
    c.add(
        "A10",
        "voyages",
        "trip columns",
        "filled for every trip, apart from the class of an unknown vessel and the ratio of a "
        "trip without usable cargo",
        v[inputs].isna().any(axis=1),
        v["trip_id"],
    )
    c.add(
        "A11",
        "voyages",
        "detail",
        "empty for a routed trip, a reason otherwise",
        (v["detail"].fillna("") == "") != routed,
        v["trip_id"],
    )
    numbers = v[
        [
            "cargo_t",
            "capacity_t",
            "distance_km",
            "reported_time_h",
            "fuel_l",
            "fixed_cost_eur",
            "reported_total_cost_eur",
            "penalty_total_h",
            "origin_snap_m",
            "destination_snap_m",
        ]
    ]
    c.add(
        "A12",
        "voyages",
        "amounts",
        "never negative",
        (numbers < 0).any(axis=1),
        v["trip_id"],
    )
    ratios = v[["loading_ratio", "routing_loading_ratio"]]
    c.add(
        "A13",
        "voyages",
        "loading_ratio, routing_loading_ratio",
        "between 0 and 1",
        ((ratios < 0) | (ratios > 1)).any(axis=1),
        v["trip_id"],
    )
    c.same(
        "A14",
        "voyages",
        "voyage_index",
        "counts the trips from 0 in file order",
        v["voyage_index"],
        np.arange(len(v)),
        v["trip_id"],
    )
    c.add("A15", "voyages", "trip_id", "unique", v["trip_id"].duplicated(keep=False), v["trip_id"])
    recorded = run.meta.get("input_sha256", {})
    c.fact(
        "A16",
        "run_metadata.json",
        "(keys)",
        "names the source commit, the fuel stand-in weights and a checksum per input file",
        {"source_revision", "fuel_proxy_weights", "config"} <= set(run.meta)
        and "package_version" not in run.meta
        and {"trips", "graph", "cost_rates", "fuel_observations", "vessel_references"}
        <= set(recorded),
        f"keys {sorted(run.meta)}, checksums {sorted(recorded)}",
    )


def _expected_trips(run: _Run) -> pd.DataFrame:
    """What every source row becomes, from the register alone: a trip, a rejection or neither."""
    config, frame = run.config, run.source_rows.reset_index(drop=True)
    text = {name: frame[name].astype("string") for name in frame.columns}
    year = _numeric(text["Jaar"])
    trip = text["Pseudo_ReisID"].str.strip()
    duplicate = frame.duplicated(["Jaar", "Pseudo_ReisID"], keep=False)
    whole_year = year.notna() & (year == year.round())
    bad_id = trip.isna() | (trip == "") | ~whole_year
    identifier = run.dataset + ":" + year.round().astype("Int64").astype("string") + ":" + trip

    ships = _numeric(text["Aantal_Schepen"])
    code = _numeric(text["v28_Beladingscode"])
    lading_text = text["Lading"]
    lading = _numeric(lading_text)
    unit = 0.001 if config["cargo_weight_unit"] == "kg" else 1.0
    empty_code = code == 1
    cargo = (lading * unit).where(lading_text.notna(), np.where(empty_code, 0.0, np.nan))
    segment = text["Segment"].str.strip().fillna("")
    known_segment = segment.str.casefold().isin(SEGMENT_APPEARANCE)
    capacity = _numeric(text["Laadvermogen"])
    vessel_text = text["SK_CODE"].str.strip()
    events = []
    for column, date_format in (
        ("Begindtijd_evenement", "%d%b%Y:%H:%M:%S"),
        ("Begintijd_evenement", None),
    ):
        if column in frame.columns:
            raw = text[column].str.strip()
            parsed = pd.to_datetime(raw, format=date_format, errors="coerce")
            events.append((raw.notna() & (raw != ""), parsed))
    bad_event = pd.Series(False, index=frame.index)
    for present, parsed in events:
        bad_event |= present & parsed.isna()
    if len(events) == 2:
        both = events[0][0] & events[1][0]
        bad_event |= both & (events[0][1] != events[1][1])

    reasons = {
        "trip id": bad_id,
        "Aantal_Schepen is not 1": ~(ships == 1),
        "v28_Beladingscode is not a whole number": ~(code.notna() & (code == code.round())),
        "Lading is not a number": lading_text.notna() & lading.isna(),
        "empty loading code with cargo": empty_code & (cargo > 0),
        "negative Lading": cargo < 0,
        "unknown Segment": (segment != "") & ~known_segment,
        "event times": bad_event,
        "SK_CODE missing": vessel_text.isna() | (vessel_text == ""),
        "UNLO_Herkomst missing": text["UNLO_Herkomst"].str.strip().fillna("") == "",
        "UNLO_Bestemming missing": text["UNLO_Bestemming"].str.strip().fillna("") == "",
        "Laadvermogen is not a number or negative": ~(capacity >= 0),
    }
    rejected = pd.Series(False, index=frame.index)
    why = pd.Series("", index=frame.index, dtype=object)
    for reason, mask in reasons.items():
        mask = mask.fillna(True).astype(bool)
        why = why.where(~(mask & ~rejected), reason)
        rejected |= mask

    out = pd.DataFrame(
        {
            "trip_id": identifier,
            "fate": np.where(duplicate, "duplicate", np.where(rejected, "rejected", "trip")),
            "rejection_reason": why,
            "source_vessel_class": vessel_text.map(_vessel_label, na_action="ignore"),
            "cargo_t": cargo.astype(float),
            "capacity_t": capacity.astype(float),
            "segment": segment,
        }
    )
    aliases = {_vessel_label(k): _vessel_label(v) for k, v in config["class_aliases"].items()}
    known = set(run.reference.vessels.index)
    resolved = out["source_vessel_class"].map(
        lambda label: aliases.get(label, label), na_action="ignore"
    )
    out["vessel_rws_class"] = resolved.where(resolved.isin(known), None)

    mapped = segment.str.casefold().map(SEGMENT_APPEARANCE)
    empty_trip = out["cargo_t"] == 0
    appearance = mapped.map(lambda pair: pair[0], na_action="ignore")
    source = mapped.map(lambda pair: pair[1], na_action="ignore")
    blank = segment == ""
    appearance = appearance.where(~blank, np.where(empty_trip, EMPTY_TRIP_APPEARANCE[0], ""))
    source = source.where(~blank, np.where(empty_trip, EMPTY_TRIP_APPEARANCE[1], ""))
    out["appearance"], out["appearance_source"] = appearance.fillna(""), source.fillna("")
    out["is_loaded"] = out["cargo_t"].isna() | (out["cargo_t"] > 0)

    no_appearance = out["appearance"] == ""
    no_cargo = out["cargo_t"].isna()
    no_capacity = ~empty_trip & ~(out["capacity_t"] > 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.minimum(1.0, out["cargo_t"] / out["capacity_t"])
    ratio = np.where(empty_trip, 0.0, ratio)
    unusable = no_appearance | no_cargo | no_capacity
    out["loading_ratio"] = np.where(unusable, np.nan, ratio)
    out["loading_ratio_source"] = np.where(
        unusable, "", np.where(empty_trip, "empty-trip", "derived:cargo_t/capacity_t")
    )
    step = config["settings"]["routing_ratio_step"]
    rounded = out["loading_ratio"].to_numpy(dtype=float).copy()
    if step is not None:
        positive = rounded > 0
        rounded[positive] = np.minimum(
            1.0, np.maximum(step, np.round(rounded[positive] / step) * step)
        )
    out["routing_loading_ratio"] = rounded
    column = config["settings"].get("departure_column")
    out["departure_time"] = (
        text[column].str.strip().fillna("") if column and column in frame.columns else ""
    )
    out["cost_problem"] = np.where(
        no_appearance,
        "no cargo appearance",
        np.where(
            no_cargo,
            "cargo weight missing for a loaded trip",
            np.where(no_capacity, "no loading ratio", ""),
        ),
    )
    for prefix, name in (("origin", "origin_column"), ("destination", "destination_column")):
        out[f"{prefix}_wkt"] = text[config["settings"][name]].str.strip()
    return out


def _snap(run: _Run, wkt: pd.Series) -> pd.DataFrame:
    """Nearest section of every point, then the nearer end of that section, in EPSG:3035."""
    net = run.network
    nodes = gpd.GeoSeries(gpd.points_from_xy(net.node_xy[:, 0], net.node_xy[:, 1]), crs="EPSG:4326")
    nodes = nodes.to_crs("EPSG:3035")
    xy = np.column_stack([nodes.x.to_numpy(), nodes.y.to_numpy()])
    u, v = net.table["u"].to_numpy(), net.table["v"].to_numpy()
    lines = gpd.GeoSeries(list(net.lines), crs="EPSG:4326").to_crs("EPSG:3035").to_numpy()
    for index, line in enumerate(lines):
        if line is None or line.is_empty:
            lines[index] = LineString([xy[u[index]], xy[v[index]]])
    cleaned = wkt.where(wkt.notna() & (wkt != ""), None).astype(object)
    points = gpd.GeoSeries.from_wkt(
        cleaned.to_numpy(), crs=run.config["settings"]["points_crs"], on_invalid="ignore"
    ).to_crs("EPSG:3035")
    valid = (points.notna() & ~points.is_empty).to_numpy()
    out = pd.DataFrame(
        {
            "node": np.full(len(wkt), -1),
            "snap_m": np.full(len(wkt), np.nan),
            "node_distance_m": np.full(len(wkt), np.nan),
            "runner_up_m": np.full(len(wkt), np.nan),
        }
    )
    if valid.any():
        geoms = points[valid].to_numpy()
        tree = STRtree(lines)
        (_, nearest), distance = tree.query_nearest(geoms, return_distance=True, all_matches=False)
        here = np.column_stack([shapely.get_x(geoms), shapely.get_y(geoms)])
        d_u = np.hypot(*(here - xy[u[nearest]]).T)
        d_v = np.hypot(*(here - xy[v[nearest]]).T)
        rows = out.index[valid]
        out.loc[rows, "node"] = np.where(d_u <= d_v, u[nearest], v[nearest])
        out.loc[rows, "snap_m"] = distance
        out.loc[rows, "node_distance_m"] = np.minimum(d_u, d_v)
    return out


def _check_trips(run: _Run) -> pd.DataFrame:
    """Compare the trip columns with the register. Return the expected trips in file order."""
    c, v = run.checks, run.voyages
    expected = _expected_trips(run)
    rejections = pd.read_csv(run.folder / "trip_rejections.csv", dtype="string")
    counts = expected["fate"].value_counts()
    c.fact(
        "B01",
        "voyages",
        "(rows)",
        "source rows = trips + rejected rows + rows of a repeated trip id",
        len(v) + len(rejections) + int(run.summary["excluded_duplicate_rows"]) == len(expected),
        f"{len(expected)} source rows, {len(v)} trips, {len(rejections)} rejections, "
        f"{run.summary['excluded_duplicate_rows']} duplicate rows",
    )
    c.fact(
        "B02",
        "summary.json",
        "excluded_duplicate_rows",
        "every row of a trip id that occurs more than once",
        int(run.summary["excluded_duplicate_rows"]) == int(counts.get("duplicate", 0)),
        f"output {run.summary['excluded_duplicate_rows']}, expected {counts.get('duplicate', 0)}",
    )
    predicted = set(expected.loc[expected["fate"] == "rejected", "trip_id"].dropna())
    listed = set(rejections["source_row_id"].dropna())
    odd = sorted(predicted ^ listed)
    c.fact(
        "B03",
        "trip_rejections",
        "source_row_id",
        "exactly the rows that break a validity rule of the register",
        len(odd) == 0 and len(rejections) == int(counts.get("rejected", 0)),
        f"{len(odd)} rows differ, first {odd[:3]}",
    )
    trips = expected[expected["fate"] == "trip"].reset_index(drop=True)
    if len(trips) != len(v):
        c.fact(
            "B04",
            "voyages",
            "trip_id",
            "the valid source rows in file order",
            False,
            f"{len(v)} trips in the output, {len(trips)} expected",
        )
        raise ValidationError("The trips of the output are not the valid rows of the register")
    labels = v["trip_id"]
    c.same(
        "B04",
        "voyages",
        "trip_id",
        "dataset label, year and trip id of the valid source rows, in file order",
        labels,
        trips["trip_id"],
        labels,
    )
    for number, (name, rule) in enumerate(
        (
            ("departure_time", "the departure column as written"),
            ("source_vessel_class", "SK_CODE in canonical letter case"),
            (
                "vessel_rws_class",
                "the class after the aliases, empty when no vessel reference has it",
            ),
            ("appearance", "from Segment, or overig for an empty trip without one"),
            ("appearance_source", "the rule that gave the appearance"),
            ("is_loaded", "cargo above zero, or cargo unknown"),
            ("loading_ratio_source", "empty-trip or derived:cargo_t/capacity_t"),
        ),
        start=5,
    ):
        c.same(
            f"B{number:02d}",
            "voyages",
            name,
            rule,
            v[name],
            trips[name].where(trips[name].notna(), None),
            labels,
        )
    c.close(
        "B12",
        "voyages",
        "cargo_t",
        "Lading in tonnes, 0 for an empty code without Lading",
        v["cargo_t"],
        trips["cargo_t"],
        labels,
    )
    c.close(
        "B13", "voyages", "capacity_t", "Laadvermogen", v["capacity_t"], trips["capacity_t"], labels
    )
    c.close(
        "B14",
        "voyages",
        "loading_ratio",
        "cargo_t / capacity_t, at most 1, 0 for an empty trip",
        v["loading_ratio"],
        trips["loading_ratio"],
        labels,
    )
    c.close(
        "B15",
        "voyages",
        "routing_loading_ratio",
        "loading_ratio rounded to routing_ratio_step, at least one step when loaded",
        v["routing_loading_ratio"],
        trips["routing_loading_ratio"],
        labels,
    )
    c.same(
        "B16",
        "voyages",
        "route_metric",
        "the metric of the run",
        v["route_metric"],
        run.metric,
        labels,
    )

    node_ids = np.asarray(run.network.node_ids, dtype=object)
    snap_limit = run.config["settings"]["max_snap_distance_m"]
    no_point = pd.Series(False, index=trips.index)
    too_far = pd.Series(False, index=trips.index)
    for number, prefix in ((17, "origin"), (21, "destination")):
        snap = _snap(run, trips[f"{prefix}_wkt"])
        trips[f"{prefix}_node"] = snap["node"]
        no_point |= snap["node"] < 0
        if snap_limit is not None:
            too_far |= snap["snap_m"] > snap_limit
        c.close(
            f"B{number}",
            "voyages",
            f"{prefix}_snap_m",
            "distance from the point to the nearest section, in EPSG:3035",
            v[f"{prefix}_snap_m"],
            snap["snap_m"],
            labels,
            atol=SNAP_TOLERANCE_M,
        )
        c.same(
            f"B{number + 1}",
            "voyages",
            f"{prefix}_node",
            "the nearer end of the nearest section",
            v[f"{prefix}_node"],
            snap["node"],
            labels,
        )
        c.close(
            f"B{number + 2}",
            "voyages",
            f"{prefix}_node_distance_m",
            "distance from the point to that node",
            v[f"{prefix}_node_distance_m"],
            snap["node_distance_m"],
            labels,
            atol=SNAP_TOLERANCE_M,
        )
        ids = np.where(
            v[f"{prefix}_node"] >= 0, node_ids[np.maximum(v[f"{prefix}_node"].to_numpy(), 0)], ""
        )
        c.same(
            f"B{number + 3}",
            "voyages",
            f"{prefix}_node_id",
            "the id of that node in the graph",
            v[f"{prefix}_node_id"],
            ids,
            labels,
        )

    has_rates = np.array(
        [
            isinstance(vessel, str) and run.rate_row(vessel, appearance) is not None
            for vessel, appearance in zip(
                trips["vessel_rws_class"], trips["appearance"], strict=False
            )
        ]
    )
    parts = run.network.components
    connected = (
        parts[np.maximum(trips["origin_node"], 0)]
        == parts[np.maximum(trips["destination_node"], 0)]
    )
    status = np.where(connected, "success", "no_path").astype(object)
    detail = np.where(connected, "", "no path in network").astype(object)
    no_rates = trips["vessel_rws_class"].notna() & (trips["appearance"] != "") & ~has_rates
    rate_detail = (
        "no cost rates for " + trips["vessel_rws_class"].astype(str) + "/" + trips["appearance"]
    )
    for mask, value, text in (
        (no_rates, "cost_fail", rate_detail),
        (trips["cost_problem"] != "", "cost_fail", trips["cost_problem"]),
        (
            trips["vessel_rws_class"].isna(),
            "vessel_fail",
            "no vessel reference for class " + trips["source_vessel_class"].astype(str),
        ),
        (too_far, "snap_fail", f"point further than {snap_limit} m from the network"),
        (no_point, "snap_fail", "missing origin or destination point"),
    ):
        status = np.where(mask, value, status)
        detail = np.where(mask, text, detail)
    trips["status"], trips["detail"] = status, detail
    c.same(
        "B25",
        "voyages",
        "status",
        "the first check that fails: point, vessel class, cost inputs, then a connected route",
        v["status"],
        status,
        labels,
    )
    starts_with = np.array(
        [str(a or "").startswith(str(e)) for a, e in zip(v["detail"], detail, strict=False)]
    )
    c.add(
        "B26",
        "voyages",
        "detail",
        "names the reason of the status",
        ~starts_with,
        [
            f"{t}: output {a!r}, expected {e!r}"
            for t, a, e in zip(labels, v["detail"], detail, strict=False)
        ],
    )
    sums = run.summary
    by_status = pd.Series(status).value_counts().to_dict()
    c.fact(
        "B27",
        "summary.json",
        "status_counts",
        "the number of trips per status",
        sums["status_counts"] == by_status and sums["trips"] == len(v),
        f"output {sums['status_counts']}, expected {by_status}",
    )
    missing = sorted(
        set(trips.loc[trips["vessel_rws_class"].isna(), "source_vessel_class"].dropna())
    )
    c.fact(
        "B28",
        "summary.json",
        "missing_vessel_classes",
        "the source classes without a vessel reference",
        sorted(sums["missing_vessel_classes"]) == missing,
        f"output {sums['missing_vessel_classes']}, expected {missing}",
    )
    c.fact(
        "B29",
        "summary.json",
        "trip_rejections",
        "the number of rejected rows",
        sums["trip_rejections"] == len(rejections),
        f"output {sums['trip_rejections']}, file {len(rejections)}",
    )
    net = run.network
    c.fact(
        "B30",
        "summary.json",
        "network_edges, network_nodes, network_components",
        "the size of the graph and its number of connected parts",
        (sums["network_edges"], sums["network_nodes"], sums["network_components"])
        == (len(net.table), len(net.node_ids), net.component_count),
        f"output {[sums[name] for name in SIZE_KEYS]}, expected "
        f"{[len(net.table), len(net.node_ids), net.component_count]}",
    )
    return trips


def _trip_table(run: _Run) -> pd.DataFrame:
    """Per trip, what the section formulas need. From the output trip columns checked above."""
    v = run.voyages
    table = v[
        [
            "voyage_index",
            "trip_id",
            "vessel_rws_class",
            "appearance",
            "is_loaded",
            "cargo_t",
            "loading_ratio",
            "routing_loading_ratio",
            "status",
        ]
    ].set_index("voyage_index")
    rows = [
        run.rate_row(vessel, appearance) if isinstance(vessel, str) else None
        for vessel, appearance in zip(table["vessel_rws_class"], table["appearance"], strict=False)
    ]
    cache: dict[int, tuple[float, float, float, float, str]] = {}
    values: list[tuple[float, float, float, float, str | None]] = []
    for row in rows:
        if row is None:
            values.append((np.nan, np.nan, np.nan, np.nan, None))
            continue
        if id(row) not in cache:
            cache[id(row)] = (
                run.hourly_rate(row),
                float(row["maint_km"]),
                float(row["load_t"] + row["unload_t"]),
                float(row["labor_wait_h"]),
                str(row["source"]),
            )
        values.append(cache[id(row)])
    extra = pd.DataFrame(
        values,
        index=table.index,
        columns=[
            "hourly_rate_eur_per_h",
            "maint_km",
            "handling_eur_per_t",
            "labor_wait_h",
            "cost_rate_source",
        ],
    )
    return pd.concat([table, extra], axis=1)


def _edge_batches(run: _Run) -> Iterator[pd.DataFrame]:
    file = pq.ParquetFile(run.folder / "voyage_edges.parquet")
    for batch in file.iter_batches(batch_size=BATCH_ROWS):
        yield batch.to_pandas()


EDGE_RULES = {
    "arc_id": "the two node ids of the section in the graph",
    "distance_km": "length_m of the section / 1000",
    "speed_km_per_h": "the first positive speed attribute of the section, 10 without one",
    "lock_count": "locks linked to the section code",
    "lock_time_h": "lock_passage_time_h x lock_count",
    "penalty_beam_h": "tightest beam limit not met: beam_h at a structure of a flat-beam "
    "country, else beam_abroad_h_per_m x metres over",
    "penalty_length_h": "length_h when the tightest length limit is not met",
    "penalty_draught_h": "draught_h when the tightest draught limit is not met",
    "penalty_air_draught_h": "air_draught_h when the tightest height limit is not met",
    "penalty_undetermined_h": "undetermined_h when a limit exists and the vessel value is unknown",
    "penalty_cemt_h": "cemt_h when the vessel class is above the waterway class",
    "penalty_sea_h": "sea_h on a section whose water name is a sea name",
    "penalty_weir_h": "weir_h on a section whose name or water name matches the weir pattern",
    "penalty_total_h": "sum of the eight penalty columns",
    "reported_time_h": "distance_km / speed_km_per_h + lock_time_h",
    "distance_cost_eur": "maint_km x distance_km",
    "time_cost_eur": "hourly rate x reported_time_h",
    "fuel_cost_eur": "fuel_l x fuel price",
    "reported_cost_eur": "distance_cost_eur + time_cost_eur + fuel_cost_eur",
    "choice_cost_eur": "reported_cost_eur + hourly rate x penalty_total_h",
    "fuel_l": "fuel_rate_l_per_km x (distance_km + speed_km_per_h x idle factor x lock_time_h)",
    "fuel_rate_l_per_km": "the fuel rows read at the loading ratio, between two waterway "
    "classes where needed, times the capacity scale",
    "fuel_method": "observed, loading_interpolated, waterway_interpolated, waterway_proxy or "
    "vessel_proxy, by how the rows were found",
    "fuel_confidence": "high for an own row, medium between two waterway classes, low for a "
    "borrowed class or waterway",
    "fuel_requested_waterway_cemt_class": "the class of the section, the vessel's own class "
    "where the section has none",
    "fuel_selected_vessel_rws_class": "the vessel class itself, or its nearest class with "
    "fuel rows",
    "fuel_selected_waterway_cemt_class": "the requested class, or the nearest class with a row",
    "fuel_source_row_ids": "the source_row_id of the rows read",
    "fuel_proxy_capacity_scale": "capacity of the class / capacity of the stand-in, to the "
    "recorded exponent. Empty for an own row",
}
_TEXT_EDGE_COLUMNS = {
    "arc_id",
    "fuel_method",
    "fuel_confidence",
    "fuel_requested_waterway_cemt_class",
    "fuel_selected_vessel_rws_class",
    "fuel_selected_waterway_cemt_class",
    "fuel_source_row_ids",
}
TRIP_SUMS = (
    "distance_km",
    "reported_time_h",
    "fuel_l",
    "distance_cost_eur",
    "time_cost_eur",
    "fuel_cost_eur",
    "reported_cost_eur",
    "choice_cost_eur",
    "penalty_total_h",
    "lock_count",
    "search_weight",
)


def _check_edges(run: _Run, trips: pd.DataFrame, traced: set[int]) -> dict[str, Any]:
    """Compare every sailed section with the inputs. Return sums and the routes to search."""
    c = run.checks
    count_trips, count_edges = len(trips), len(run.network.table)
    sums = {name: np.zeros(count_trips) for name in TRIP_SUMS}
    n_edges = np.zeros(count_trips, dtype=np.int64)
    sections = np.zeros(count_trips, dtype=np.int64)
    worst = np.full(count_trips, -1, dtype=np.int64)
    used = {
        name: np.zeros(count_edges)
        for name in (*INTENSITY_SUMS, "trip_count", "trip_count_empty", "cargo_t")
    }
    met: dict[tuple[str, bool, int], list[float]] = defaultdict(lambda: [0, 0.0])
    node_position = {node: index for index, node in enumerate(run.network.node_ids)}
    chain: list[npt.NDArray[np.int64]] = []
    routes: dict[int, list[int]] = defaultdict(list)
    penalty_rows: list[tuple[Any, ...]] = []
    keys: dict[tuple[str, bool], npt.NDArray[np.int64]] = {}
    row_number = 0
    for batch in _edge_batches(run):
        labels = batch["trip_id"].astype(str) + " seq " + batch["seq"].astype(str)
        index = batch["voyage_index"].to_numpy()
        info = trips.loc[index]
        for number, name in enumerate(("trip_id", "vessel_rws_class", "is_loaded"), start=1):
            c.same(
                f"C0{number}",
                "voyage_edges",
                name,
                "repeated from the trip",
                batch[name],
                info[name].to_numpy(),
                labels,
            )
        c.close(
            "C04",
            "voyage_edges",
            "cargo_t",
            "repeated from the trip",
            batch["cargo_t"],
            info["cargo_t"].to_numpy(),
            labels,
        )
        c.add(
            "C05",
            "voyage_edges",
            "(rows)",
            "only routed trips have sailed sections",
            (info["status"] != "success").to_numpy(),
            labels,
        )
        expected = run.expected_edges(batch[["voyage_index", "edge_index"]], trips)
        for number, (name, rule) in enumerate(EDGE_RULES.items(), start=6):
            check = c.same if name in _TEXT_EDGE_COLUMNS or name == "lock_count" else c.close
            check(f"C{number:02d}", "voyage_edges", name, rule, batch[name], expected[name], labels)
        c.add(
            f"C{6 + len(EDGE_RULES):02d}",
            "voyage_edges",
            "(all but fuel_proxy_capacity_scale)",
            "never empty",
            batch.drop(columns="fuel_proxy_capacity_scale").isna().any(axis=1),
            labels,
        )

        edge = batch["edge_index"].to_numpy()
        for name in TRIP_SUMS:
            sums[name] += np.bincount(
                index, weights=expected[name].to_numpy(dtype=float), minlength=count_trips
            )
        n_edges += np.bincount(index, minlength=count_trips)
        sections += np.bincount(
            index,
            weights=expected["penalised_section"].to_numpy(dtype=float),
            minlength=count_trips,
        ).astype(np.int64)
        rank = expected["fuel_confidence"].map(CONFIDENCE_ORDER.index).to_numpy()
        np.maximum.at(worst, index, rank)
        for name in INTENSITY_SUMS:
            used[name] += np.bincount(
                edge, weights=batch[name].to_numpy(dtype=float), minlength=count_edges
            )
        used["trip_count"] += np.bincount(edge, minlength=count_edges)
        used["trip_count_empty"] += np.bincount(
            edge,
            weights=(~batch["is_loaded"].to_numpy(dtype=bool)).astype(float),
            minlength=count_edges,
        )
        used["cargo_t"] += np.bincount(
            edge, weights=batch["cargo_t"].to_numpy(dtype=float), minlength=count_edges
        )
        grouped = batch.groupby(["vessel_rws_class", "is_loaded", "edge_index"], sort=False)[
            "cargo_t"
        ].agg(["size", "sum"])
        for key, size, cargo in zip(grouped.index, grouped["size"], grouped["sum"], strict=False):
            entry = met[(str(key[0]), bool(key[1]), int(key[2]))]
            entry[0] += int(size)
            entry[1] += float(cargo)
        chain.append(
            np.column_stack(
                [
                    index,
                    batch["seq"].to_numpy(),
                    batch["from_node"].map(node_position).fillna(-1).to_numpy(dtype=np.int64),
                    batch["to_node"].map(node_position).fillna(-1).to_numpy(dtype=np.int64),
                    edge,
                    np.arange(row_number, row_number + len(batch)),
                ]
            )
        )
        row_number += len(batch)
        # Every unmet limit and preference on a sailed section, in sailing order.
        states = pd.DataFrame(
            {"v": info["vessel_rws_class"].to_numpy(), "l": info["is_loaded"].to_numpy(dtype=bool)}
        )
        seqs = batch["seq"].to_numpy()
        groups: dict[Any, Any] = states.groupby(["v", "l"], sort=False).indices
        for group, rows in groups.items():
            state = (str(group[0]), bool(group[1]))
            details = run.profile(*state)[1]
            if state not in keys:
                keys[state] = np.fromiter(details, dtype=np.int64, count=len(details))
            for r in rows[np.isin(edge[rows], keys[state])]:
                for item in details[int(edge[r])]:
                    penalty_rows.append((int(index[r]), int(seqs[r]), int(edge[r]), *item))
        if traced:
            keep = np.isin(index, list(traced))
            for trip_index, edge_index in zip(index[keep], edge[keep], strict=False):
                routes[int(trip_index)].append(int(edge_index))
    return {
        "sums": sums,
        "n_edges": n_edges,
        "sections": sections,
        "worst": worst,
        "used": used,
        "met": met,
        "chain": np.vstack(chain) if chain else np.zeros((0, 6), dtype=np.int64),
        "routes": routes,
        "penalty_rows": penalty_rows,
    }


def _check_routes(run: _Run, found: Mapping[str, Any]) -> None:
    """The sailed sections of a trip form one connected route from origin to destination."""
    c, v, chain = run.checks, run.voyages, found["chain"]
    trip, seq, start, end, edge = (chain[:, i] for i in range(5))
    labels = (
        v["trip_id"].to_numpy()[trip].astype(str) + " seq " + seq.astype(str) if len(chain) else []
    )
    first = np.ones(len(chain), dtype=bool)
    first[1:] = trip[1:] != trip[:-1]
    last = np.ones(len(chain), dtype=bool)
    last[:-1] = trip[:-1] != trip[1:]
    position = np.arange(len(chain)) - np.maximum.accumulate(
        np.where(first, np.arange(len(chain)), 0)
    )
    c.add(
        "G01",
        "voyage_edges",
        "seq",
        "counts the sections of a trip from 0, in sailing order",
        seq != position,
        labels,
    )
    c.add(
        "G02",
        "voyage_edges",
        "(rows)",
        "ordered by trip, each trip in one block",
        np.r_[False, trip[1:] < trip[:-1]] if len(chain) else [],
        labels,
    )
    u, w = run.network.table["u"].to_numpy()[edge], run.network.table["v"].to_numpy()[edge]
    c.add(
        "G03",
        "voyage_edges",
        "from_node, to_node",
        "the two ends of the section, in sailing direction",
        ~(((start == u) & (end == w)) | ((start == w) & (end == u))),
        labels,
    )
    joined = np.ones(len(chain), dtype=bool)
    joined[1:] = first[1:] | (start[1:] == end[:-1])
    c.add("G04", "voyage_edges", "from_node", "the to_node of the section before", ~joined, labels)
    origin, destination = v["origin_node"].to_numpy()[trip], v["destination_node"].to_numpy()[trip]
    c.add(
        "G05",
        "voyage_edges",
        "from_node",
        "the first section starts at the origin node of the trip",
        first & (start != origin),
        labels,
    )
    c.add(
        "G06",
        "voyage_edges",
        "to_node",
        "the last section ends at the destination node of the trip",
        last & (end != destination),
        labels,
    )


def _check_trip_results(run: _Run, trips: pd.DataFrame, found: Mapping[str, Any]) -> None:
    c, v = run.checks, run.voyages
    scenario = run.config["scenario"]
    routed = (v["status"] == "success").to_numpy()
    labels = v.loc[routed, "trip_id"]
    out = v[routed]
    sums = {name: values[routed] for name, values in found["sums"].items()}
    info = trips[routed]
    loaded = info["is_loaded"].to_numpy(dtype=bool)
    fixed = np.where(
        loaded,
        info["handling_eur_per_t"] * info["cargo_t"]
        + info["labor_wait_h"] * scenario["cargo_waiting_time_h"],
        0.0,
    )
    reported = sums["reported_cost_eur"] + fixed
    choice = sums["choice_cost_eur"] + fixed
    worst = found["worst"][routed]
    confidence = np.where(
        worst >= 0, np.asarray(CONFIDENCE_ORDER, dtype=object)[np.maximum(worst, 0)], ""
    )
    numbers = (
        ("n_edges", "number of sailed sections", found["n_edges"][routed]),
        ("distance_km", "sum of distance_km over the sections", sums["distance_km"]),
        ("reported_time_h", "sum of reported_time_h over the sections", sums["reported_time_h"]),
        (
            "choice_time_h",
            "reported_time_h + penalty_total_h",
            sums["reported_time_h"] + sums["penalty_total_h"],
        ),
        ("fuel_l", "sum of fuel_l over the sections", sums["fuel_l"]),
        ("lock_passages", "sum of lock_count over the sections", sums["lock_count"]),
        ("distance_cost_eur", "sum over the sections", sums["distance_cost_eur"]),
        ("time_cost_eur", "sum over the sections", sums["time_cost_eur"]),
        ("fuel_cost_eur", "sum over the sections", sums["fuel_cost_eur"]),
        (
            "fixed_cost_eur",
            "(load_t + unload_t) x cargo_t + labor_wait_h x waiting time, 0 for an empty trip",
            fixed,
        ),
        (
            "reported_total_cost_eur",
            "the three cost parts of the sections + fixed_cost_eur, added once",
            reported,
        ),
        (
            "choice_total_cost_eur",
            "reported_total_cost_eur + hourly rate x penalty_total_h",
            choice,
        ),
        ("total_cost_eur", "equal to choice_total_cost_eur", choice),
        ("penalty_total_h", "sum of penalty_total_h over the sections", sums["penalty_total_h"]),
        (
            "penalised_section_count",
            "sections with at least one unmet limit or preference",
            found["sections"][routed],
        ),
        (
            "route_weight",
            "sum over the sections of what the search minimises, at the rounded loading ratio",
            sums["search_weight"],
        ),
    )
    for number, (name, rule, expected) in enumerate(numbers, start=1):
        c.close(f"E{number:02d}", "voyages", name, rule, out[name], expected, labels)
    c.same(
        "E17",
        "voyages",
        "fuel_lowest_confidence",
        "the weakest fuel_confidence on the route, empty without a section",
        out["fuel_lowest_confidence"],
        confidence,
        labels,
    )
    c.same(
        "E18",
        "voyages",
        "cost_rate_source",
        "the source label of the cost-rate row",
        out["cost_rate_source"],
        info["cost_rate_source"].to_numpy(),
        labels,
    )
    c.close(
        "E19",
        "voyages",
        "total_cost_eur",
        "identical to choice_total_cost_eur in the same row",
        out["total_cost_eur"],
        out["choice_total_cost_eur"],
        labels,
    )
    parts = (
        out["distance_cost_eur"]
        + out["time_cost_eur"]
        + out["fuel_cost_eur"]
        + out["fixed_cost_eur"]
    )
    c.close(
        "E20",
        "voyages",
        "reported_total_cost_eur",
        "the four cost columns of the same row add up to it",
        out["reported_total_cost_eur"],
        parts,
        labels,
    )
    none = out["penalty_total_h"] == 0
    c.close(
        "E21",
        "voyages",
        "choice_total_cost_eur",
        "equal to reported_total_cost_eur without a penalty",
        out.loc[none, "choice_total_cost_eur"],
        out.loc[none, "reported_total_cost_eur"],
        labels[none],
    )


def _pair_lookup(net: _Network) -> dict[tuple[int, int], int]:
    """Section position by its two node positions, in edge order."""
    pairs = zip(net.table["u"].tolist(), net.table["v"].tolist(), strict=True)
    return {(min(a, b), max(a, b)): index for index, (a, b) in enumerate(pairs)}


def _check_shortest(run: _Run, found: Mapping[str, Any], sample: Sequence[int]) -> None:
    """No other route is cheaper: an independent shortest-path search per trip."""
    c, net = run.checks, run.network
    if not len(sample):
        return
    chosen = run.voyages.loc[list(sample)]
    lookup = _pair_lookup(net)
    pairs = list(lookup)
    graph = nx.Graph()
    graph.add_nodes_from(range(len(net.node_ids)))
    keys = ["vessel_rws_class", "is_loaded"]
    if run.metric == "travel_cost_eur":
        keys += ["appearance", "routing_loading_ratio"]
    labels, reported, best, along, same = [], [], [], [], []
    for key, group in chosen.groupby(keys, sort=True):
        first = group.iloc[0]
        weights = np.maximum(
            run.search_weights(
                str(key[0]),
                bool(key[1]),
                str(first["appearance"]),
                float(first["routing_loading_ratio"]),
            ),
            1e-12,
        )
        graph.add_weighted_edges_from(
            (a, b, weight) for (a, b), weight in zip(pairs, weights.tolist(), strict=True)
        )
        for origin, rows in group.groupby("origin_node", sort=True):
            distance, paths = nx.single_source_dijkstra(graph, origin, weight="weight")
            sampled: Any = rows.itertuples()
            for row in sampled:
                route = found["routes"].get(int(row.voyage_index), [])
                nodes = paths[int(row.destination_node)]
                searched = [
                    lookup[(min(a, b), max(a, b))]
                    for a, b in zip(nodes[:-1], nodes[1:], strict=True)
                ]
                labels.append(row.trip_id)
                reported.append(row.route_weight)
                best.append(distance[int(row.destination_node)])
                along.append(float(weights[route].sum()) if route else 0.0)
                same.append(searched == route)
    c.close(
        "G07",
        "voyages",
        "route_weight",
        "the smallest total any route between the two nodes can have, by an independent search",
        reported,
        best,
        labels,
    )
    c.close(
        "G08",
        "voyage_edges",
        "(route)",
        "the sailed route has that smallest total",
        along,
        best,
        labels,
    )
    other = len(same) - sum(same)
    c.fact(
        "G09",
        "voyage_edges",
        "(route)",
        "note: trips whose route differs from the independent search while the total is equal",
        True,
        f"{other} of {len(same)} trips",
    )
    c.rows["G09"]["worst_example"] = f"{other} of {len(same)} trips"


def _check_aggregates(run: _Run, found: Mapping[str, Any]) -> None:
    """Sums per section, the map layers and the totals of the run."""
    c, v, net, used = run.checks, run.voyages, run.network.table, found["used"]
    intensity = gpd.read_parquet(run.folder / "intensity.geoparquet")
    c.fact(
        "H01",
        "intensity",
        "(all)",
        "column names and order are the documented ones",
        tuple(intensity.columns) == INTENSITY_COLUMNS,
        f"found {list(intensity.columns)}",
    )
    index = intensity["edge_index"].to_numpy()
    labels = intensity["arc_id"]
    expected_edges = np.flatnonzero(used["trip_count"] > 0)
    c.fact(
        "H02",
        "intensity",
        "edge_index",
        "one row for every section that a routed trip sails, and no other",
        sorted(index.tolist()) == expected_edges.tolist(),
        f"{len(index)} rows, {len(expected_edges)} used sections",
    )
    static = (
        ("arc_id", net["arc_id"]),
        ("section_code", net["section_code"]),
        ("name", net["name"]),
        ("cemt_class", net["cemt_class"].fillna("")),
    )
    for number, (name, values) in enumerate(static, start=3):
        c.same(
            f"H{number:02d}",
            "intensity",
            name,
            "the attribute of the section in the graph",
            intensity[name].fillna(""),
            values.to_numpy()[index],
            labels,
        )
    c.close(
        "H07",
        "intensity",
        "length_km",
        "length_m of the section / 1000",
        intensity["length_km"],
        net["distance_km"].to_numpy()[index],
        labels,
    )
    c.close(
        "H08",
        "intensity",
        "lock_count",
        "locks linked to the section code",
        intensity["lock_count"],
        net["lock_count"].to_numpy()[index],
        labels,
    )
    sums = ("trip_count", "trip_count_empty", "cargo_t", *INTENSITY_SUMS)
    for number, name in enumerate(sums, start=9):
        rule = {
            "trip_count": "number of routed trips over the section",
            "trip_count_empty": "the empty trips among them",
        }.get(name, f"sum of {name} of the sailed-section rows of the section")
        c.close(
            f"H{number:02d}", "intensity", name, rule, intensity[name], used[name][index], labels
        )
    c.add(
        "H27",
        "intensity",
        "(all)",
        "never empty",
        intensity.drop(columns="geometry").isna().any(axis=1) | intensity.geometry.is_empty,
        labels,
    )
    routed = v[v["status"] == "success"]
    totals = ("reported_time_h", "distance_cost_eur", "time_cost_eur", "fuel_cost_eur", "fuel_l")
    c.close(
        "H28",
        "intensity",
        ", ".join(totals),
        "the total over all sections equals the total over all trips",
        [intensity[name].sum() for name in totals],
        [routed[name].sum() for name in totals],
        totals,
    )
    c.close(
        "H29",
        "intensity",
        "reported_cost_eur",
        "the total over all sections equals reported_total_cost_eur - fixed_cost_eur over all "
        "trips",
        [intensity["reported_cost_eur"].sum()],
        [(routed["reported_total_cost_eur"] - routed["fixed_cost_eur"]).sum()],
        ["total"],
    )

    gpkg = run.folder / "assignment.gpkg"
    layers = set(gpd.list_layers(gpkg)["name"]) if gpkg.is_file() else set()
    if "intensity" in layers:
        layer = gpd.read_file(gpkg, layer="intensity").set_index("edge_index").loc[index]
        numbers = [name for name in INTENSITY_COLUMNS if name in sums or name == "length_km"]
        c.close(
            "H30",
            "assignment.gpkg intensity",
            "(numbers)",
            "the same values as intensity.geoparquet",
            layer[numbers].to_numpy(dtype=float).ravel(),
            intensity[numbers].to_numpy(dtype=float).ravel(),
            np.repeat(labels.to_numpy(), len(numbers)),
        )
    else:
        c.fact("H30", "assignment.gpkg intensity", "(layer)", "present", len(index) == 0, "missing")

    expected: dict[tuple[Any, ...], list[Any]] = {}
    for (vessel, loaded, edge), (count, cargo) in found["met"].items():
        for kind, structure, structure_type, limit, hours, source, _ in run.profile(vessel, loaded)[
            1
        ].get(edge, ()):
            key = (
                edge,
                kind,
                structure,
                structure_type,
                None if limit is None else round(limit, 9),
                round(hours, 9),
                source,
            )
            entry = expected.setdefault(key, [0, 0.0, set()])
            entry[0] += count
            entry[1] += cargo
            entry[2].add(vessel)
    if "penalised_edges" in layers:
        layer = gpd.read_file(gpkg, layer="penalised_edges")
        c.fact(
            "H31",
            "assignment.gpkg penalised_edges",
            "(all)",
            "column names and order are the documented ones",
            tuple(layer.columns) == PENALISED_COLUMNS,
            f"found {list(layer.columns)}",
        )
        keys = [
            (
                int(row.edge_index),
                row.penalty_type,
                _text(row.structure_id),
                _text(row.structure_type),
                None if pd.isna(row.limit_m) else round(float(row.limit_m), 9),
                round(float(row.penalty_h), 9),
                row.source,
            )
            for row in layer.itertuples()
        ]
        names = [f"section {key[0]} {key[1]} {key[2]}" for key in keys]
        odd = sorted(map(str, set(keys) ^ set(expected)))
        c.fact(
            "H32",
            "assignment.gpkg penalised_edges",
            "edge_index, penalty_type, structure_id, structure_type, limit_m, penalty_h, source",
            "one row per section and unmet limit or preference that a routed trip met",
            not odd and len(keys) == len(set(keys)),
            f"{len(odd)} rows differ, first {odd[:2]}",
        )
        known = [key in expected for key in keys]
        blank: list[Any] = [0, 0.0, set()]
        match = [expected.get(key, blank) for key in keys]
        c.same(
            "H33",
            "assignment.gpkg penalised_edges",
            "trips",
            "number of routed trips that met it",
            layer["trips"],
            [m[0] for m in match],
            names,
        )
        c.close(
            "H34",
            "assignment.gpkg penalised_edges",
            "cargo_t",
            "their cargo",
            layer["cargo_t"],
            [m[1] for m in match],
            names,
        )
        c.same(
            "H35",
            "assignment.gpkg penalised_edges",
            "vessel_classes",
            "their vessel classes, in alphabetical order",
            layer["vessel_classes"],
            [",".join(sorted(m[2])) for m in match],
            names,
        )
        where = layer["edge_index"].to_numpy()
        for number, name in enumerate(("arc_id", "section_code", "name"), start=36):
            c.same(
                f"H{number}",
                "assignment.gpkg penalised_edges",
                name,
                "the attribute of the section in the graph",
                layer[name].fillna(""),
                net[name].to_numpy()[where],
                names,
            )
        del known
    else:
        c.fact(
            "H32",
            "assignment.gpkg penalised_edges",
            "(layer)",
            "present when a routed trip met an unmet limit or preference",
            not expected,
            f"missing, {len(expected)} rows expected",
        )


# Public functions --------------------------------------------------------------------------


def _limit_text(rows: pd.DataFrame) -> str:
    texts: dict[str, None] = {}
    for kind, structure, limit in zip(
        rows["penalty_type"], rows["structure_id"], rows["limit_m"], strict=True
    ):
        texts.setdefault(
            f"{kind} {structure}".strip() + ("" if pd.isna(limit) else f" {limit:g} m"), None
        )
    return "; ".join(texts)


def _check_penalties(run: _Run, found: Mapping[str, Any]) -> None:
    """The penalty table per trip and section, and the summary per penalised trip."""
    c, v, net = run.checks, run.voyages.set_index("voyage_index", drop=False), run.network.table
    file = run.folder / "voyage_penalties.parquet"
    if not file.is_file():
        c.fact("P01", "voyage_penalties", "(file)", "present", False, "missing")
        return
    out = pd.read_parquet(file)
    c.fact(
        "P01",
        "voyage_penalties",
        "(all)",
        "column names and order are the documented ones",
        tuple(out.columns) == TRIP_PENALTY_COLUMNS,
        f"found {list(out.columns)}",
    )
    names = [
        "voyage_index",
        "seq",
        "edge_index",
        "penalty_type",
        "structure_id",
        "structure_type",
        "limit_m",
        "penalty_h",
        "source",
        "required_m",
    ]
    made = pd.DataFrame(found["penalty_rows"], columns=names)
    for name in ("limit_m", "penalty_h", "required_m"):
        made[name] = pd.to_numeric(made[name], errors="coerce").astype(float)
    exp = made.copy()
    trip = v.loc[exp["voyage_index"].to_numpy()]
    exp["trip_id"] = trip["trip_id"].to_numpy()
    exp["vessel_rws_class"] = trip["vessel_rws_class"].to_numpy()
    exp["is_loaded"] = trip["is_loaded"].to_numpy(dtype=bool)
    for name in ("arc_id", "section_code", "name"):
        exp[name] = net[name].to_numpy()[exp["edge_index"].to_numpy(dtype=np.int64)]
    order = ["voyage_index", "seq", "penalty_type", "structure_id"]
    exp = exp.sort_values(order, ignore_index=True)
    got = out.sort_values(order, ignore_index=True)
    same_rows = len(got) == len(exp) and all(
        got[k].astype(str).tolist() == exp[k].astype(str).tolist() for k in order
    )
    c.fact(
        "P02",
        "voyage_penalties",
        "voyage_index, seq, penalty_type, structure_id",
        "one row per routed trip, sailed section and unmet limit or preference, also at 0 h",
        same_rows,
        f"{len(got)} rows, {len(exp)} expected",
    )
    if same_rows:
        labels = got["trip_id"].astype(str) + " seq " + got["seq"].astype(str)
        rules = {
            "trip_id": "the trip",
            "edge_index": "the sailed section",
            "arc_id": "the two node ids of the section",
            "section_code": "the section code in the graph",
            "name": "the section name in the graph",
            "structure_type": "waterway, lock or bridge of the tightest limit",
            "required_m": "vessel value plus margin, empty for an unknown value or a preference",
            "limit_m": "the tightest limit, empty for a preference",
            "penalty_h": "the penalty hours of this limit for this vessel",
            "source": "where the limit comes from",
            "vessel_rws_class": "repeated from the trip",
            "is_loaded": "repeated from the trip",
        }
        for number, (name, rule) in enumerate(rules.items(), start=3):
            check = c.close if name in ("required_m", "limit_m", "penalty_h") else c.same
            check(f"P{number:02d}", "voyage_penalties", name, rule, got[name], exp[name], labels)

    file = run.folder / "penalised_voyages.csv"
    if not file.is_file():
        c.fact("P20", "penalised_voyages", "(file)", "present", False, "missing")
        return
    table = pd.read_csv(file, dtype={"trip_id": str, "limits_with_penalty": str})
    c.fact(
        "P20",
        "penalised_voyages",
        "(all)",
        "column names and order are the documented ones",
        tuple(table.columns) == PENALISED_TRIP_COLUMNS,
        f"found {list(table.columns)}",
    )
    chosen = v[(v["status"] == "success") & (v["penalty_total_h"] > 0)]
    rows_ok = table["voyage_index"].tolist() == chosen["voyage_index"].tolist()
    c.fact(
        "P21",
        "penalised_voyages",
        "voyage_index",
        "every routed trip with penalty hours, in trip order",
        rows_ok,
        f"{len(table)} rows, {len(chosen)} expected",
    )
    if not rows_ok:
        return
    labels = table["trip_id"]
    copied = (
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
        "penalty_total_h",
        "reported_total_cost_eur",
        "choice_total_cost_eur",
    )
    number = 22
    for name in copied:
        expected = chosen[name]
        if name == "departure_time":
            c.same(
                f"P{number}",
                "penalised_voyages",
                name,
                "repeated from voyages",
                table[name].fillna("").astype(str),
                expected.fillna("").astype(str),
                labels,
            )
        elif name in ("trip_id", "vessel_rws_class", "appearance", "is_loaded"):
            c.same(
                f"P{number}",
                "penalised_voyages",
                name,
                "repeated from voyages",
                table[name],
                expected.to_numpy(),
                labels,
            )
        else:
            c.close(
                f"P{number}",
                "penalised_voyages",
                name,
                "repeated from voyages",
                table[name],
                expected.to_numpy(),
                labels,
            )
        number += 1
    paid = made[made["penalty_h"] > 0]
    hours = paid.pivot_table(
        index="voyage_index", columns="penalty_type", values="penalty_h", aggfunc="sum"
    )
    index = chosen["voyage_index"].to_numpy()
    for kind in PENALTY_TYPES_FOR_COLUMNS:
        summed: Any = (
            hours[kind].reindex(index).fillna(0.0) if kind in hours else np.zeros(len(index))
        )
        c.close(
            f"P{number}",
            "penalised_voyages",
            f"penalty_{kind}_h",
            f"sum of the {kind.replace('_', ' ')} penalty hours over the trip's sections",
            table[f"penalty_{kind}_h"],
            np.asarray(summed, dtype=float),
            labels,
        )
        number += 1
    grouped = paid.groupby("voyage_index")
    c.same(
        f"P{number}",
        "penalised_voyages",
        "sections_with_penalty_hours",
        "sections of the trip with at least one penalty hour",
        table["sections_with_penalty_hours"],
        grouped["seq"].nunique().reindex(index).fillna(0).astype(np.int64).to_numpy(),
        labels,
    )
    c.close(
        f"P{number + 1}",
        "penalised_voyages",
        "penalty_cost_eur",
        "choice_total_cost_eur - reported_total_cost_eur: the penalty hours priced",
        table["penalty_cost_eur"],
        (chosen["choice_total_cost_eur"] - chosen["reported_total_cost_eur"]).to_numpy(),
        labels,
    )
    texts = {int(cast(Any, k)): _limit_text(rows) for k, rows in grouped}
    c.same(
        f"P{number + 2}",
        "penalised_voyages",
        "limits_with_penalty",
        "each limit or preference with penalty hours, in sailing order",
        table["limits_with_penalty"].fillna(""),
        [texts.get(int(k), "") for k in index],
        labels,
    )


def _route_sample(run: _Run, size: int | None, seed: int) -> list[int]:
    routed = run.voyages.index[run.voyages["status"] == "success"].to_numpy()
    if size is None or size >= len(routed):
        return [int(i) for i in routed]
    chosen = np.random.default_rng(seed).choice(routed, size=size, replace=False)
    return sorted(int(i) for i in chosen)


def audit_assignment_outputs(
    trips: str | Path,
    graph: str | Path,
    reference: str | Path,
    output_dir: str | Path,
    structures: str | Path | None = None,
    *,
    route_sample: int | None = None,
    seed: int = 0,
) -> pd.DataFrame:
    """Recompute every output column of a run from its input files. One row per check.

    The four inputs are those the run read. ``output_dir`` is the folder the run wrote, with
    its ``run_metadata.json``, from which the settings are taken.

    Every column is recomputed for every row. The independent shortest-path search is the one
    slow check: ``route_sample`` limits it to that many routed trips, drawn with ``seed``.
    ``None`` searches for every routed trip.

    A check has passed when ``rows_failed`` is 0. ``largest_deviation`` is the largest
    difference between an output and its expected number, and ``worst_example`` names a row.
    """
    run = _load(
        Path(trips),
        Path(graph),
        Path(reference),
        None if structures is None else Path(structures),
        Path(output_dir),
    )
    if "simulation" in run.summary:
        # Simulated lock times replace the fixed passage time and reroutes leave the cheapest
        # free-flow route, so the rules below do not hold. Nothing is reported as checked.
        run.checks.fact(
            "A00",
            "summary.json",
            "simulation",
            "a run without the lock simulation: the audit does not cover simulated runs",
            False,
            "this run was made with the lock simulation",
        )
        return run.checks.table()
    _check_schema(run)
    edge_names = set(pq.ParquetFile(run.folder / "voyage_edges.parquet").schema_arrow.names)
    if not set(EDGE_COLUMNS) <= edge_names or not set(VOYAGE_COLUMNS) <= set(run.voyages):
        # Output of an older version: a column the rules need is missing. A01 or A02 says which.
        return run.checks.table()
    try:
        _check_trips(run)
    except ValidationError:
        return run.checks.table()
    table = _trip_table(run)
    sample = _route_sample(run, route_sample, seed)
    found = _check_edges(run, table, set(sample))
    _check_routes(run, found)
    _check_trip_results(run, table, found)
    _check_shortest(run, found, sample)
    _check_aggregates(run, found)
    _check_penalties(run, found)
    return run.checks.table().sort_values("check_id", ignore_index=True)


def audit_failures(checks: pd.DataFrame) -> pd.DataFrame:
    """The checks that did not pass."""
    return checks[~checks["passed"]].reset_index(drop=True)


def explain_trip(
    trips: str | Path,
    graph: str | Path,
    reference: str | Path,
    output_dir: str | Path,
    trip_id: str,
    structures: str | Path | None = None,
) -> dict[str, pd.DataFrame]:
    """The numbers behind one trip, for a calculation on paper.

    ``trip`` holds the source row, the trip columns, the cost-rate row and the trip totals.
    ``sections`` holds one row per sailed section: its attributes from the graph, the fuel
    rows read, the limits not met, and every expected value beside the output value.
    """
    run = _load(
        Path(trips),
        Path(graph),
        Path(reference),
        None if structures is None else Path(structures),
        Path(output_dir),
    )
    found = run.voyages[run.voyages["trip_id"] == trip_id]
    if found.empty:
        raise ValidationError(f"No trip {trip_id!r} in the output")
    voyage = found.iloc[0]
    table = _trip_table(run)
    info = table.loc[int(voyage["voyage_index"])]
    source = _expected_trips(run)
    source_row = run.source_rows.reset_index(drop=True)[(source["trip_id"] == trip_id).to_numpy()]
    rate = (
        run.rate_row(str(voyage["vessel_rws_class"]), str(voyage["appearance"]))
        if isinstance(voyage["vessel_rws_class"], str)
        else None
    )
    trip_parts = {
        "source row": source_row.iloc[0].dropna().astype(str) if len(source_row) else pd.Series(),
        "output": voyage.astype(object),
        "cost-rate row": pd.Series(dtype=object) if rate is None else rate.astype(object),
        "derived": info[["hourly_rate_eur_per_h", "handling_eur_per_t", "labor_wait_h"]],
    }
    trip_table = pd.concat(
        [
            pd.DataFrame(
                {"part": part, "field": values.index.astype(str), "value": values.to_numpy()}
            )
            for part, values in trip_parts.items()
        ],
        ignore_index=True,
    )
    filters = [("voyage_index", "=", int(voyage["voyage_index"]))]
    edges = pd.read_parquet(run.folder / "voyage_edges.parquet", filters=filters)
    edges = edges.sort_values("seq").reset_index(drop=True)
    if edges.empty:
        return {"trip": trip_table, "sections": pd.DataFrame()}
    expected = run.expected_edges(edges[["voyage_index", "edge_index"]], table)
    net = run.network.table.iloc[edges["edge_index"].to_numpy()].reset_index(drop=True)
    vessel, loaded = str(voyage["vessel_rws_class"]), bool(voyage["is_loaded"])
    sections = pd.DataFrame(
        {
            "seq": edges["seq"],
            "arc_id": edges["arc_id"],
            "section_code": net["section_code"],
            "name": net["name"],
            "water_name": net["water_name"],
            "cemt_class": net["cemt_class"],
        }
    )
    fuel_rows, unmet = [], []
    for edge, requested in zip(
        edges["edge_index"], expected["fuel_requested_waterway_cemt_class"], strict=True
    ):
        choice = run.fuel_choice(vessel, str(requested))
        fuel_rows.append(
            " and ".join(
                f"{row['source_row_id']}: {row['diesel_light_l_per_km']:g}, "
                f"{row['diesel_medium_l_per_km']:g}, {row['diesel_heavy_l_per_km']:g} l/km at "
                f"{row['loading_light_ratio']:g}, {row['loading_medium_ratio']:g}, "
                f"{row['loading_heavy_ratio']:g}"
                for row in choice["rows"]
            )
            + (f", class fraction {choice['fraction']:g}" if choice["kind"] == "between" else "")
        )
        unmet.append(
            ". ".join(
                f"{kind} at {structure} ({structure_type})"
                + ("" if limit is None else f", limit {limit:g} m")
                + f", {hours:g} h"
                for kind, structure, structure_type, limit, hours, *_ in run.edge_penalties(
                    int(edge), vessel, loaded
                )
            )
        )
    sections["fuel_rows_read"] = fuel_rows
    sections["limits_not_met"] = unmet
    sections["hourly_rate_eur_per_h"] = expected["hourly_rate_eur_per_h"]
    for name in EDGE_RULES:
        sections[f"{name}__expected"] = expected[name]
        sections[f"{name}__output"] = edges[name]
    return {"trip": trip_table, "sections": sections}


__all__ = [
    "CHECK_COLUMNS",
    "audit_assignment_outputs",
    "audit_failures",
    "explain_trip",
]
