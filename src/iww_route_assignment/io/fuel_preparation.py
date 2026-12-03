"""Prepare cargo-independent fuel observations from an explicitly selected source.

The source is CE Delft, STREAM Freight Transport 2020: diesel use per vessel class and
waterway class for light, medium and heavy goods, Table 54 (bulk and packaged goods) and
Table 55 (containers). Its values are megajoules per kilometre. The library works in litres
per kilometre, so the unit of the source must be stated on every call.

Each figure belongs to a loading ratio, the share of its capacity the ship carries on a
loaded trip. STREAM prints that share for bulk ships (Table 71). For container ships it
follows from the container slots, the slot utilisation and the average load per container
(Tables 53, 75 and 76), see :func:`container_loading_ratios`.
"""

from __future__ import annotations

from math import isfinite
from pathlib import Path
from typing import Any

import pandas as pd

from ..domain.classifications import normalise_cemt_class, normalise_rws_class
from ..domain.models import LoadingAnchors
from ..exceptions import DuplicateFuelObservationError, ValidationError

_RAW_COLUMNS = {
    "vessel_rws_class",
    "waterway_cemt_class",
    "diesel_light",
    "diesel_medium",
    "diesel_heavy",
}

DIESEL_ENERGY_MJ_PER_L = 36.0
"""Lower heating value of diesel used to turn megajoules into litres."""

VALUE_UNITS = ("MJ_per_km", "l_per_km")

_OUTPUT_COLUMNS = [
    "source_row_id",
    "vessel_rws_class",
    "waterway_cemt_class",
    "diesel_light_l_per_km",
    "diesel_medium_l_per_km",
    "diesel_heavy_l_per_km",
    "source_dataset",
]

LOADING_POSITION_COLUMNS = [
    "loading_light_ratio",
    "loading_medium_ratio",
    "loading_heavy_ratio",
    "loading_source",
]
"""Columns that place the light, medium and heavy figures of a row on the loading ratio."""

DERIVED_POSITION_DIGITS = 2
"""Decimals kept for a derived loading ratio, the precision of the printed STREAM shares."""


def container_loading_ratios(
    teu_capacity: float,
    load_capacity_t: float,
    slot_utilisation: float,
    load_t_per_teu: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Loading ratios behind the light, medium and heavy figures of a container ship.

    STREAM prints no load share for container ships. It follows from four printed numbers:

    ``ratio = teu_capacity x slot_utilisation x load_t_per_teu / load_capacity_t``

    ``load_t_per_teu`` is the average weight per container on board for light, medium and
    heavy containers, loaded and empty ones together and the container itself included,
    because the weight on board sets the draught. The result is rounded to
    :data:`DERIVED_POSITION_DIGITS` decimals. Example, the M9 of 272 TEU and 3,736 t with
    75 % of the slots used and 6.2 t per container: 272 x 0.75 x 6.2 / 3,736 = 0.34.
    """
    values = (teu_capacity, load_capacity_t, slot_utilisation, *load_t_per_teu)
    if len(load_t_per_teu) != 3 or not all(isfinite(value) and value > 0 for value in values):
        raise ValidationError(
            "Container loading ratios need positive finite capacities, utilisation and "
            "three loads per TEU"
        )
    if slot_utilisation > 1:
        raise ValidationError("slot_utilisation must not exceed 1")
    light, medium, heavy = (
        round(teu_capacity * slot_utilisation * load / load_capacity_t, DERIVED_POSITION_DIGITS)
        for load in load_t_per_teu
    )
    anchors = LoadingAnchors(light, medium, heavy)  # ordered and within 0 to 1, or an error
    return anchors.light, anchors.medium, anchors.heavy


def attach_loading_positions(observations: pd.DataFrame, positions: pd.DataFrame) -> pd.DataFrame:
    """Add the loading ratios of each vessel class to its fuel observations.

    ``positions`` has one row per ``vessel_rws_class`` with ``loading_light_ratio``,
    ``loading_medium_ratio``, ``loading_heavy_ratio`` and ``loading_source``. A class without
    a row, a repeated class or ratios that are not ordered between 0 and 1 stop the build.
    Nothing is filled in.
    """
    required = {"vessel_rws_class", *LOADING_POSITION_COLUMNS}
    missing = sorted(required.difference(str(column) for column in positions.columns))
    if missing:
        raise ValidationError(f"Loading positions are missing columns: {', '.join(missing)}")
    by_class: dict[str, dict[str, Any]] = {}
    for _, row in positions.iterrows():
        vessel = normalise_rws_class(_required_text(row, "vessel_rws_class"))
        if vessel in by_class:
            raise ValidationError(f"Loading positions repeat vessel class {vessel!r}")
        anchors = LoadingAnchors(
            _required_number(row, "loading_light_ratio"),
            _required_number(row, "loading_medium_ratio"),
            _required_number(row, "loading_heavy_ratio"),
        )
        by_class[vessel] = {
            "loading_light_ratio": anchors.light,
            "loading_medium_ratio": anchors.medium,
            "loading_heavy_ratio": anchors.heavy,
            "loading_source": _required_text(row, "loading_source").strip(),
        }
    absent = sorted(set(observations["vessel_rws_class"]) - set(by_class))
    if absent:
        raise ValidationError(f"No loading positions for vessel classes: {absent}")
    result = observations.copy()
    for column in LOADING_POSITION_COLUMNS:
        result[column] = [by_class[vessel][column] for vessel in result["vessel_rws_class"]]
    return result


def prepare_notebook_fuel_observations(
    general: pd.DataFrame,
    container: pd.DataFrame,
    *,
    selected_source: str,
    value_unit: str,
    loading_positions: pd.DataFrame,
    diesel_energy_mj_per_l: float = DIESEL_ENERGY_MJ_PER_L,
    general_source: str = "notebook:general",
    container_source: str = "notebook:container",
) -> pd.DataFrame:
    """Select one of the two notebook datasets without filling or merging rows.

    ``loading_positions`` gives, per vessel class of the selected dataset, the loading
    ratios the three figures belong to, see :func:`attach_loading_positions`.

    ``value_unit`` states the unit of ``diesel_light``, ``diesel_medium`` and
    ``diesel_heavy``: ``MJ_per_km`` (the CE Delft source) or ``l_per_km``. Megajoules are
    divided by ``diesel_energy_mj_per_l`` and the conversion is recorded in
    ``source_dataset``.

    Waterway interpolation is performed by the fuel provider at lookup time. This
    preserves both source rows and the interpolation fraction in result metadata.
    """
    if selected_source not in {"general", "container"}:
        raise ValidationError("selected_source must explicitly be general or container")
    if value_unit not in VALUE_UNITS:
        raise ValidationError(f"value_unit must be one of {VALUE_UNITS}; received {value_unit!r}")
    if not isfinite(diesel_energy_mj_per_l) or diesel_energy_mj_per_l <= 0:
        raise ValidationError("diesel_energy_mj_per_l must be positive")
    divisor = diesel_energy_mj_per_l if value_unit == "MJ_per_km" else 1.0
    table, source = (
        (general, general_source) if selected_source == "general" else (container, container_source)
    )
    result = attach_loading_positions(_normalise_source(table, source, divisor), loading_positions)
    duplicate = result.duplicated(["vessel_rws_class", "waterway_cemt_class"], keep=False)
    if duplicate.any():
        keys = result.loc[
            duplicate,
            ["vessel_rws_class", "waterway_cemt_class"],
        ].drop_duplicates()
        raise DuplicateFuelObservationError(
            "Duplicate notebook fuel keys remain within the selected source: "
            f"{keys.to_dict(orient='records')}"
        )
    return result.sort_values(
        ["vessel_rws_class", "waterway_cemt_class", "source_row_id"]
    ).reset_index(drop=True)


def write_notebook_fuel_observations_csv(
    general: pd.DataFrame,
    container: pd.DataFrame,
    output_path: str | Path,
    *,
    selected_source: str,
    value_unit: str,
    loading_positions: pd.DataFrame,
    diesel_energy_mj_per_l: float = DIESEL_ENERGY_MJ_PER_L,
    general_source: str = "notebook:general",
    container_source: str = "notebook:container",
) -> Path:
    """Write the normalised contract without a generated CSV index column."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    table = prepare_notebook_fuel_observations(
        general,
        container,
        selected_source=selected_source,
        value_unit=value_unit,
        loading_positions=loading_positions,
        diesel_energy_mj_per_l=diesel_energy_mj_per_l,
        general_source=general_source,
        container_source=container_source,
    )
    table.to_csv(output, index=False)
    return output


def _normalise_source(table: pd.DataFrame, source_dataset: str, divisor: float) -> pd.DataFrame:
    missing = sorted(_RAW_COLUMNS.difference(str(column) for column in table.columns))
    if missing:
        raise ValidationError(f"Notebook fuel table is missing columns: {', '.join(missing)}")
    if not source_dataset.strip():
        raise ValidationError("Fuel source dataset must not be empty")

    label = source_dataset.strip()
    if divisor != 1.0:
        label = f"{label}; MJ per km divided by {divisor:g} MJ per litre"
    records: list[dict[str, object]] = []
    for _, row in table.iterrows():
        vessel = normalise_rws_class(_required_text(row, "vessel_rws_class"))
        waterway = normalise_cemt_class(_required_text(row, "waterway_cemt_class"))
        records.append(
            {
                "source_row_id": f"{source_dataset}:{vessel}:{waterway}",
                "vessel_rws_class": vessel,
                "waterway_cemt_class": waterway,
                "diesel_light_l_per_km": _required_number(row, "diesel_light") / divisor,
                "diesel_medium_l_per_km": _required_number(row, "diesel_medium") / divisor,
                "diesel_heavy_l_per_km": _required_number(row, "diesel_heavy") / divisor,
                "source_dataset": label,
            }
        )
    if not records:
        raise ValidationError("Notebook fuel table contains no rows")
    return pd.DataFrame.from_records(records, columns=_OUTPUT_COLUMNS)


def _required_text(row: pd.Series, column: str) -> str:
    value = row[column]
    if pd.isna(value) or not str(value).strip():
        raise ValidationError(f"Notebook fuel column {column!r} contains an empty value")
    return str(value)


def _required_number(row: pd.Series, column: str) -> float:
    value = row[column]
    if pd.isna(value):
        raise ValidationError(f"Notebook fuel column {column!r} contains a missing value")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValidationError(
            f"Notebook fuel column {column!r} contains a non-numeric value {value!r}"
        ) from error
    if not isfinite(number) or number < 0:
        raise ValidationError(
            f"Notebook fuel column {column!r} must be finite and non-negative; received {number!r}"
        )
    return number
