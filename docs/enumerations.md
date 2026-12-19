# Enumerations and controlled vocabularies

Every value in this page is a closed set. Any other value raises `ValidationError` at the boundary rather than silently defaulting. All enumerations are `StrEnum` members defined in `src/iww_route_assignment/domain/enums.py`, so the string in a CSV cell, a configuration field or an output column is identical to the Python member value.

## Contents

1. [How to read this page](#how-to-read-this-page)
2. [IVS format and preparation options](#ivs-format-and-preparation-options)
3. [Loading category](#loading-category)
4. [Fuel resolution policy](#fuel-resolution-policy)
5. [Fuel resolution method](#fuel-resolution-method)
6. [Confidence](#confidence)
7. [Trip rejection reason](#trip-rejection-reason)
8. [Waterway CEMT classes](#waterway-cemt-classes)
9. [Vessel classes and families](#vessel-classes-and-families)
10. [Structure type](#structure-type)
11. [Restriction type](#restriction-type)
12. [Navigability status](#navigability-status)
13. [Route cost metric](#route-cost-metric)
14. [Trip status](#trip-status)
15. [Penalty type](#penalty-type)
16. [Assignment run options](#assignment-run-options)

## How to read this page

Each table gives the literal value, its meaning and where it appears.

| Direction | Meaning |
| --- | --- |
| Input | You choose the value in a CSV cell or a field of `AssignmentConfig`. |
| Output | The library writes the value into a result column or report. |
| Internal | The value exists in the Python API but has no direct CSV column. |

[Back to contents](#contents)

## IVS format and preparation options

`IvsFormat`: `weekmonitor` uses the Dutch weekly columns; `extended_2026` uses `Pseudo_ReisID`, `SK_CODE`, `Segment` and declared `Lading` units. Neither consumes observed route measurements.

| Preparation option | Meaning |
| --- | --- |
| `--format` | Required: `weekmonitor` or `extended_2026`. |
| `--cargo-weight-unit` | `t` or `kg`; required for extended, weekly accepts only `kg`. Declared extended units are recorded assumptions. |
| `--drop-export-index` | Explicit permission to discard one raw `Unnamed: 0` export index, recording a note. |
| `--arc-profiles` | Required supplied directed edge snapshots. |
| `--route-sequences` | Required ordered traversals; no route search. |
| `--trip-routes` | Optional explicit trip-to-route mapping, needed for ambiguous OD alternatives. |
| `--vessel-types` | Optional verified source-code crosswalk when no observed vessel class is available. Not an automatic BIVAS-ID join. |
| `--appearance-map` | Optional sourced NSTR chapter mapping for weekly data. |
| `--dataset-label` | Namespace for source IDs; defaults to the source file stem. |
| `--output` | Required arc-request CSV destination; rejection and preparation reports are written alongside. |

Fuel has no cargo/profile selector. Notebook `selected_source` must explicitly be `general` or `container`; this chooses a complete source dataset before costing, not a goods type for each request. Conflicting observations cannot coexist under the same fuel key. Notebook `value_unit` must explicitly be `MJ_per_km` or `l_per_km`. Stored rates are always litres per km.

[Back to contents](#contents)

## Loading category

`LoadingCategory`. Direction: internal and output.

| Value | Meaning | Loading position, M8 and larger | M1, M2 and M6 |
| --- | --- | --- | --- |
| `light` | Source column for light goods. | 0.40 | 0.45 |
| `medium` | Source column for medium goods. | 0.65 | 0.75 |
| `heavy` | Source column for heavy goods. | 0.80 | 0.90 |

STREAM defines them as kinds of goods by weight. Each one belongs to a loading position: the share of its capacity the ship carries on a loaded trip. The positions differ per vessel class and are stored in every row of the fuel table. Those of the container classes are in [Reference values](reference-values-and-data.md#loading-positions). They name the three observed columns `diesel_light_l_per_km`, `diesel_medium_l_per_km` and `diesel_heavy_l_per_km`.

The CSV runner never sets a category directly. It passes the continuous `loading_ratio` column, and the provider interpolates linearly between the two adjacent loading positions of the fuel row. The Python API accepts either `loading_ratio` or `loading_category`, and exactly one of the two must be supplied.

`LoadingAnchors` holds the three positions of one fuel row and requires `0 <= light < medium < heavy <= 1`. It has no default and is not a run option. A ratio below the light position reads the light figure, a ratio above the heavy position reads the heavy figure, and the result carries a note.

Result columns `fuel_lower_loading_category` and `fuel_upper_loading_category` report the two categories used. Equal values mean no loading interpolation took place.

[Back to contents](#contents)

## Fuel resolution policy

`FuelResolutionPolicy`. Direction: input. Set through `AssignmentConfig.fuel_policy`, or the `policy` argument of `load_fuel_provider` and `TableFuelConsumptionProvider`. Default `audited_proxy`.

This is the single most consequential run option, because it decides whether a gap in the fuel table stops the run or is filled with a recorded substitute.

| Value | Allowed steps | Behaviour on a gap |
| --- | --- | --- |
| `strict` | 1 and 2 only | Raises `FuelCoverageError` and the run stops. |
| `audited_proxy` | 1 to 5 | Substitutes the nearest deterministic option and records how. |

The resolution ladder, in order, stopping at the first step that succeeds:

| Step | Description | Method recorded | Confidence |
| --- | --- | --- | --- |
| 1 | Exact vessel class and waterway class. | `observed` or `loading_interpolated` | `high` |
| 2 | Observed waterway classes both below and above the request, interpolated on CEMT rank. | `waterway_interpolated` | `medium` |
| 3 | Nearest observed waterway class when the request lies outside the observed range. | `waterway_proxy` | `low` |
| 4 | Nearest vessel class with fuel rows, by weighted attribute distance. A different family adds `family_mismatch` to the distance. The borrowed rate is scaled by the capacity ratio. | `vessel_proxy` | `low` |
| 5 | Explicit compatibility provider, only through `FallbackFuelConsumptionProvider`. | `stream_fallback` | `fallback` |

Choose `strict` when you must prove that every cost figure rests on a real observation, for example a reference or acceptance run. Choose `audited_proxy` for exploratory and full-network runs, and then control quality with `run.max_low_or_fallback_share` rather than by turning proxies off.

Step 3 selects the nearest observed boundary and copies it. It never extrapolates a trend beyond the observed range. Step 4 is only available for vessel classes that also appear in `vessel_references.csv`, because it needs the attributes to measure distance; without a reference row the provider raises `FuelCoverageError` even under `audited_proxy`.

### Which steps run on every request

The numbering is a fallback order, not five steps executed in sequence. Exactly one path is taken per request.

| Always attempted, every request | Attempted only if the previous attempt failed |
| --- | --- |
| Input validation. | Step 2, bounded waterway interpolation. |
| Vessel row lookup, which decides whether step 4 is even considered. | Step 3, nearest waterway boundary, `audited_proxy` only. |
| Step 1, exact waterway match, once vessel rows are found. | Step 4, nearest vessel proxy, `audited_proxy` only, and only for a vessel that also has a `vessel_references.csv` row. |
| Interpolation between loading positions against whichever waterway row is selected. This is not policy-gated. | Step 5, an explicit `FallbackFuelConsumptionProvider` wrapper, triggered only when the primary raises `FuelCoverageError`. |

Under `strict`, only steps 1 and 2 are ever reachable; anything that would need step 3 or 4 raises `FuelCoverageError` and stops the run immediately, because `run_cost_case.py` does not catch it. No output files are written for that run.

`load_fuel_provider`, and therefore the standard case runner, never wraps the table provider in `FallbackFuelConsumptionProvider`. Step 5 is only reachable from code that constructs that wrapper explicitly; it is dead in the standard runner.

[Back to contents](#contents)

## Fuel resolution method

`FuelResolutionMethod`. Direction: output only, in result column `fuel_method` and in the `method_counts` block of `validation_report.json`. It records the most consequential derivation used, so a vessel proxy that also required loading interpolation reports `vessel_proxy`.

| Value | Meaning |
| --- | --- |
| `observed` | A source row was used directly, with no interpolation. |
| `loading_interpolated` | One source row, interpolated between two loading positions. |
| `waterway_interpolated` | Two source rows, interpolated between bounding CEMT classes. |
| `waterway_proxy` | The nearest observed CEMT class was copied without extrapolation. |
| `vessel_proxy` | A different vessel class supplied the rate, scaled by the capacity ratio. |
| `stream_fallback` | The primary provider had no coverage and a labelled compatibility provider answered. |

Every method also writes `fuel_source_row_ids` and `fuel_source_datasets`, so any figure can be traced back to its source rows. `vessel_proxy` additionally writes `fuel_proxy_distance`, `fuel_proxy_capacity_scale`, `fuel_proxy_distance_terms` and `fuel_proxy_weights_version`.

[Back to contents](#contents)

## Confidence

`Confidence`. Direction: output only, in result column `fuel_confidence` and in the `confidence_counts` block of `validation_report.json`. It is a qualitative label attached by the resolution ladder, not a statistical interval.

| Value | Meaning | Counts towards the share limit |
| --- | --- | --- |
| `high` | Exact source row, with loading interpolation at most. | No |
| `medium` | Interpolated between two bounding observed waterway classes. | No |
| `low` | A nearest waterway boundary or a vessel proxy was needed. | Yes |
| `fallback` | An external compatibility provider answered. | Yes |

`low` and `fallback` rows are summed into `low_or_fallback_count` and `low_or_fallback_share` by `summarise_fuel_resolutions`. The case runner compares that share with `run.max_low_or_fallback_share` and fails the run when the limit is exceeded, after writing the outputs so the breach can be inspected.

[Back to contents](#contents)

## Trip rejection reason

`TripRejectionReason`. Direction: output only, used by the IVS trip preparation adapters in `iww_route_assignment.io.ivs` when a source trip cannot become an arc-cost request. Rejections are reported, never dropped silently.

| Value | Meaning |
| --- | --- |
| `unknown_vessel_type` | The source ship-type identifier is absent from `vessel_type_map.csv`. |
| `missing_arc_sequence` | No unique supplied route or explicit trip-route association is available. |
| `missing_cargo_weight` | The transported weight is absent and the trip is not recorded as empty. |
| `non_positive_capacity` | The recorded capacity is zero or negative, so no loading ratio can be derived. |
| `unknown_appearance` | The cargo code does not map to an appearance in `nstr_appearance_map.csv`. |
| `invalid_request` | The assembled request failed domain validation, for example a loading ratio outside 0 to 1. |

[Back to contents](#contents)

## Waterway CEMT classes

Defined by `CEMT_ORDER` in `domain/classifications.py`. The order is meaningful: the index is the rank used for interpolation and nearest-class selection.

| Rank | Class |
| --- | --- |
| 0 | `0` |
| 1 | `I` |
| 2 | `II` |
| 3 | `III` |
| 4 | `IV` |
| 5 | `Va` |
| 6 | `Vb` |
| 7 | `VIa` |
| 8 | `VIb` |
| 9 | `VIc` |
| 10 | `VII` |

Accepted aliases, normalised case-insensitively: `IVA` to `IV`, `VA` to `Va`, `VB` to `Vb`, `VIA` to `VIa`, `VIB` to `VIb`, `VIC` to `VIc`. Any other value raises `ValidationError`.

Interpolation is linear in rank, not in a physical dimension. This is a modelling assumption of the fuel provider.

[Back to contents](#contents)

## Vessel classes and families

RWS vessel classes are open text, not a closed enumeration, because the supported set is defined by your `fuel_observations.csv` and `vessel_references.csv`. They are normalised before comparison: surrounding whitespace is removed, `M` followed by digits is upper-cased, and the final length or beam letter of a convoy label is lower-cased, so `BII-2B` and `BII-2b` (or `C3L` and `C3l`) are the same class. Only letter case is canonicalised: different codes such as `B04` and `BO4` remain different and need a verified crosswalk. The confirmed IVS crosswalk `io.IVS_SK_CODE_CROSSWALK` maps `B01`, `B02` and `B04` to `BO1`, `BO2` and `BO4`. The assignment applies it through `VesselCatalogue(class_aliases=...)`.

`vessel_family` derives a coarse family from the first letter. In step 4 a candidate of another family pays `family_mismatch` in the distance. Every class with fuel rows competes.

| Family | Derived from | Meaning |
| --- | --- | --- |
| `motor_vessel` | Class starting with `M` | Self-propelled motor vessel. |
| `push_convoy` | Class starting with `B` | Pushed barge convoy. |
| `coupled_convoy` | Class starting with `C` | Coupled convoy. |
| `other` | Anything else | Classes outside `M`, `B` and `C`, together one family. |

Proxy distance is the weighted sum of the terms below, from `FuelProxyWeights`. The default weights are version `v3` and are an initial, versioned assumption rather than a calibrated result. The version is written to every proxied result row. A borrowed rate is sized to the ship: it is multiplied by (capacity of the ship / capacity of the stand-in) to the power `capacity_scaling_exponent`. The default is 1, the capacity ratio itself. 0 switches the sizing off. Example: the M7 of 2,026 t borrows 5.83 l/km from the M6 of 1,497 t. 2,026 / 1,497 = 1.353, so the M7 gets 7.89 l/km. The factor is written to `fuel_proxy_capacity_scale`.

| Term | Default weight | Normalisation |
| --- | --- | --- |
| `family_mismatch` | 1.0 | 1 when families differ, otherwise 0. |
| `cemt_rank` | 1.0 | Rank difference divided by the rank range. |
| `log_capacity` | 1.0 | Absolute log ratio of capacity. |
| `beam` | 0.5 | Relative difference to the target. |
| `length` | 0.5 | Relative difference to the target. |
| `draught_loaded` | 0.5 | Relative difference to the target. |
| `draught_empty` | 0.25 | Relative difference to the target. |

Ties are broken by the sorted class label, so proxy selection does not depend on input row order.

[Back to contents](#contents)

## Structure type

`StructureType`. Direction: input in `arc_restrictions.csv` and output in navigability findings.

| Value | Meaning |
| --- | --- |
| `waterway` | Fairway section limits, such as permitted draught or dimensions. |
| `bridge` | Fixed or movable bridge; usually an air-draught limit. |
| `lock` | Lock chamber; usually length, beam and draught limits. |
| `weir` | Weir or barrier; usually a closure state. |

[Back to contents](#contents)

## Restriction type

`RestrictionType`. Direction: output in navigability findings.

| Value | Meaning |
| --- | --- |
| `length` | Vessel length exceeds `max_length_m`. |
| `beam` | Beam plus beam clearance exceeds `max_beam_m`. |
| `draught` | Draught plus under-keel clearance exceeds `max_draught_m`. |
| `air_draught` | Air draught plus air clearance exceeds `max_air_draught_m`, or air draught is unknown. |
| `dangerous_goods` | Vessel carries dangerous goods where they are not permitted. |
| `closed` | Structure is closed (`is_open` false). |
| `coverage` | Arc has no restriction rows while coverage is required. |

[Back to contents](#contents)

## Navigability status

`NavigabilityStatus`. Direction: output. Ordered from permissive to blocking; an arc or route takes its most restrictive status.

| Value | Meaning | Routing use |
| --- | --- | --- |
| `navigable` | No finding. | Permitted. |
| `undetermined` | Missing vessel value or missing restriction coverage. | Strict mask: excluded unless `allow_undetermined=True`. Assignment: `undetermined_h`. |
| `not_navigable` | A restriction is violated. | Strict mask: excluded. Assignment: a penalty for the limit type. |

Run options: `require_coverage` (default `true`) makes uncovered arcs `undetermined`; `allow_undetermined` (default `false`) admits `undetermined` arcs in `navigable_arc_mask`. `NavigabilityMargins` holds `under_keel_clearance_m`, `air_clearance_m` and `beam_clearance_m`, each defaulting to zero. See [Navigability](navigability.md).

[Back to contents](#contents)

## Route cost metric

`RouteCostMetric`. Direction: input in `AssignmentSettings.metric`, output in `trips.route_metric`.

| Value | Meaning |
| --- | --- |
| `travel_cost_eur` | Default. The route search minimises the cost function's `choice_cost_eur`, with penalty hours priced at the vessel's hourly rate. |
| `travel_time` | The route search minimises movement time, lock time and penalty hours. |

Both report the full cost of the chosen route.

[Back to contents](#contents)

## Trip status

`TripStatus`. Direction: output in `trips.status`. Checks run in this order and the first failure wins.

| Value | Meaning |
| --- | --- |
| `snap_fail` | Origin or destination point is missing, unreadable or further than `max_snap_distance_m` from the network. |
| `vessel_fail` | The vessel class has no vessel reference. |
| `cost_fail` | No cost rate for the class and appearance, no cargo weight or no capacity for a loaded trip, or fuel could not be resolved. |
| `no_path` | Origin and destination lie in different connected parts of the network. |
| `success` | Routed and priced. |

[Back to contents](#contents)

## Penalty type

`PenaltyType`. Direction: output in `voyage_edges.penalty_<value>_h` and `penalised_edges.penalty_type`.

| Value | Kind | Applies when |
| --- | --- | --- |
| `beam` | physical limit | The vessel is wider than the narrowest structure or fairway on the arc. |
| `length` | physical limit | The vessel is longer than the shortest lock on the arc. |
| `draught` | physical limit | The vessel draught exceeds a lock or fairway draught. |
| `air_draught` | physical limit | The vessel is higher than a fixed bridge. |
| `undetermined` | physical limit | A limit exists but the vessel value is unknown. |
| `cemt` | preference | The vessel CEMT class is above the waterway class. |
| `sea` | preference | The water name is a sea name. |
| `weir` | preference | The edge is a weir canal. Vessels cannot pass a weir and use the lock beside it. |

Penalty hours are set in `NavigabilityPenalties` and `RoutePreferences`. See [Traffic assignment](assignment.md#penalties).

[Back to contents](#contents)

## Assignment run options

`MissingCostPolicy` in `AssignmentSettings.on_missing_cost`:

| Value | Meaning |
| --- | --- |
| `reject` | Default. Trips without cost rates get `cost_fail` and the run continues. |
| `fail` | The run stops and lists the missing vessel class and appearance pairs. |

`DuplicateTripRule` in `read_assignment_trips(duplicate_trip_ids=...)`:

| Value | Meaning |
| --- | --- |
| `fail` | Default. A repeated trip id stops the read. |
| `exclude` | Every row of a repeated trip id is removed and counted. No row is chosen over another. |

Other assignment options, with defaults:

| Option | Default | Meaning |
| --- | --- | --- |
| `routing_ratio_step` | `0.05` | Rounds the loading ratio for the search. `None` searches with the exact load. |
| `points_crs` | `EPSG:28992` | CRS of the trip points. |
| `origin_column`, `destination_column` | `Eerste_Geom`, `Laatste_Geom` | Point columns to route between. |
| `max_snap_distance_m` | `None` | Snap limit in metres. |
| `n_workers` | `1` | Worker processes. |
| `origins_per_search` | `256` | Origins per Dijkstra call. |
| `EurisLimitRules.lock_passage_time_h` | `0.5` | Reported time per lock. |
| `EurisLimitRules.fairway_length` | `False` | Adds the fairway length limit. |
| `departure_column` | `Eerste_Tijdstip` | Column with the start time of a trip. Kept as `departure_time` and used by the period filter. `None` skips it. |
| `VesselCatalogue.class_aliases` | empty | Explicit source label to vessel class mapping. Use `io.IVS_SK_CODE_CROSSWALK` for IVS. |

`io.audit_assignment_outputs` options, with defaults:

| Option | Default | Meaning |
| --- | --- | --- |
| `structures` | `None` | The structures folder the run read. Leave out for a run without one. |
| `route_sample` | `None` | Number of routed trips for the independent shortest-path search. `None` searches every routed trip. Every other check always covers every row. |
| `seed` | `0` | Seed of that sample. |

`LockSimulationSettings` options, with defaults. See [Lock queue simulation](lock-simulation.md#settings).

| Option | Default | Meaning |
| --- | --- | --- |
| `reroute` | `True` | Vessels may change route for a long queue. `False` keeps the queues without rerouting. |
| `reroute_threshold_h` | `0.5` | Smallest expected wait ahead, and smallest saving, for a reroute. |
| `lookahead_h` | `8.0` | Hours of sailing within which a vessel knows the lock queues. `None` for every queue. |
| `window_start`, `window_end` | `None` | Simulate only trips that depart in this period. The end is not included. |
| `start_side` | `A` | Side every chamber starts on: `A`, the `from_node` side of its section, or `B`. |
| `keep_logbook` | `False` | Keeps a log of every chamber move. Uses much memory. |
| `exhaustive_search` | `False` | Searches the whole network at every reroute check. Same decisions, slower. |

`LockSimulator.from_directory` options: `default_operation_time_min` (`30`), the chamber time when the data has none, and `max_distance_m` (`None`), beyond which a lock is not placed on its section.

Other options added with the lock module:

| Option | Default | Meaning |
| --- | --- | --- |
| `EurisLimitRules.weir_canal_pattern` | `stuwkanaal` | Sections whose name matches are weir canals. `None` marks none. |
| `RoutePreferences.weir_h` | `1000` | Penalty hours on a weir canal, so the lock canal beside it is used. |
| `read_assignment_trips(departure_column=...)` | by layout | Column with the departure time for the lock simulation. `run_assignment` passes `AssignmentSettings.departure_column`. |

Validation options (`validation.compare_period`, `validation.edge_metrics`, `validation.example_trips`): `start` and `end` of a period by first waypoint, the end not included. `minimum` (`20`) observed trips for a section to count in the within-10 % and within-25 % shares. `per_group` (`5`), `minimum_edges` (`6`) and `seed` (`42`) for the example trips of the comparison map. `selected` (none) for `example_trips`: a mapping of a label to trips that replaces the draw. `per_section` (`25`) trips listed per section in its penalty table. `minimum` (`200`) trips per period for a value to be shown by `plot_grouped_f1`.

`AssignmentConfig` options for `io.run_assignment`, with defaults:

| Option | Default | Meaning |
| --- | --- | --- |
| `lock_simulation` | `None` | `None` runs without the lock module, with a fixed passage time per lock. A `LockSimulationSettings` replays the routes with lock queues and rerouting. Needs the `simulation` extra. |
| `scenario` | none, required | Fuel price, interest rate, cargo waiting time and idle fuel factor. |
| `cargo_weight_unit` | none, required | Unit of the cargo column, `t` or `kg`. |
| `settings`, `penalties`, `preferences`, `limit_rules` | library defaults | The settings objects described above. |
| `class_aliases` | `IVS_SK_CODE_CROSSWALK` | Source label to vessel class mapping. |
| `ivs_format` | `extended_2026` | Layout of the trip export. |
| `drop_export_index` | `True` | Drops an unnamed index column of the export. |
| `duplicate_trip_ids` | `exclude` | What to do with a repeated trip id. |
| `fuel_policy` | `audited_proxy` | See [fuel resolution policy](#fuel-resolution-policy). |
| `period_start`, `period_end` | `None` | Keep trips that start in this period. The end is exclusive. |
| `sample_size`, `sample_seed` | `None`, `1` | Route a random sample of this size. The seed fixes the sample. |
| `dataset_label` | file name of the trips | Prefix of every `trip_id`. |

`run_assignment(..., write_map=True)` writes the interactive map. `False` skips it.

Options of the map writer `io.write_assignment_map`:

| Option | Default | Meaning |
| --- | --- | --- |
| `title` | Traffic assignment | Heading of the page. |
| `other` | `None` | A second result for the same trips. Its routes are drawn dotted in trip mode. |
| `max_trips` | `300` | Runs with more trips leave out the trip picker, to keep the file small. |
| `simplify_tolerance_deg` | `0.0003` | Line simplification in degrees. `0` keeps every point. |
| `include_unused` | `True` | Draws the unused network in grey. |
| `origin_destination` | `None` | Text per trip id, such as `NLRTM to BEANR`, for the table of trips with penalty hours. `run_assignment` fills it from the trips. |
| `penalty_trips_per_section` | `25` | Most trips listed per section in that table. `0` leaves the table out. |
| `trip_labels` | `None` | Short names for trips in the trip picker, keyed by trip id with or without its dataset prefix. Labelled trips are listed first. |

Map measures: `trips`, `cargo_t` and `cost_eur` on every map (`io.viewer.MEASURES`). Then `penalty_<type>_h` for each penalty type with hours in the run, in the order beam, length, draught, air draught, undetermined, CEMT, sea, and `penalty_total_h` when there is at least one. `io.viewer.map_measures(result)` returns the list of one run.

Options of the reference build:

| Option | Values | Meaning |
| --- | --- | --- |
| `extract_parameter_tables(cost_set=...)` | an `Id` of BIVAS `travel_costs`, default `3` | The cost set. `3` is Kostenkengetallen 2021. `read_bivas_cost_sets` lists them. |
| `prepare_notebook_fuel_observations(loading_positions=...)` | a table with one row per vessel class | The loading ratios the three figures belong to, and their source. Required. |
| `prepare_notebook_fuel_observations(value_unit=...)` | `MJ_per_km`, `l_per_km` | Unit of the source values. Required. `MJ_per_km` is divided by `diesel_energy_mj_per_l`, default 36. |

[Back to contents](#contents)
