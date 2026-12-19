"""Compare two counts of trips per section: two runs, or a run and the observations.

The procedure follows the flow comparison used for the multimodal model: sections are
matched without direction, the difference is expressed relative to the mean of the two
counts so that it stays between -200 % and +200 %, and each section gets a category.
"""

from __future__ import annotations

from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import pandas as pd

from .scores import edge_metrics

CATEGORIES = ("both_zero", "only_a", "only_b", "equal", "b_higher", "b_lower")


@dataclass(frozen=True, slots=True, eq=False)
class FlowComparison:
    """Counts ``a`` and ``b`` per section with their difference, and the summary metrics.

    ``a`` is the reference: the observations, or the run compared against.
    """

    label_a: str
    label_b: str
    edges: gpd.GeoDataFrame
    metrics: dict[str, float]


def symmetric_difference_percent(a: pd.Series, b: pd.Series) -> pd.Series:
    """``(b - a)`` as a percentage of the mean of ``a`` and ``b``. 0 where both are 0."""
    mean = (a + b) / 2.0
    return ((b - a) / mean * 100.0).where(mean > 0, 0.0)


def compare_edge_flows(
    a: pd.Series,
    b: pd.Series,
    edges: gpd.GeoDataFrame,
    label_a: str,
    label_b: str,
    *,
    sections: pd.Index | None = None,
    minimum: float = 20.0,
) -> FlowComparison:
    """Compare two trip counts per ``edge_index``.

    ``sections`` limits the comparison, for example to the counted sections when ``a`` holds
    observations. Without it every section with a trip in either count is compared.
    """
    index = sections if sections is not None else a.index.union(b.index)
    table = pd.DataFrame(
        {
            "a": a.reindex(index).fillna(0.0).astype(float),
            "b": b.reindex(index).fillna(0.0).astype(float),
        }
    )
    table["diff"] = table["b"] - table["a"]
    table["diff_pct"] = symmetric_difference_percent(table["a"], table["b"])
    table["category"] = np.select(
        [
            (table["a"] == 0) & (table["b"] == 0),
            table["b"] == 0,
            table["a"] == 0,
            table["diff"] == 0,
            table["diff"] > 0,
        ],
        ["both_zero", "only_a", "only_b", "equal", "b_higher"],
        "b_lower",
    )
    known = table.index.intersection(edges.index)
    joined = gpd.GeoDataFrame(
        table.loc[known].join(edges.loc[known, ["arc_id", "name", "section_code", "geometry"]]),
        geometry="geometry",
        crs=edges.crs,
    )
    joined.index.name = "edge_index"
    metrics = edge_metrics(table["a"], table["b"], minimum)
    return FlowComparison(label_a, label_b, joined, metrics)
