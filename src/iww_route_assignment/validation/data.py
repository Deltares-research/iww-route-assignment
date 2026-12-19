"""Load what a validation needs: the network, the outputs of a run and the observed waypoints.

Trips are matched on the source trip id, the last part of ``trip_id``, so runs made with
different dataset labels can be compared with each other and with the observations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

from ..assignment import edge_table
from ..exceptions import ValidationError
from ..io.euris import load_euris_inputs

LOCK_TABLES = ("planned_edges", "reroutes", "lock_passages", "lock_summary")
"""Tables only a run with the lock simulation writes."""

WAYPOINT_TIME_FORMAT = "%d%b%Y:%H:%M:%S"


def trip_key(trip_id: pd.Series) -> pd.Series:
    """The source trip id: ``trip_id`` without its dataset and year prefix."""
    return trip_id.astype(str).str.rsplit(":", n=1).str[-1]


def undirected_key(a: pd.Series, b: pd.Series) -> pd.Series:
    """One key for a section whatever the order of its two nodes."""
    first, second = a.astype(str), b.astype(str)
    return first.where(first < second, second) + "|" + second.where(first < second, first)


def load_network_edges(graph: str | Path, structures: str | Path | None = None) -> gpd.GeoDataFrame:
    """Every section of the network, used by a run or not, indexed by ``edge_index``.

    A validation needs all of them: a waypoint on a section no trip was assigned to is a
    miss, and it would be lost if only the used sections were read from a run.
    """
    network = load_euris_inputs(graph, structures).network
    edges = edge_table(network)
    nodes = edges["arc_id"].str.split("|", n=1, expand=True)
    edges["edge_key"] = undirected_key(nodes[0], nodes[1])
    return edges.set_index("edge_index", drop=False)


@dataclass(frozen=True, slots=True, eq=False)
class RunOutputs:
    """The tables of one run that a validation reads.

    ``voyages`` is indexed by the source trip id. ``assigned`` has one row per trip and
    sailed section. ``tables`` holds the lock tables when the run was made with locks.
    """

    label: str
    folder: Path
    voyages: pd.DataFrame
    assigned: pd.DataFrame
    penalties: pd.DataFrame
    tables: dict[str, pd.DataFrame] = field(default_factory=dict)

    @property
    def with_locks(self) -> bool:
        return "lock_passages" in self.tables

    def edge_flows(self, trips: pd.Index | None = None) -> pd.Series:
        """Trips per section, counted once per trip. Optionally for some trips only."""
        pairs = self.assigned[["trip", "edge_index"]].drop_duplicates()
        if trips is not None:
            pairs = pairs[pairs["trip"].isin(trips)]
        return pairs.groupby("edge_index").size().rename(self.label)


def load_run(folder: str | Path, label: str) -> RunOutputs:
    """Read the outputs of one run folder."""
    source = Path(folder)
    if not (source / "voyages.parquet").is_file():
        raise ValidationError(f"No run outputs in {source}")
    voyages = pd.read_parquet(source / "voyages.parquet")
    voyages["trip"] = trip_key(voyages["trip_id"])
    assigned = pd.read_parquet(
        source / "voyage_edges.parquet", columns=["trip_id", "seq", "edge_index"]
    )
    # Millions of rows share a few hundred thousand ids: shorten each id once.
    ids = pd.Series(assigned["trip_id"].unique())
    assigned["trip"] = assigned["trip_id"].map(dict(zip(ids, trip_key(ids), strict=True)))
    assigned = assigned.drop(columns="trip_id")
    penalty_file = source / "voyage_penalties.parquet"
    penalties = pd.read_parquet(penalty_file) if penalty_file.is_file() else pd.DataFrame()
    if len(penalties):
        penalties["trip"] = trip_key(penalties["trip_id"])
    tables = {}
    for name in LOCK_TABLES:
        file = source / f"{name}.parquet"
        if file.is_file():
            table = pd.read_parquet(file)
            if "trip_id" in table.columns:
                table["trip"] = trip_key(table["trip_id"])
            tables[name] = table
    return RunOutputs(label, source, voyages.set_index("trip"), assigned, penalties, tables)


def load_waypoints(path: str | Path, edges: gpd.GeoDataFrame) -> pd.DataFrame:
    """Observed waypoints per trip, each attached to a network section.

    Reads the IVS route file with one row per trip and counting point. The direction of its
    sections is not reliable, so sections are matched without direction. A waypoint on a
    section outside the network keeps an empty ``edge_index``.
    """
    columns = [
        "Pseudo_ReisID",
        "v05_06_Begindt_evenement",
        "OBJECT ID",
        "naam",
        "type",
        "Latitude",
        "Longitude",
        "source",
        "target",
    ]
    raw = pd.read_parquet(path, columns=columns)
    points = raw.dropna(subset=["Pseudo_ReisID"]).rename(
        columns={"OBJECT ID": "object_id", "Pseudo_ReisID": "trip", "naam": "name"}
    )
    points["time"] = pd.to_datetime(
        points.pop("v05_06_Begindt_evenement"), format=WAYPOINT_TIME_FORMAT
    )
    points["edge_key"] = undirected_key(points.pop("source"), points.pop("target"))
    lookup = edges.drop_duplicates("edge_key").set_index("edge_key")["edge_index"]
    points["edge_index"] = points["edge_key"].map(lookup).astype("Int64")
    points["trip"] = points["trip"].astype(str)
    return points.sort_values(["trip", "time"], kind="stable").reset_index(drop=True)


def counting_points(waypoints: pd.DataFrame) -> pd.DataFrame:
    """One row per counting point: name, type, position, section and observed trips."""
    grouped = waypoints.groupby("object_id")
    table = grouped.agg(
        name=("name", "first"),
        type=("type", "first"),
        latitude=("Latitude", "first"),
        longitude=("Longitude", "first"),
        edge_index=("edge_index", "first"),
        trips=("trip", "nunique"),
    )
    located = table[np.isfinite(table["latitude"]) & np.isfinite(table["longitude"])]
    return pd.DataFrame(located.reset_index())
