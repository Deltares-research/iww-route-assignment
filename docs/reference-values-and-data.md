# Reference values and data

## Contents

1. [In short](#in-short)
2. [Where every value lives](#where-every-value-lives)
3. [Fuel figures from CE Delft STREAM](#fuel-figures-from-ce-delft-stream)
4. [Loading positions](#loading-positions)
5. [Energy to litres](#energy-to-litres)
6. [Cost rates from BIVAS](#cost-rates-from-bivas)
7. [Vessel dimensions from DTV](#vessel-dimensions-from-dtv)
8. [Network and limits from EuRIS](#network-and-limits-from-euris)
9. [Values chosen in the model](#values-chosen-in-the-model)
10. [Read in the sources but not used](#read-in-the-sources-but-not-used)
11. [Open points](#open-points)

## In short

This page lists every parameter the model takes from a reference document or data set. For each one it gives the source, the value or where the value is stored, and what is worked out from it.

Three kinds of value are kept apart:

- **Printed.** Copied from a source as it is.
- **Derived.** Worked out from printed values. The sum is given, and every number in it is printed.
- **Chosen.** Set in the model or in a run. Not taken from a source.

The STREAM, BIVAS and DTV values the model uses are written out on this page. The files a run loads stay outside the repository. This page is a readable copy of the values in them, made from the reference folder `20261202_reference_v3` and the parameter tables behind it. When those files are rebuilt, this page must be rebuilt with them.

[Data lineage](data-lineage.md) follows the same inputs by function and file.

[Back to contents](#contents)

## Where every value lives

| Values | Source | Entered or read from | Parameter table | File a run loads |
| --- | --- | --- | --- | --- |
| Fuel figures | CE Delft, STREAM Freight Transport 2020, Tables 54 and 55 | `notebooks/create_fuel_consumption_table.ipynb`, lists `vessel_data` and `container_vessel_data` | `ce_delft_energy_use.csv` | `fuel_observations.csv` |
| Loading positions | STREAM Tables 71, 75, 76 and 53 | the same notebook, `loaded_trip_load_factors`, `container_ship_capacities`, `container_slot_utilisation`, `container_load_t_per_teu` | `ce_delft_loading_positions.csv` | `fuel_observations.csv` |
| Cost rates | BIVAS database, cost set 3, Kostenkengetallen 2021 | `Bivas.db` | `cost_rates_2021.csv` | `cost_rates.csv` |
| Vessel dimensions | DTV ship types | `DTV_shiptypes_database.json` | `rws_to_cemt.csv` | `vessel_references.csv`, `navigability_vessels.csv` |
| Network and limits | EuRIS, prepared by fis-crawler | `graph.pickle` and the detailed structures folder | none | read directly |
| Chosen values | this model | code defaults and the run script | none | `run_metadata.json` records them |

`extract_parameter_tables` writes the parameter tables. `build_shared_inputs` writes the files a run loads. Both write a `build_report.json` with the checksums of their inputs.

[Back to contents](#contents)

## Fuel figures from CE Delft STREAM

Source: CE Delft, *STREAM Freight Transport 2020*, section 4.5.2. The values are diesel use in megajoules per km. Light, medium and heavy are kinds of goods: light under about 0.4 kg per litre of hold, medium 0.4 to 1.3, heavy over 1.3. For containers they are 6, 10.5 and 14.5 t per loaded container.

Each figure is an average over loaded and empty kilometres (STREAM formula 17).

STREAM gives CEMT classes and the Waal. The Waal rows are entered as class VIc.

A run uses 36 rows. Table 54 is the selected source: BII-4, BII-6b, C3b, M1, M2, M6, M8. A class that Table 54 lacks takes its rows from Table 55: BII-1, C3l, M12, M3, M9. Rows are never merged.

### Table 54, bulk and packaged goods, megajoules per km

| Vessel class | STREAM name | Waterway class | light | medium | heavy | Used |
| --- | --- | --- | ---: | ---: | ---: | --- |
| M1 | Spits | I | 37 | 50 | 58 | yes |
| M1 | Spits | Va | 49 | 61 | 64 | yes |
| M1 | Spits | VIb | 57 | 68 | 71 | yes |
| M1 | Spits | VIc (Waal) | 67 | 82 | 87 | yes |
| M2 | Campine vessel | II | 58 | 79 | 85 | yes |
| M2 | Campine vessel | Va | 95 | 117 | 121 | yes |
| M2 | Campine vessel | VIb | 119 | 143 | 146 | yes |
| M2 | Campine vessel | VIc (Waal) | 129 | 147 | 153 | yes |
| M6 | Rhine-Herne canal vessel | IV | 161 | 210 | 222 | yes |
| M6 | Rhine-Herne canal vessel | Va | 177 | 224 | 234 | yes |
| M6 | Rhine-Herne canal vessel | VIb | 247 | 293 | 302 | yes |
| M6 | Rhine-Herne canal vessel | VIc (Waal) | 288 | 335 | 339 | yes |
| M8 | Large Rhine vessel | Va | 228 | 291 | 306 | yes |
| M8 | Large Rhine vessel | VIb | 343 | 410 | 424 | yes |
| M8 | Large Rhine vessel | VIc (Waal) | 384 | 433 | 447 | yes |
| C3b | Class Va + 1 Europa II barge, wide | VIb | 699 | 898 | 945 | yes |
| C3b | Class Va + 1 Europa II barge, wide | VIc (Waal) | 668 | 791 | 814 | yes |
| BII-4 | 4-barge push convoy | VIb | 798 | 1070 | 1111 | yes |
| BII-4 | 4-barge push convoy | VIc (Waal) | 1135 | 1360 | 1358 | yes |
| BII-6b | 6-barge push convoy, wide | VIb | 2123 | 2101 | 1899 | yes |
| BII-6b | 6-barge push convoy, wide | VIc (Waal) | 1435 | 1639 | 1734 | yes |

### Table 55, containers, megajoules per km

| Vessel class | STREAM name | Waterway class | light | medium | heavy | Used |
| --- | --- | --- | ---: | ---: | ---: | --- |
| M3 | Neo Kemp | III | 52 | 66 | 79 | yes |
| M3 | Neo Kemp | Va | 94 | 113 | 134 | yes |
| M3 | Neo Kemp | VIb | 117 | 140 | 162 | yes |
| M3 | Neo Kemp | VIc (Waal) | 133 | 159 | 183 | yes |
| M6 | Rhine-Herne canal vessel | IV | 140 | 174 | 203 | no, the class is in Table 54 |
| M6 | Rhine-Herne canal vessel | Va | 160 | 190 | 219 | no, the class is in Table 54 |
| M6 | Rhine-Herne canal vessel | VIb | 231 | 267 | 296 | no, the class is in Table 54 |
| M6 | Rhine-Herne canal vessel | VIc (Waal) | 273 | 310 | 345 | no, the class is in Table 54 |
| BII-1 | Europa IIa push convoy | Va | 276 | 362 | 448 | yes |
| BII-1 | Europa IIa push convoy | VIb | 410 | 507 | 598 | yes |
| BII-1 | Europa IIa push convoy | VIc (Waal) | 447 | 545 | 636 | yes |
| M8 | Large Rhine vessel | Va | 210 | 255 | 306 | no, the class is in Table 54 |
| M8 | Large Rhine vessel | VIb | 328 | 380 | 427 | no, the class is in Table 54 |
| M8 | Large Rhine vessel | VIc (Waal) | 373 | 419 | 459 | no, the class is in Table 54 |
| M9 | Extended Large Rhine vessel | Va | 313 | 387 | 461 | yes |
| M9 | Extended Large Rhine vessel | VIb | 414 | 483 | 547 | yes |
| M9 | Extended Large Rhine vessel | VIc (Waal) | 416 | 470 | 516 | yes |
| C3l | Coupled Europa II C3l | Vb | 329 | 418 | 498 | yes |
| C3l | Coupled Europa II C3l | VIb | 508 | 605 | 681 | yes |
| C3l | Coupled Europa II C3l | VIc (Waal) | 513 | 589 | 655 | yes |
| M12 | Rhinemax vessel | VIb | 599 | 730 | 842 | yes |
| M12 | Rhinemax vessel | VIc (Waal) | 587 | 674 | 751 | yes |

[Back to contents](#contents)

## Loading positions

A loading position is the loading ratio a figure belongs to: the share of its capacity that the ship carries on a loaded trip, for which STREAM computed the figure. Each row of `fuel_observations.csv` carries its three positions in `loading_light_ratio`, `loading_medium_ratio` and `loading_heavy_ratio`, and their origin in `loading_source`.

### Printed: bulk and packaged goods

STREAM Table 71, column "load factor" of the loaded kilometres. Used as printed.

| Vessel class | light | medium | heavy |
| --- | ---: | ---: | ---: |
| M1 | 0.45 | 0.75 | 0.90 |
| M2 | 0.45 | 0.75 | 0.90 |
| M6 | 0.45 | 0.75 | 0.90 |
| M8 | 0.40 | 0.65 | 0.80 |
| C3b | 0.40 | 0.65 | 0.80 |
| BII-4 | 0.40 | 0.65 | 0.80 |
| BII-6b | 0.40 | 0.65 | 0.80 |

### Derived: container ships

STREAM prints no load share for container ships. It is worked out from four printed numbers:

| Number | Value | STREAM source |
| --- | --- | --- |
| TEU capacity of the ship | see the table below | Table 75 |
| Load capacity of the ship in tonnes | see the table below | Table 53 |
| Share of the slots in use, return transport and empty containers included | 0.75 | Table 75, "average slot utilisation" |
| Average load per TEU of full and empty containers, with the container: light, medium, heavy | 6.2, 9.6 and 12.5 t | Table 76 |

The last row is itself explained in Table 76: 72 % of the containers are loaded, with 6, 10.5 and 14.5 t of cargo, and a container weighs 1.9, 1.95 and 2.0 t. So 6 × 0.72 + 1.9 = 6.2 t, 10.5 × 0.72 + 1.95 = 9.6 t and 14.5 × 0.72 + 2.0 = 12.5 t.

```text
position = TEU capacity × 0.75 × average load per TEU ÷ load capacity, rounded to 2 decimals

M9, light:  272 × 0.75 = 204 slots in use. 204 × 6.2 t  = 1,264.8 t. ÷ 3,736 t = 0.34
M9, medium: 204 × 9.6 t  = 1,958.4 t. ÷ 3,736 t = 0.52
M9, heavy:  204 × 12.5 t = 2,550.0 t. ÷ 3,736 t = 0.68
```

The container is counted, because the weight on board sets the draught and the draught sets the fuel. The function is `io.container_loading_ratios`. The rule label is `assumption:container-loading-ratio-from-slots-utilisation-and-load-per-teu-v1`.

| Vessel class | TEU capacity | Load capacity, t | Slots in use | light | medium | heavy | Used |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| M3 | 40 | 850 | 30 | 0.22 | 0.34 | 0.44 | yes |
| M6 | 96 | 1,537 | 72 | 0.29 | 0.45 | 0.59 | no |
| BII-1 | 160 | 2,708 | 120 | 0.27 | 0.43 | 0.55 | yes |
| M8 | 208 | 3,013 | 156 | 0.32 | 0.50 | 0.65 | no |
| M9 | 272 | 3,736 | 204 | 0.34 | 0.52 | 0.68 | yes |
| C3l | 348 | 4,518 | 261 | 0.36 | 0.55 | 0.72 | yes |
| M12 | 434 | 6,082 | 325.5 | 0.33 | 0.51 | 0.67 | yes |

The M6 and M8 container rows are worked out too, but a run does not use them: those classes take their figures and positions from Table 54.

### How a position is used

For a trip with loading ratio `r`, cargo divided by capacity:

```text
rate = lower figure + (r − lower position) ÷ (upper position − lower position) × (upper figure − lower figure)
```

Below the light position the light figure applies. Above the heavy position the heavy figure applies. Nothing is extrapolated, and the result carries a note. An empty trip reads the light figure. A class without fuel rows borrows the rows of another class, positions included.

[Back to contents](#contents)

## Energy to litres

| Value | Number | Source |
| --- | --- | --- |
| Energy of diesel used by the model | 36 MJ per litre, `DIESEL_ENERGY_MJ_PER_L` | chosen, rounded from the two STREAM values below |
| Energy of diesel per kg | 42.7 MJ per kg | STREAM, note under Tables 54 and 55 |
| Density of diesel | 0.84 kg per litre | STREAM Table 68 |
| Their product | 35.9 MJ per litre | derived |

Litres per km are megajoules per km divided by 36. Example: 291 MJ per km is 8.08 litres per km. The model gives 0.4 % fewer litres than 35.9 would.

[Back to contents](#contents)

## Cost rates from BIVAS

Source: the BIVAS database, table `travel_cost_values` for cost set 3 of `travel_costs`, "Kostenkengetallen 2021". The file is `cost_rates_2021.csv`, with 124 rows: one per vessel class and cargo appearance. The values are written out below the column table, rounded for reading. The file holds the full precision.

| Value | BIVAS column | Unit |
| --- | --- | --- |
| Labour | `LaborCostsPerHour_Euro` | EUR per h |
| Labour while waiting on cargo | `LaborCostsPerHourWaitingOnLoad_Euro` | EUR per h |
| Maintenance per hour | `MaintenanceCostsPerHour_Euro` | EUR per h |
| Maintenance per km | `MaintenanceCostsPerKilometer_Euro` | EUR per km |
| Insurance | `InsuranceCostsPerHour_Euro` | EUR per h |
| Interest | `InterestCostsPerPercentPerHour_Euro` | EUR per percentage point per h |
| Depreciation | `DepreciationCostsPerHour_Euro` | EUR per h |
| Port dues | `HarborFeesPerHour_Euro` | EUR per h |
| Other | `OtherCostsPerHour_Euro` | EUR per h |
| Loading | `LoadCostsPerTon_Euro` | EUR per t |
| Unloading | `UnloadCostsPerTon_Euro` | EUR per t |

Nothing is derived. The columns are renamed, see [cost rates](data-lineage.md#cost-rates).

Units: EUR per h, except maintenance per km in EUR per km, interest in EUR per percentage point per h, and loading and unloading in EUR per t.

### Dry bulk, `droge_bulk`

| Class | labour | labour waiting | maint. per h | maint. per km | insurance | interest | depreciation | port dues | other | loading | unloading |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M0 | 25.37 | 21.04 | 1.74 | 0.300 | 0.24 | 0.048 | 0.42 | 0.33 | 1.80 | 1.708 | 1.875 |
| M1 | 26.23 | 21.78 | 2.31 | 0.397 | 1.16 | 0.227 | 1.97 | 0.56 | 2.46 | 0.956 | 1.073 |
| M2 | 30.09 | 24.98 | 2.03 | 0.398 | 1.33 | 0.274 | 2.11 | 1.13 | 2.39 | 0.774 | 0.903 |
| M3 | 31.14 | 25.84 | 2.16 | 0.401 | 1.94 | 0.392 | 3.24 | 1.49 | 2.58 | 0.641 | 0.766 |
| M4 | 30.77 | 25.54 | 2.32 | 0.419 | 3.11 | 0.619 | 5.47 | 1.74 | 2.83 | 0.579 | 0.702 |
| M5 | 35.13 | 29.16 | 2.54 | 0.464 | 3.99 | 0.799 | 7.01 | 2.31 | 3.41 | 0.536 | 0.659 |
| M6 | 39.02 | 32.39 | 2.50 | 0.428 | 4.54 | 0.915 | 8.34 | 2.63 | 3.26 | 0.499 | 0.623 |
| M7 | 45.59 | 37.84 | 2.98 | 0.450 | 9.54 | 1.973 | 19.97 | 2.89 | 4.07 | 0.484 | 0.613 |
| M8 | 48.70 | 40.42 | 3.12 | 0.465 | 11.88 | 2.576 | 26.47 | 3.53 | 4.58 | 0.476 | 0.601 |
| BO1 | 34.07 | 28.28 | 3.40 | 0.737 | 1.76 | 0.343 | 2.98 | 0.52 | 4.52 | 1.859 | 1.993 |
| BO2 | 37.99 | 31.53 | 3.66 | 0.736 | 1.78 | 0.353 | 2.96 | 0.44 | 4.94 | 1.131 | 1.258 |
| BO3 | 39.53 | 32.81 | 3.63 | 0.725 | 1.87 | 0.383 | 3.01 | 1.30 | 5.20 | 1.112 | 1.243 |
| BO4 | 38.48 | 31.94 | 3.93 | 0.776 | 3.03 | 0.604 | 3.72 | 1.60 | 5.43 | 0.931 | 1.035 |
| BI | 62.76 | 52.09 | 4.42 | 0.597 | 4.76 | 0.964 | 11.29 | 1.89 | 8.95 | 0.908 | 1.003 |
| BII-1 | 62.76 | 52.09 | 4.97 | 0.650 | 6.00 | 1.245 | 12.20 | 3.16 | 9.48 | 0.592 | 0.777 |
| BII-2L | 73.67 | 61.14 | 7.31 | 0.802 | 10.57 | 2.689 | 38.32 | 7.33 | 14.99 | 0.413 | 0.653 |
| BII-2B | 74.10 | 61.50 | 6.49 | 0.700 | 10.31 | 2.622 | 36.01 | 7.51 | 14.62 | 0.405 | 0.639 |
| BII-4 | 94.17 | 78.16 | 12.25 | 1.167 | 15.26 | 6.206 | 88.55 | 12.25 | 25.13 | 0.378 | 0.609 |
| BII-6L | 106.05 | 88.02 | 15.75 | 1.710 | 15.48 | 8.506 | 115.82 | 18.19 | 31.08 | 0.341 | 0.582 |
| BII-6B | 106.05 | 88.02 | 15.75 | 1.441 | 15.48 | 8.506 | 115.82 | 17.71 | 31.03 | 0.340 | 0.581 |
| C1l | 33.53 | 27.83 | 4.38 | 0.841 | 1.93 | 0.383 | 3.30 | 1.08 | 4.76 | 0.909 | 1.264 |
| C1b | 33.53 | 27.83 | 4.38 | 0.787 | 1.93 | 0.383 | 3.30 | 1.28 | 4.78 | 0.914 | 1.270 |
| C2l | 54.72 | 45.42 | 6.96 | 1.233 | 11.73 | 2.532 | 25.27 | 3.93 | 11.44 | 0.626 | 0.949 |
| C2b | 54.72 | 45.42 | 6.96 | 1.159 | 11.73 | 2.532 | 25.27 | 3.48 | 11.39 | 0.623 | 0.945 |
| C3l | 68.56 | 56.90 | 6.42 | 1.205 | 11.86 | 2.857 | 30.90 | 5.81 | 13.58 | 0.516 | 0.772 |
| C3b | 68.56 | 56.90 | 6.42 | 1.092 | 11.86 | 2.857 | 30.90 | 3.46 | 13.33 | 0.507 | 0.757 |
| C4 | 89.31 | 74.13 | 7.46 | 1.579 | 11.68 | 3.260 | 36.15 | 10.90 | 16.94 | 0.386 | 0.568 |
| M9 | 65.14 | 54.07 | 2.69 | 0.426 | 10.13 | 2.378 | 27.04 | 3.91 | 3.78 | 0.348 | 0.456 |
| M10 | 70.43 | 58.47 | 3.38 | 0.538 | 13.11 | 3.066 | 27.97 | 5.73 | 4.69 | 0.441 | 0.580 |
| M11 | 70.43 | 58.47 | 3.59 | 0.639 | 13.80 | 3.390 | 30.60 | 5.78 | 5.22 | 0.419 | 0.580 |
| M12 | 70.43 | 58.47 | 3.95 | 0.689 | 15.17 | 4.138 | 37.45 | 5.65 | 6.13 | 0.387 | 0.548 |

### Wet bulk, `natte_bulk`

| Class | labour | labour waiting | maint. per h | maint. per km | insurance | interest | depreciation | port dues | other | loading | unloading |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M0 | 24.40 | 20.24 | 1.25 | 0.264 | 1.44 | 0.161 | 3.38 | 0.57 | 1.86 | 2.788 | 2.950 |
| M1 | 30.43 | 25.25 | 1.68 | 0.348 | 3.28 | 0.375 | 7.78 | 0.91 | 2.11 | 1.602 | 1.679 |
| M2 | 32.65 | 27.09 | 2.04 | 0.389 | 4.79 | 0.535 | 11.33 | 1.19 | 2.41 | 1.266 | 1.301 |
| M3 | 33.61 | 27.89 | 2.05 | 0.431 | 5.83 | 0.660 | 13.78 | 1.44 | 2.63 | 0.993 | 0.998 |
| M4 | 33.09 | 27.46 | 2.57 | 0.403 | 7.73 | 0.874 | 18.98 | 1.53 | 2.88 | 0.849 | 0.817 |
| M5 | 37.84 | 31.40 | 2.82 | 0.459 | 10.11 | 1.141 | 24.94 | 1.99 | 3.44 | 0.817 | 0.774 |
| M6 | 42.22 | 35.05 | 2.91 | 0.514 | 13.47 | 2.925 | 30.35 | 2.43 | 3.21 | 0.797 | 0.721 |
| M7 | 52.06 | 43.21 | 3.44 | 0.531 | 17.19 | 4.064 | 43.71 | 2.81 | 3.84 | 0.698 | 0.561 |
| M8 | 65.74 | 54.56 | 2.92 | 0.458 | 15.19 | 4.104 | 47.24 | 3.20 | 3.18 | 0.550 | 0.497 |
| BO1 | 47.63 | 57.13 | 1.94 | 0.256 | 0.93 | 0.230 | 1.31 | 0.36 | 1.27 | 1.935 | 2.042 |
| BO2 | 47.63 | 57.13 | 2.18 | 0.256 | 1.01 | 0.284 | 1.64 | 0.60 | 1.37 | 1.677 | 1.773 |
| BO3 | 47.97 | 57.54 | 2.20 | 0.256 | 1.06 | 0.298 | 1.79 | 0.66 | 1.41 | 1.677 | 1.773 |
| BO4 | 47.97 | 57.54 | 2.67 | 0.256 | 1.17 | 0.366 | 2.22 | 0.93 | 1.60 | 1.358 | 1.483 |
| BI | 49.95 | 59.91 | 3.43 | 0.391 | 7.80 | 2.262 | 13.44 | 1.70 | 5.74 | 1.290 | 1.419 |
| BII-1 | 64.89 | 77.83 | 3.55 | 0.364 | 8.00 | 2.465 | 15.15 | 2.33 | 5.52 | 1.258 | 1.290 |
| BII-2L | 71.42 | 85.67 | 7.74 | 0.836 | 17.03 | 5.445 | 33.76 | 4.64 | 12.99 | 1.182 | 1.236 |
| BII-2B | 71.42 | 85.67 | 7.74 | 0.876 | 17.03 | 5.445 | 33.76 | 4.64 | 12.99 | 1.182 | 1.236 |
| BII-4 | 91.32 | 109.54 | 12.95 | 1.200 | 34.59 | 12.041 | 77.40 | 9.18 | 17.99 | 1.129 | 1.139 |
| BII-6L | 98.45 | 118.10 | 17.28 | 1.389 | 50.03 | 18.759 | 123.61 | 13.66 | 21.79 | 1.075 | 1.086 |
| BII-6B | 98.45 | 118.10 | 17.28 | 1.537 | 50.03 | 18.759 | 123.61 | 13.66 | 21.79 | 1.075 | 1.086 |
| C1l | 33.77 | 40.51 | 3.07 | 0.728 | 2.71 | 0.569 | 4.65 | 1.89 | 4.36 | 1.268 | 1.290 |
| C1b | 33.77 | 40.51 | 3.07 | 0.728 | 2.71 | 0.569 | 4.65 | 1.89 | 4.36 | 1.268 | 1.290 |
| C2l | 44.11 | 52.92 | 4.46 | 0.917 | 10.53 | 2.722 | 21.58 | 3.95 | 4.97 | 0.965 | 1.048 |
| C2b | 44.11 | 52.92 | 4.46 | 1.146 | 10.53 | 2.722 | 21.58 | 3.95 | 4.97 | 0.965 | 1.048 |
| C3l | 45.05 | 54.04 | 5.56 | 0.971 | 28.33 | 8.398 | 42.63 | 5.96 | 6.92 | 0.838 | 0.860 |
| C3b | 45.05 | 54.04 | 5.56 | 1.213 | 28.33 | 8.398 | 42.63 | 5.96 | 6.92 | 0.838 | 0.860 |
| C4 | 50.69 | 60.80 | 8.79 | 1.914 | 36.29 | 12.935 | 73.96 | 10.32 | 8.96 | 0.827 | 0.828 |
| M9 | 71.56 | 59.39 | 2.80 | 0.485 | 14.24 | 4.454 | 52.65 | 4.44 | 3.37 | 0.378 | 0.374 |
| M10 | 72.05 | 59.80 | 2.84 | 0.480 | 14.71 | 4.990 | 59.60 | 2.61 | 3.49 | 0.347 | 0.355 |
| M11 | 72.05 | 59.80 | 3.03 | 0.515 | 15.34 | 5.771 | 68.61 | 6.41 | 3.91 | 0.323 | 0.336 |
| M12 | 72.05 | 59.80 | 3.34 | 0.572 | 15.85 | 7.085 | 84.06 | 6.77 | 4.61 | 0.284 | 0.319 |

### Container, `container`

| Class | labour | labour waiting | maint. per h | maint. per km | insurance | interest | depreciation | port dues | other | loading | unloading |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M0 | 29.28 | 24.27 | 1.39 | 0.249 | 0.22 | 0.035 | 0.36 | 0.94 | 1.41 | 5.279 | 5.279 |
| M1 | 30.28 | 25.12 | 1.85 | 0.332 | 0.99 | 0.200 | 1.70 | 1.62 | 1.93 | 1.327 | 1.327 |
| M2 | 31.02 | 25.75 | 2.16 | 0.346 | 1.85 | 0.365 | 3.19 | 2.15 | 2.31 | 1.075 | 1.075 |
| M3 | 31.37 | 26.04 | 2.23 | 0.362 | 2.58 | 0.508 | 4.56 | 2.42 | 2.56 | 1.176 | 1.176 |
| M4 | 32.70 | 27.14 | 2.68 | 0.388 | 3.25 | 0.647 | 5.62 | 2.88 | 2.97 | 0.586 | 0.586 |
| M5 | 40.13 | 35.10 | 2.16 | 0.306 | 4.60 | 0.928 | 9.38 | 2.64 | 2.49 | 0.807 | 0.807 |
| M6 | 43.19 | 35.84 | 2.48 | 0.341 | 5.70 | 1.143 | 11.66 | 3.10 | 2.78 | 0.672 | 0.672 |
| M7 | 61.95 | 51.42 | 2.20 | 0.330 | 6.35 | 1.318 | 14.23 | 4.61 | 2.63 | 0.638 | 0.638 |
| M8 | 65.11 | 54.04 | 2.44 | 0.330 | 8.64 | 1.923 | 22.11 | 4.64 | 2.90 | 0.649 | 0.649 |
| BO1 | 77.10 | 64.00 | 2.43 | 0.171 | 0.24 | 0.061 | 0.81 | 0.16 | 3.98 | 4.857 | 4.857 |
| BO2 | 77.10 | 64.00 | 2.73 | 0.171 | 0.29 | 0.082 | 1.15 | 0.28 | 4.30 | 4.734 | 4.734 |
| BO3 | 77.67 | 64.47 | 2.76 | 0.171 | 0.31 | 0.092 | 1.30 | 0.30 | 4.42 | 0.633 | 0.633 |
| BO4 | 77.67 | 64.47 | 3.35 | 0.171 | 0.36 | 0.123 | 1.73 | 0.43 | 5.04 | 0.620 | 0.620 |
| BI | 80.86 | 67.12 | 4.29 | 0.257 | 1.89 | 0.522 | 7.01 | 0.79 | 17.99 | 0.754 | 0.753 |
| BII-1 | 105.05 | 87.20 | 4.46 | 0.245 | 1.93 | 0.552 | 7.68 | 1.08 | 17.31 | 0.689 | 0.689 |
| BII-2L | 115.63 | 95.98 | 9.70 | 0.563 | 3.89 | 1.115 | 15.44 | 2.15 | 40.76 | 0.640 | 0.640 |
| BII-2B | 115.63 | 95.98 | 9.70 | 0.587 | 3.89 | 1.115 | 15.44 | 2.15 | 40.76 | 1.947 | 1.947 |
| BII-4 | 147.86 | 122.73 | 16.23 | 0.795 | 7.09 | 2.087 | 29.34 | 4.25 | 56.44 | 0.802 | 0.802 |
| BII-6L | 159.41 | 132.31 | 21.67 | 0.930 | 9.38 | 2.884 | 41.16 | 6.32 | 68.39 | 0.796 | 0.796 |
| BII-6B | 159.41 | 132.31 | 21.67 | 1.015 | 9.38 | 2.884 | 41.16 | 6.32 | 68.39 | 0.796 | 0.796 |
| C1l | 54.73 | 45.43 | 1.89 | 0.275 | 1.03 | 0.231 | 2.57 | 1.35 | 6.61 | 1.128 | 1.128 |
| C1b | 54.73 | 45.43 | 1.89 | 0.275 | 1.03 | 0.231 | 2.57 | 1.35 | 6.61 | 1.126 | 1.126 |
| C2l | 71.49 | 59.33 | 4.18 | 0.575 | 4.57 | 1.155 | 14.09 | 2.77 | 9.58 | 0.987 | 0.987 |
| C2b | 71.49 | 59.33 | 4.18 | 0.611 | 4.57 | 1.155 | 14.09 | 2.77 | 9.58 | 0.987 | 0.987 |
| C3l | 73.01 | 60.60 | 5.96 | 0.886 | 9.25 | 2.227 | 26.35 | 4.68 | 12.89 | 0.585 | 0.585 |
| C3b | 73.01 | 60.60 | 5.96 | 0.872 | 9.25 | 2.227 | 26.35 | 4.58 | 12.88 | 0.644 | 0.644 |
| C4 | 89.31 | 74.13 | 8.04 | 1.239 | 11.68 | 3.260 | 37.25 | 6.83 | 16.74 | 0.811 | 0.811 |
| M9 | 68.53 | 56.88 | 2.78 | 0.344 | 10.60 | 2.640 | 32.63 | 3.80 | 3.37 | 0.621 | 0.621 |
| M10 | 69.12 | 57.37 | 2.74 | 0.346 | 11.94 | 3.216 | 39.54 | 5.24 | 3.49 | 0.699 | 0.699 |
| M11 | 69.12 | 57.37 | 2.91 | 0.388 | 12.79 | 3.657 | 44.62 | 5.22 | 3.91 | 0.593 | 0.593 |
| M12 | 69.12 | 57.37 | 3.20 | 0.450 | 14.10 | 4.494 | 54.87 | 5.11 | 4.61 | 0.580 | 0.580 |

### Other, `overig`

| Class | labour | labour waiting | maint. per h | maint. per km | insurance | interest | depreciation | port dues | other | loading | unloading |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| M0 | 25.09 | 20.81 | 1.60 | 0.290 | 0.59 | 0.080 | 1.28 | 0.40 | 1.82 | 0.000 | 0.000 |
| M1 | 27.45 | 22.78 | 2.13 | 0.383 | 1.77 | 0.270 | 3.65 | 0.66 | 2.36 | 0.000 | 0.000 |
| M2 | 30.83 | 25.59 | 2.03 | 0.396 | 2.33 | 0.350 | 4.78 | 1.15 | 2.40 | 0.000 | 0.000 |
| M3 | 31.85 | 26.44 | 2.13 | 0.410 | 3.07 | 0.469 | 6.30 | 1.48 | 2.60 | 0.000 | 0.000 |
| M4 | 31.45 | 26.10 | 2.39 | 0.415 | 4.45 | 0.693 | 9.39 | 1.68 | 2.84 | 0.000 | 0.000 |
| M5 | 35.92 | 29.81 | 2.62 | 0.463 | 5.76 | 0.898 | 12.21 | 2.22 | 3.42 | 0.000 | 0.000 |
| M6 | 39.95 | 33.16 | 2.62 | 0.453 | 7.13 | 1.498 | 14.73 | 2.57 | 3.25 | 0.000 | 0.000 |
| M7 | 47.47 | 39.40 | 3.11 | 0.473 | 11.76 | 2.580 | 26.86 | 2.87 | 4.00 | 0.000 | 0.000 |
| M8 | 53.64 | 44.52 | 3.06 | 0.463 | 12.84 | 3.019 | 32.49 | 3.43 | 4.17 | 0.000 | 0.000 |
| BO1 | 38.00 | 36.65 | 2.97 | 0.598 | 1.52 | 0.310 | 2.50 | 0.47 | 3.58 | 0.000 | 0.000 |
| BO2 | 40.79 | 38.96 | 3.23 | 0.597 | 1.56 | 0.333 | 2.57 | 0.49 | 3.91 | 0.000 | 0.000 |
| BO3 | 41.98 | 39.98 | 3.22 | 0.589 | 1.64 | 0.358 | 2.66 | 1.12 | 4.10 | 0.000 | 0.000 |
| BO4 | 41.23 | 39.36 | 3.57 | 0.626 | 2.49 | 0.535 | 3.29 | 1.41 | 4.32 | 0.000 | 0.000 |
| BI | 59.05 | 54.36 | 4.14 | 0.537 | 5.64 | 1.340 | 11.91 | 1.83 | 8.02 | 0.000 | 0.000 |
| BII-1 | 63.38 | 59.56 | 4.56 | 0.567 | 6.58 | 1.599 | 13.05 | 2.92 | 8.33 | 0.000 | 0.000 |
| BII-2L | 73.01 | 68.26 | 7.43 | 0.812 | 12.45 | 3.488 | 37.00 | 6.55 | 14.41 | 0.000 | 0.000 |
| BII-2B | 73.32 | 68.51 | 6.85 | 0.751 | 12.26 | 3.441 | 35.35 | 6.68 | 14.15 | 0.000 | 0.000 |
| BII-4 | 93.35 | 87.26 | 12.45 | 1.176 | 20.87 | 7.898 | 85.32 | 11.36 | 23.06 | 0.000 | 0.000 |
| BII-6L | 103.85 | 96.74 | 16.19 | 1.617 | 25.50 | 11.479 | 118.08 | 16.88 | 28.39 | 0.000 | 0.000 |
| BII-6B | 103.85 | 96.74 | 16.19 | 1.469 | 25.50 | 11.479 | 118.08 | 16.54 | 28.35 | 0.000 | 0.000 |
| C1l | 33.60 | 31.51 | 4.00 | 0.808 | 2.15 | 0.437 | 3.69 | 1.32 | 4.65 | 0.000 | 0.000 |
| C1b | 33.60 | 31.51 | 4.00 | 0.770 | 2.15 | 0.437 | 3.69 | 1.46 | 4.66 | 0.000 | 0.000 |
| C2l | 51.65 | 47.59 | 6.23 | 1.141 | 11.38 | 2.587 | 24.20 | 3.94 | 9.56 | 0.000 | 0.000 |
| C2b | 51.65 | 47.59 | 6.23 | 1.155 | 11.38 | 2.587 | 24.20 | 3.62 | 9.53 | 0.000 | 0.000 |
| C3l | 61.74 | 56.07 | 6.17 | 1.137 | 16.64 | 4.464 | 34.30 | 5.85 | 11.65 | 0.000 | 0.000 |
| C3b | 61.74 | 56.07 | 6.17 | 1.127 | 16.64 | 4.464 | 34.30 | 4.18 | 11.47 | 0.000 | 0.000 |
| C4 | 78.11 | 70.26 | 7.85 | 1.676 | 18.82 | 6.066 | 47.12 | 10.73 | 14.63 | 0.000 | 0.000 |
| M9 | 67.00 | 55.61 | 2.72 | 0.443 | 11.32 | 2.980 | 34.47 | 4.07 | 3.66 | 0.000 | 0.000 |
| M10 | 70.90 | 58.86 | 3.22 | 0.521 | 13.57 | 3.624 | 37.14 | 4.82 | 4.34 | 0.000 | 0.000 |
| M11 | 70.90 | 58.86 | 3.43 | 0.603 | 14.25 | 4.080 | 41.62 | 5.96 | 4.84 | 0.000 | 0.000 |
| M12 | 70.90 | 58.86 | 3.78 | 0.655 | 15.37 | 4.993 | 50.97 | 5.98 | 5.69 | 0.000 | 0.000 |

[Back to contents](#contents)

## Vessel dimensions from DTV

Source: the DTV ship-type file, one record per RWS vessel class. The file is `rws_to_cemt.csv`, with 31 classes. The values are written out below.

| Value | DTV field | Used for |
| --- | --- | --- |
| Waterway class of the ship | `CEMT-class` | CEMT preference, choice of a stand-in |
| Capacity | `Load weight maximum [ton]` | choice of a stand-in |
| Beam | `Beam [m]` | beam check, choice of a stand-in |
| Length | `Length [m]` | length check, choice of a stand-in |
| Draught loaded | `Draught loaded [m]` | draught check of a loaded trip |
| Draught empty | `Draught empty [m]` | draught check of an empty trip |
| Height | `Height average [m]` | air draught check, both states |

One mapping is applied: the DTV waterway classes `IVa` and `IVb` become `IV`, and `VIIa` becomes `VIc` (`DTV_CEMT_ALIASES`). The list of classes comes from BIVAS `ship_types`.

| Class | DTV waterway class | Class used | Capacity, t | Beam, m | Length, m | Draught loaded, m | Draught empty, m | Height, m | Vessel reference |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| M0 | 0 | 0 | 139 | 5.00 | 28.0 |  | 1.20 |  | no, a value is missing |
| M1 | I | I | 367 | 5.10 | 39.0 | 2.50 | 1.00 | 4.27 | yes |
| M2 | II | II | 577 | 6.60 | 55.0 | 2.60 | 1.00 | 5.13 | yes |
| M3 | III | III | 796 | 7.20 | 70.0 | 2.60 | 1.00 | 5.32 | yes |
| M4 | III | III | 951 | 8.20 | 73.0 | 2.70 | 1.20 | 5.32 | yes |
| M5 | III | III | 1,171 | 8.20 | 85.0 | 2.70 | 1.20 | 4.95 | yes |
| M6 | IVa | IV | 1,497 | 9.50 | 85.0 | 2.90 | 1.20 | 5.40 | yes |
| M7 | IVa | IV | 2,026 | 9.50 | 105.0 | 3.00 | 1.20 | 5.59 | yes |
| M8 | Va | Va | 2,689 | 11.40 | 110.0 | 3.50 | 1.40 | 6.21 | yes |
| BO1 | I | I | 100 | 5.20 | 55.0 | 1.90 | 1.50 | 6.02 | yes |
| BO2 | II | II | 420 | 6.70 | 61.0 | 2.60 | 1.65 | 6.02 | yes |
| BO3 | - | - | 640 | 7.50 | 78.0 | 2.60 | 2.00 | 6.02 | no, a value is missing |
| BO4 | III | III | 946 | 8.20 | 85.0 | 2.70 | 2.00 | 6.02 | yes |
| BI | IV | IV | 1,478 | 9.50 | 94.0 | 3.00 | 2.06 | 6.02 | yes |
| BII-1 | Va | Va | 2,227 | 11.40 | 92.0 | 3.50 | 2.10 | 6.02 | yes |
| BII-2L | Vb | Vb | 5,495 | 11.40 | 185.0 | 4.00 | 2.16 | 6.93 | yes |
| BII-2B | VIa | VIa | 5,601 | 22.80 | 105.0 | 4.00 | 2.20 | 6.93 | yes |
| BII-4 | VIb | VIb | 11,186 | 22.80 | 193.0 | 4.00 | 1.80 | 9.35 | yes |
| BII-6L | VIc | VIc | 16,757 | 22.80 | 270.0 | 4.00 | 1.80 | 9.35 | yes |
| BII-6B | VIIa | VIc | 16,493 | 34.20 | 195.0 | 4.00 | 1.70 | 9.35 | yes |
| C1l | I | I | 761 | 5.05 | 80.0 | 2.50 | 1.00 | 4.27 | yes |
| C1b | I | I | 740 | 10.10 | 38.5 | 2.50 | 1.00 | 4.27 | yes |
| C2l | IVb | IV | 1,806 | 9.50 | 180.0 | 3.00 | 1.20 | 5.40 | yes |
| C2b | VIa | VIa | 2,260 | 18.50 | 103.0 | 3.00 | 1.20 | 5.40 | yes |
| C3l | Vb | Vb | 5,236 | 11.40 | 180.0 | 3.50 | 1.50 | 6.50 | yes |
| C3b | VIa | VIa | 5,454 | 22.80 | 105.0 | 3.50 | 1.50 | 6.50 | yes |
| C4 | VIb | VIb | 8,145 | 22.80 | 185.0 | 3.50 | 1.50 | 6.50 | yes |
| M9 | Va | Va | 3,900 | 11.40 | 135.0 | 3.50 | 1.40 | 6.36 | yes |
| M10 | VIa | VIa | 3,932 | 13.60 | 110.0 | 4.00 | 1.60 | 7.18 | yes |
| M11 | VIa | VIa | 5,186 | 14.20 | 185.0 | 4.00 | 1.60 | 7.29 | yes |
| M12 | VIa | VIa | 5,900 | 17.00 | 135.0 | 4.00 | 1.60 | 8.37 | yes |

A class with a missing value gets no vessel reference, so its trips are not routed. Nothing is filled in.

The loading ratio of a trip does not use the DTV capacity. It uses the trip's own `Laadvermogen` from IVS.

### How the dimensions choose a stand-in

Only 12 classes have fuel figures. A class without them borrows the figures of the class that is most alike, its stand-in, and the borrowed rate is multiplied by the capacity ratio. "Most alike" is a distance over the DTV values above. Every class with fuel figures is a candidate, and the smallest distance wins. The weights are chosen values, see [Values chosen in the model](#values-chosen-in-the-model).

| Term | Weight | How the difference is measured |
| --- | ---: | --- |
| Family | 1 | 1 if the family differs (motor vessel `M`, push convoy `B`, coupled convoy `C`), otherwise 0 |
| Waterway class | 1 | class steps apart, divided by 10 |
| Capacity | 1 | the absolute natural log of candidate capacity ÷ ship capacity |
| Beam | 0.5 | absolute difference ÷ ship beam |
| Length | 0.5 | absolute difference ÷ ship length |
| Draught loaded | 0.5 | absolute difference ÷ ship draught loaded |
| Draught empty | 0.25 | absolute difference ÷ ship draught empty |

A different family costs 1. On the capacity term, 1 is the same as a capacity 2.7 times larger or smaller. So a class of another family wins only when it is much closer in size and shape than every class of the same family.

**Example: BII-2b, two barges side by side, pushed.** The same family offers only the four-barge BII-4, twice as long and twice the capacity. The coupled unit C3b has the same footprint in the water.

| | BII-2b, needs a rate | C3b | BII-4 |
| --- | --- | --- | --- |
| What it is | two barges side by side, pushed | motor ship with a barge beside it | four barges, pushed |
| Capacity | 5,601 t | 5,454 t | 11,186 t |
| Beam | 22.8 m | 22.8 m | 22.8 m |
| Length | 105 m | 105 m | 193 m |
| Draught loaded | 4.0 m | 3.5 m | 4.0 m |
| Draught empty | 2.20 m | 1.50 m | 1.80 m |
| Waterway class | VIa | VIa | VIb |
| Family term | | 1.000 | 0 |
| Waterway class term | | 0 | 0.100 |
| Capacity term | | 0.027 | 0.692 |
| Beam term | | 0 | 0 |
| Length term | | 0 | 0.419 |
| Draught loaded term | | 0.062 | 0 |
| Draught empty term | | 0.080 | 0.045 |
| **Distance** | | **1.169**, chosen | 1.256 |
| Sizing factor | | 5,601 ÷ 5,454 = 1.03 | 5,601 ÷ 11,186 = 0.50 |

**Example: BII-2l, two barges in line, pushed.** The same family offers the one-barge BII-1, half as long with 40 % of the capacity. The coupled unit C3l has nearly the same length and the same beam.

| | BII-2l, needs a rate | C3l | BII-1 |
| --- | --- | --- | --- |
| What it is | two barges in line, pushed | motor ship with a barge in front | one barge, pushed |
| Capacity | 5,495 t | 5,236 t | 2,227 t |
| Beam | 11.4 m | 11.4 m | 11.4 m |
| Length | 185 m | 180 m | 92 m |
| Draught loaded | 4.0 m | 3.5 m | 3.5 m |
| Draught empty | 2.16 m | 1.50 m | 2.10 m |
| Waterway class | Vb | Vb | Va |
| **Distance** | | **1.201**, chosen | 1.324 |
| Sizing factor | | 5,495 ÷ 5,236 = 1.05 | 5,495 ÷ 2,227 = 2.47 |

The C3l wins on capacity (0.048 against 0.903) and length (0.014 against 0.251). It loses 1 on family. The margin is small: with a family weight of 1.5 or more the BII-1 would win again.

### Which class borrows from which, and why

Seventeen classes have no fuel figures. The table gives the stand-in of each, every term of its distance, the class that came second, and the sizing factor. Draughts is the sum of the loaded and the empty draught term. Distance is the sum of the six terms before it. Trips and litres per km are from the full 2026 run.

| Class | Stand-in | Family | Waterway class | Capacity | Beam | Length | Draughts | Distance | Second, distance | Sizing factor, capacity ÷ capacity | Trips | l/km in the run | Why this class |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | ---: | ---: | --- |
| M4 | M3 | 0 | 0.0 | 0.178 | 0.061 | 0.021 | 0.060 | 0.320 | M6 0.752 | 951 ÷ 796 = 1.19 | 10,904 | 4.3 | same waterway class, capacity 19 % apart |
| M5 | M6 | 0 | 0.1 | 0.246 | 0.079 | 0.000 | 0.037 | 0.462 | M3 0.595 | 1,171 ÷ 1,497 = 0.78 | 12,975 | 5.5 | same length, capacity 28 % apart. The M3 is further in capacity and length |
| M7 | M6 | 0 | 0.0 | 0.303 | 0.000 | 0.095 | 0.017 | 0.415 | M8 0.632 | 2,026 ÷ 1,497 = 1.35 | 5,166 | 9.5 | same beam and waterway class. The M8 is wider, deeper and one class up |
| M10 | M9 | 0 | 0.2 | 0.008 | 0.081 | 0.114 | 0.094 | 0.496 | M12 0.644 | 3,932 ÷ 3,900 = 1.01 | 6,026 | 12.8 | almost the same capacity. Beam and length differ a little |
| M11 | M12 | 0 | 0.0 | 0.129 | 0.099 | 0.135 | 0.000 | 0.363 | M9 0.812 | 5,186 ÷ 5,900 = 0.88 | 4,378 | 15.6 | same waterway class and draught, capacity 14 % apart |
| BO1 | M1 | 1 | 0.0 | 1.300 | 0.010 | 0.145 | 0.241 | 2.696 | M2 3.255 | 100 ÷ 367 = 0.27 | 183 | 0.4 | same waterway class, nearly the same beam. Every push convoy with rows holds over 20 times as much |
| BO2 | M2 | 1 | 0.0 | 0.318 | 0.007 | 0.049 | 0.098 | 1.473 | M1 1.652 | 420 ÷ 577 = 0.73 | 173 | 2.1 | same waterway class and loaded draught, nearly the same beam, capacity 37 % apart |
| BO4 | BII-1 | 0 | 0.2 | 0.856 | 0.195 | 0.041 | 0.161 | 1.453 | M3 1.465 | 946 ÷ 2,227 = 0.42 | 642 | 5.4 | nearest push convoy. The M3 pays the family term and comes second by 0.012 |
| BI | BII-1 | 0 | 0.1 | 0.410 | 0.100 | 0.011 | 0.088 | 0.709 | M6 1.182 | 1,478 ÷ 2,227 = 0.66 | 2,120 | 8.2 | nearest push convoy, one waterway class apart, capacity 51 % apart |
| BII-2l | C3l | 1 | 0.0 | 0.048 | 0.000 | 0.014 | 0.139 | 1.201 | BII-1 1.324 | 5,495 ÷ 5,236 = 1.05 | 739 | 15.3 | same beam and waterway class, length and capacity 3 and 5 % apart. The BII-1 is half as long |
| BII-2b | C3b | 1 | 0.0 | 0.027 | 0.000 | 0.000 | 0.142 | 1.169 | BII-4 1.256 | 5,601 ÷ 5,454 = 1.03 | 1,730 | 21.4 | same beam, length and waterway class, capacity 3 % apart. The BII-4 is twice as long |
| BII-6l | BII-6b | 0 | 0.0 | 0.016 | 0.250 | 0.139 | 0.014 | 0.419 | BII-4 0.647 | 16,757 ÷ 16,493 = 1.02 | 650 | 47.1 | almost the same capacity and the same draught. Beam and length differ |
| C1l | M3 | 1 | 0.2 | 0.045 | 0.213 | 0.062 | 0.020 | 1.540 | M2 1.707 | 761 ÷ 796 = 0.96 | 30 | 3.3 | nearly the same capacity. The coupled classes with rows hold seven times as much |
| C1b | M2 | 1 | 0.1 | 0.249 | 0.173 | 0.214 | 0.020 | 1.756 | M3 1.846 | 740 ÷ 577 = 1.28 | 13 | 4.4 | one waterway class apart and nearest in length. The coupled classes with rows hold seven times as much |
| C2l | M6 | 1 | 0.0 | 0.188 | 0.000 | 0.264 | 0.017 | 1.468 | C3l 1.510 | 1,806 ÷ 1,497 = 1.21 | 466 | 9.7 | same beam and waterway class, capacity 21 % apart. The C3l holds three times as much |
| C2b | C3b | 0 | 0.0 | 0.881 | 0.116 | 0.010 | 0.146 | 1.153 | C3l 1.652 | 2,260 ÷ 5,454 = 0.41 | 36 | 8.6 | same waterway class and nearly the same length. Capacity differs most |
| C4 | C3b | 0 | 0.1 | 0.401 | 0.000 | 0.216 | 0.000 | 0.717 | C3l 0.905 | 8,145 ÷ 5,454 = 1.49 | 1,603 | 28.7 | same beam and draught, one waterway class apart, capacity 49 % apart |

How to read it:

- **Ten classes stay in their own family.** Their family term is 0.
- **Seven classes go to another family.** Their family term is 1, and the stand-in still ends closest. For BO1, BO2, C1l, C1b and C2l the own family has rows only for classes three to twenty times their capacity. For BII-2l and BII-2b a coupled unit has the same footprint.
- **Four choices are close.** BO4 (0.012 ahead of the M3), C2l (0.042 ahead of the C3l), BII-2b (0.087 ahead of the BII-4) and BII-2l (0.123 ahead of the BII-1). A different family weight would change them. With 1.5 or more, BII-2l, BII-2b and C2l return to their own family. With 0.5, BO4 and BI go to a motor ship.
- **BO1 stays doubtful.** Its capacity of 100 t is small for a convoy of 55 by 5.2 m, so the factor 0.27 gives 0.4 l/km, where the M1 itself burns 1.7. It makes 183 trips.

To trace one row: take the two classes from the table of dimensions above, work out each term with the weights, and add them. The result column `fuel_proxy_distance_terms` holds the same terms for every trip section that borrowed a rate.

A pushed convoy may burn somewhat more than a coupled unit of the same size, because the push boat is a separate hull. No source gives a figure for a two-barge convoy, so this cannot be checked. The rates of BII-2l and BII-2b may be a little low.

[Back to contents](#contents)

## Network and limits from EuRIS

Section length, speed, waterway class and the limits of fairways, locks and bridges are read from the EuRIS files. No value is typed in. See [EuRIS inputs](euris-inputs.md) for every attribute.

[Back to contents](#contents)

## Values chosen in the model

These are not taken from a source. Each run records the ones it uses in `run_metadata.json`.

The penalty hours for limits a vessel does not meet are a model choice. The beam, length and CEMT values and the split by country were taken over from the prototype route search of fis-crawler (`assign.py`). They are deterrents, not measured costs. BIVAS works differently: it treats length and beam as hard limits and relaxes them only when a trip has no route, with a penalty in minutes per metre or decimetre over the limit per km sailed (requirement R0016).

| Value | Number | Where it is set |
| --- | --- | --- |
| Fuel price | 1.20 EUR per litre | run script, `ScenarioCostParameters` |
| Interest rate | 3.0 % | run script, `ScenarioCostParameters` |
| Cargo waiting time | 1.0 h per loaded trip | run script, `ScenarioCostParameters` |
| Idle fuel factor | 0.15 of the hourly sailing use | default of `ScenarioCostParameters` |
| Lock passage time | 0.5 h per lock | default of `EurisLimitRules` |
| Beam and length penalty | 1,000 h, taken over from fis-crawler | defaults of `NavigabilityPenalties` |
| Beam penalty abroad | 5 h per metre over the limit, taken over from fis-crawler | default of `NavigabilityPenalties` |
| Draught and air draught penalty | 0 h, reported only. Depths and clearances depend on water levels, which are not read yet | defaults of `NavigabilityPenalties` |
| CEMT preference and sea penalty | 1,000 h (taken over from fis-crawler) and 100,000 h | defaults of `RoutePreferences` |
| Weir canal penalty | 1,000 h on a section that passes a weir, so vessels take the lock beside it | default of `RoutePreferences.weir_h` |
| Rounding of the load for the route search | steps of 0.05 | run script, `AssignmentSettings` |
| Stand-in weights, version `v3` | family 1, CEMT class 1, capacity 1, beam 0.5, length 0.5, loaded draught 0.5, empty draught 0.25. Every class with fuel figures competes, see [How the dimensions choose a stand-in](#how-the-dimensions-choose-a-stand-in) | defaults of `FuelProxyWeights` |
| Size scaling of a borrowed fuel rate | capacity of the ship ÷ capacity of the stand-in | `FuelProxyWeights.capacity_scaling_exponent`, default 1. Leave-one-out test: mean error 38 % without scaling, 22 % with it |
| Decimals of a derived loading position | 2 | `DERIVED_POSITION_DIGITS` |
| IVS vessel labels | `B01`, `B02`, `B04` read as `BO1`, `BO2`, `BO4` | `IVS_SK_CODE_CROSSWALK` |

[Back to contents](#contents)

## Read in the sources but not used

| Value | Source | Why not used |
| --- | --- | --- |
| Share of loaded kilometres: 87, 85 and 70 % for the M8 and larger, 75, 70 and 60 % for the M1, M2 and M6 | STREAM Table 71 | The model prices every trip, loaded or empty, on its own |
| Engine energy in kWh per km | STREAM Tables 54 and 55 | The diesel column is used. See the open points |
| Emission factors per tonne-km | STREAM Tables 22 to 27 | Used once, as a check on the diesel figures |
| Ship draughts and sailing speeds of the STREAM model | STREAM Tables 99 to 103 | Dimensions come from DTV and speeds from EuRIS |
| BIVAS network, fleet, trip and speed tables | BIVAS database | Not part of this model |

[Back to contents](#contents)

## Open points

- **Empty sailing.** STREAM has no figure for empty sailing alone. An empty trip reads the light figure. CE Delft could give the loaded and the empty figure behind each average.
- **Two STREAM columns.** In Tables 54 and 55 the kWh column implies 1.82 times the printed megajoules. The STREAM emission factors agree with the megajoule column, which the model uses. To be confirmed by CE Delft.
- **Container positions.** They are an estimate made here from STREAM numbers, not a STREAM figure.
- **Redistribution.** This page holds STREAM, BIVAS and DTV values. The code licence does not establish the right to redistribute them. Check this before the page is published.

[Back to contents](#contents)
