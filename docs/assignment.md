# Traffic assignment

## Contents

1. [In short](#in-short)
2. [Inputs](#inputs)
3. [How a run works](#how-a-run-works)
4. [How the cost function chooses the route](#how-the-cost-function-chooses-the-route)
5. [Penalties](#penalties)
6. [Settings](#settings)
7. [Outputs](#outputs)
8. [Running it](#running-it)
9. [What not to conclude](#what-not-to-conclude)
10. [Assumptions and open points](#assumptions-and-open-points)

## In short

- Each IVS trip becomes a trip between two points on the network.
- The route search minimises the cost function's route-choice cost by default (`travel_cost_eur`). Time only (`travel_time`) is the alternative.
- Physical limits and route preferences add penalty hours to the route-choice weight. They never enter reported time or cost.
- Each chosen route is then priced again with the trip's exact load. The fixed cargo-handling cost is added once per trip.
- Every trip gets a status. Failures carry a reason and are never dropped.

[Back to contents](#contents)

## Inputs

| Input | Contract | Built by |
| --- | --- | --- |
| Trips with points | `AssignmentTrips` | `io.read_assignment_trips` from an IVS export |
| Network | `AssignmentNetwork` of `NetworkEdge` | `io.load_euris_inputs`, see [EuRIS inputs](euris-inputs.md) |
| Physical limits per arc | `ArcRestriction` | `io.load_euris_inputs` |
| Cost rates, fuel, scenario | `CostInputs` | `io.load_cost_rates_csv`, `io.load_fuel_provider` |
| Vessel dimensions | `VesselCatalogue` | `io.load_vessel_references_csv`, `io.load_navigability_vessels_csv` |

`io.run_assignment` builds all five from an `AssignmentPaths` and an `AssignmentConfig`. See [Workflow](workflow.md). The source name of every column is in [Data lineage](data-lineage.md).

Trips are read with the same IVS reader as the cost case, so the cargo unit must be declared and repeated trip ids must be handled explicitly. The assignment adds one segment rule: `Overig` maps to the appearance `overig`.

A vessel class must be in the vessel references. Labels such as `B04` and `BO4` are different classes unless `VesselCatalogue(class_aliases=...)` states otherwise. `io.IVS_SK_CODE_CROSSWALK` is the confirmed IVS mapping: `B01`, `B02` and `B04` are `BO1`, `BO2` and `BO4`. `B03` is not mapped, because `BO3` has no vessel reference.

[Back to contents](#contents)

## How a run works

```mermaid
flowchart LR
    T[Trips] --> S[Snap points to network]
    S --> C[Check vessel and cost inputs]
    C --> K[Group by routing key]
    K --> W[Edge weights from cost function plus penalties]
    W --> D[Shortest path per origin]
    D --> P[Reprice route with exact load]
    P --> A[Sum per edge]
```

1. **Snap.** Each point goes to the nearest edge, then to the nearer node of that edge. Distances are measured in EPSG:3035.
2. **Check.** The status becomes `snap_fail`, `vessel_fail` or `cost_fail` if something is missing. Checks run in that order and the first failure wins.
3. **Group.** Trips, each one ship, with the same routing key share edge weights. For `travel_time` the key is the vessel class and whether it is loaded. For `travel_cost_eur` it also holds the appearance and the rounded loading ratio. One search from each origin serves the whole group. Each trip is still priced alone with its own exact load.
4. **Search.** One Dijkstra search per routing key and origin node serves every trip from that node. The network is undirected.
5. **Price.** The chosen route is priced with the cost function at the exact loading ratio. The fixed cost is added once.
6. **Sum.** Trips, cargo, time, cost, fuel and penalties are summed per edge.

[Back to contents](#contents)

## How the cost function chooses the route

The search weight of an edge comes from `calculate_arc_cost_arrays`, the same formula that prices the route afterwards.

| Metric | Edge weight |
| --- | --- |
| `travel_cost_eur` | `choice_cost_eur`: distance cost, hourly costs and fuel over reported time, plus penalty hours at the vessel's hourly rate |
| `travel_time` | movement time plus lock time plus penalty hours |

Fuel per edge uses the edge's CEMT class. An edge without a class uses the vessel's own class.

Lock time is the number of locks on the section times 0.5 h (`EurisLimitRules.lock_passage_time_h`). It is reported time, priced at the hourly rate, and burns idle fuel. It is the same for every vessel and direction and has no waiting.

Terms used here:

- **Vessel class**: the RWS class from `SK_CODE`. It selects cost rates, fuel and dimensions.
- **Appearance**: the cargo type that selects the cost-rate row (`droge_bulk`, `natte_bulk`, `container`, `overig`), from the IVS `Segment` column.
- **Loading ratio**: cargo divided by capacity. It sets fuel and, with the cargo, the fixed cost.
- **Rounded load**: the loading ratio rounded by `routing_ratio_step`, for the search only.

`routing_ratio_step` rounds the loading ratio used for the search, for example to multiples of 0.05. Trips can then share a search. Reported cost always uses the exact ratio. A loaded trip never rounds to 0.

[Back to contents](#contents)

## Penalties

Penalties add hours to the route-choice weight. Each is set in a settings object.

| Kind | Settings | Applies when | Default |
| --- | --- | --- | --- |
| Beam | `NavigabilityPenalties.beam_h` | the vessel is wider than the narrowest lock, bridge or fairway on an arc with a Dutch structure | 1000 h |
| Beam abroad | `NavigabilityPenalties.beam_abroad_h_per_m` | as above, at a structure outside `flat_beam_countries` | 5 h per metre over |
| Length | `NavigabilityPenalties.length_h` | the vessel is longer than the shortest lock on the arc | 1000 h |
| Draught | `NavigabilityPenalties.draught_h` | the vessel draught exceeds a lock or fairway draught | 0 h, reported only |
| Air draught | `NavigabilityPenalties.air_draught_h` | the vessel is higher than a fixed bridge | 0 h, reported only |
| Undetermined | `NavigabilityPenalties.undetermined_h` | a limit exists but the vessel value is unknown | 0 h, reported only |
| CEMT | `RoutePreferences.cemt_h` | the vessel CEMT class is above the edge class | 1000 h |
| Sea | `RoutePreferences.sea_h` | the water name is in `sea_water_names` | 100000 h |
| Weir canal | `RoutePreferences.weir_h` | the edge passes a weir (a `Stuwkanaal`): vessels use the lock beside it | 1000 h |

Rules:

- One penalty per limit type per arc, set by the tightest limit.
- A penalty of 0 stops a check from steering the route. The unmet limit is still listed in the outputs.
- Draught and air draught are reported only by default. The check uses the full loaded draught for any loaded trip and fixed bridge clearances without water levels, so it overstates both.
- A penalty steers the search. It does not forbid an arc. If every route meets a limit, the cheapest one is still chosen and the penalty is visible.

[Back to contents](#contents)

## Settings

| Setting | Values | What it changes |
| --- | --- | --- |
| `metric` | `travel_cost_eur`, `travel_time` | What the search minimises |
| `routing_ratio_step` | `None` or a value in (0, 1] | Rounding of the search load |
| `points_crs` | a CRS code | CRS of the trip points, for example `EPSG:28992` |
| `origin_column`, `destination_column` | column names | Which points to route between, for example the first and last counting point or the ports |
| `max_snap_distance_m` | `None` or metres | Points further than this from the network give `snap_fail` |
| `on_missing_cost` | `reject`, `fail` | Missing cost rates give `cost_fail`, or stop the run |
| `n_workers` | 1 or more | Worker processes. Results do not depend on it |
| `origins_per_search` | 1 or more | Origins per Dijkstra call. Limits memory |

`EurisLimitRules` sets the lock passage time and whether the fairway length limit is used. See [EuRIS inputs](euris-inputs.md).

[Back to contents](#contents)

## Outputs

`assign_traffic` returns an `AssignmentResult`. `io.write_assignment_outputs` writes it to a folder.

Output names keep the older word voyage: `voyages.parquet` has one row per trip, `voyage_edges.parquet` one row per sailed edge of a trip, and `voyage_index` numbers the trips. In Python they are `result.trips` and `result.trip_edges`.

| File | One row per | Main columns |
| --- | --- | --- |
| `voyages.parquet` | trip | `trip_id`, `departure_time`, `status`, `detail`, `vessel_rws_class`, `appearance`, `loading_ratio`, `routing_loading_ratio`, `n_edges`, `distance_km`, `lock_passages`, `reported_time_h`, `choice_time_h`, `fuel_l`, `distance_cost_eur`, `time_cost_eur`, `fuel_cost_eur`, `fixed_cost_eur`, `reported_total_cost_eur`, `choice_total_cost_eur`, `total_cost_eur`, `penalty_total_h`, `penalised_section_count`, `fuel_lowest_confidence` |
| `trip_rejections.csv` | source row that is not a valid trip | `source_row_id`, `reason`, `detail` |
| `voyage_edges.parquet` | sailed edge | `trip_id`, `seq`, `arc_id`, `from_node`, `to_node`, `distance_km`, `speed_km_per_h`, `lock_count`, `lock_time_h`, `penalty_<type>_h`, `reported_time_h`, `distance_cost_eur`, `time_cost_eur`, `fuel_cost_eur`, `reported_cost_eur`, `choice_cost_eur`, `fuel_l`, `fuel_rate_l_per_km`, `fuel_method`, `fuel_confidence`, the fuel source columns |
| `intensity.geoparquet` | used edge | trips, empty trips, cargo, time, the three cost parts, cost, fuel and penalty sums |
| `voyage_penalties.parquet` | trip, sailed section and unmet limit or preference | the structure, its limit, the vessel value, the penalty hours. Also limits that cost 0 h |
| `penalised_voyages.csv` | trip with penalty hours | hours per penalty type, cost without and with penalties, the limits that added hours. For a spreadsheet |
| `assignment.gpkg` | layers `intensity` and `penalised_edges` | penalised edges list the structure, limit, penalty, trips and vessel classes |
| `summary.json` | run | status counts, missing classes and rates, network size and parts, settings |
| `run_metadata.json` | run | configuration, input file names with checksums, source commit, fuel stand-in weights, network report. Written by `run_assignment` |
| `assignment_map.html` | run | the interactive map. Written by `run_assignment` unless `write_map=False` |

`total_cost_eur` equals `choice_total_cost_eur` and includes penalties. Use `reported_total_cost_eur` for the cost a vessel actually incurs.

Per trip, `distance_cost_eur`, `time_cost_eur`, `fuel_cost_eur` and `fixed_cost_eur` add up to `reported_total_cost_eur`. `lock_passages` counts the locks on the route. An edge row repeats the section's distance, speed, lock count and lock time, so one trip can be checked without a join. `trace_trip(result, trip_id)` returns that table for one trip. `io.audit_assignment_outputs` recomputes every column of a written run from its input files, see [Checking a run](workflow.md#checking-a-run).

With a `simulator` the routes are replayed in time and the result gains lock tables and columns. See [Lock queue simulation](lock-simulation.md#outputs).

**Time period.** The free-flow assignment does not use time. Every trip in the input file is routed once, whatever its date, and the outputs add up all of them. A run therefore covers exactly the period of its input file. To assign one period, set `period_start` and `period_end` in `AssignmentConfig`, or call `io.filter_trips_by_period`. Both use `Eerste_Tijdstip`, the time at the first counting point. The start is included and the end is not. That time is kept per trip as `departure_time`. `Begintijd_evenement` is not a start time: in the 2026 register it equals the last counting-point time in 98.1 % of rows. The optional [lock queue simulation](lock-simulation.md) does use time: it starts each trip at its departure time (`Eerste_Tijdstip` for the extended IVS, the event time at the origin for the weekmonitor).

### Every column

The tables below list every column in file order. A test holds the same lists, so a renamed or added column fails until both are updated.

`voyages.parquet`. The first 24 columns are filled for every trip. The rest are filled for a routed trip and empty otherwise.

| Column | Unit | Meaning |
| --- | --- | --- |
| `voyage_index` | number | position of the trip in the run, the key to `voyage_edges.parquet` |
| `trip_id` | text | dataset label, year and source trip id |
| `departure_time` | text | time at the first counting point, as given. Not used for routing |
| `source_vessel_class` | text | vessel class from the source, in canonical letter case |
| `vessel_rws_class` | text | the reference class after `class_aliases`. Empty for `vessel_fail` |
| `appearance` | text | cost-rate group: `container`, `droge_bulk`, `natte_bulk` or `overig` |
| `appearance_source` | text | the rule that gave the appearance |
| `is_loaded` | true or false | cargo above zero |
| `cargo_t` | t | cargo on board |
| `capacity_t` | t | capacity from the trip record |
| `loading_ratio` | 0 to 1 | cargo divided by capacity, at most 1. 0 for an empty trip |
| `loading_ratio_source` | text | how the ratio was found |
| `status` | text | see [Enumerations](enumerations.md) |
| `detail` | text | the reason for a failure. Empty for a routed trip |
| `origin_node`, `destination_node` | number | position of the network node, -1 without a point |
| `origin_node_id`, `destination_node_id` | text | network node id |
| `origin_snap_m`, `destination_snap_m` | m | distance from the point to the nearest section |
| `origin_node_distance_m`, `destination_node_distance_m` | m | distance from the point to the chosen node, the nearer end of that section |
| `routing_loading_ratio` | 0 to 1 | the loading ratio the route search used, rounded to `routing_ratio_step` |
| `route_metric` | text | what the search minimised |
| `n_edges` | count | sailed sections |
| `distance_km` | km | route length |
| `route_weight` | EUR or h | the minimised total. EUR for `travel_cost_eur`, hours for `travel_time`. Found at the rounded loading ratio, with penalties and without the fixed trip cost |
| `reported_time_h` | h | sailing time plus lock time |
| `choice_time_h` | h | `reported_time_h` plus `penalty_total_h` |
| `fuel_l` | l | fuel while sailing and while waiting at locks |
| `lock_passages` | count | locks on the route |
| `distance_cost_eur`, `time_cost_eur`, `fuel_cost_eur` | EUR | the three cost parts, summed over the sections |
| `fixed_cost_eur` | EUR | loading, unloading and waiting, once per trip. 0 for an empty trip |
| `reported_total_cost_eur` | EUR | the three parts plus the fixed cost. The cost a vessel incurs |
| `choice_total_cost_eur` | EUR | reported total plus penalty hours times the hourly rate |
| `total_cost_eur` | EUR | equal to `choice_total_cost_eur` |
| `penalty_total_h` | h | penalty hours on the route |
| `penalised_section_count` | count | sections with at least one unmet limit or preference, also one of 0 h |
| `fuel_lowest_confidence` | text | the weakest `fuel_confidence` on the route. Empty for a trip that sails no section |
| `cost_rate_source` | text | source label of the cost-rate row |

`voyage_edges.parquet`. Every column is filled, except `fuel_proxy_capacity_scale`.

| Column | Unit | Meaning |
| --- | --- | --- |
| `voyage_index`, `trip_id` | number, text | the trip |
| `seq` | number | order of the section on the route, from 0 |
| `edge_index`, `arc_id` | number, text | the section |
| `from_node`, `to_node` | text | node ids in sailing direction |
| `distance_km`, `speed_km_per_h`, `lock_count`, `lock_time_h` | km, km/h, count, h | section attributes |
| `penalty_beam_h`, `penalty_length_h`, `penalty_draught_h`, `penalty_air_draught_h`, `penalty_undetermined_h`, `penalty_cemt_h`, `penalty_sea_h`, `penalty_weir_h` | h | penalty per type |
| `penalty_total_h` | h | their sum |
| `reported_time_h` | h | `distance_km / speed_km_per_h + lock_time_h` |
| `distance_cost_eur` | EUR | distance rate times `distance_km` |
| `time_cost_eur` | EUR | hourly rate times `reported_time_h` |
| `fuel_cost_eur` | EUR | `fuel_l` times the fuel price |
| `reported_cost_eur` | EUR | the three parts together |
| `choice_cost_eur` | EUR | `reported_cost_eur` plus hourly rate times `penalty_total_h` |
| `fuel_l` | l | `fuel_rate_l_per_km` times (`distance_km` + `speed_km_per_h` x idle fuel factor x `lock_time_h`) |
| `fuel_rate_l_per_km` | l/km | fuel rate at the exact loading ratio |
| `fuel_method`, `fuel_confidence` | text | see [Enumerations](enumerations.md#fuel-resolution-method) |
| `fuel_requested_waterway_cemt_class` | text | waterway class asked for: that of the section, or the vessel's own class where the section has none |
| `fuel_selected_vessel_rws_class` | text | the class whose fuel rows were read. Differs from `vessel_rws_class` for a borrowed rate |
| `fuel_selected_waterway_cemt_class` | text | the waterway class read. Differs from the requested one for `waterway_proxy` |
| `fuel_source_row_ids` | JSON list | `source_row_id` of the fuel rows read. Two rows for `waterway_interpolated` |
| `fuel_proxy_capacity_scale` | factor | capacity of the vessel class divided by that of the stand-in, to the scaling exponent. Empty unless the rate is borrowed |
| `vessel_rws_class`, `cargo_t`, `is_loaded` | text, t, true or false | repeated from the trip |

With these columns one fuel rate can be recomputed from `fuel_observations.csv`: read the named rows at the trip's loading ratio, interpolate between two waterway classes where two rows are named, and multiply by the capacity scale.

`intensity.geoparquet` and the layer `intensity`. Sums over the routed trips that use the section.

| Column | Unit | Meaning |
| --- | --- | --- |
| `edge_index`, `arc_id`, `section_code`, `name`, `cemt_class`, `length_km`, `lock_count`, `geometry` | | the section |
| `trip_count`, `trip_count_empty` | count | trips, and the empty ones among them |
| `cargo_t` | t | cargo carried over the section |
| `penalty_<type>_h`, `penalty_total_h` | h | penalty hours of all trips |
| `reported_time_h` | h | time of all trips |
| `distance_cost_eur`, `time_cost_eur`, `fuel_cost_eur`, `reported_cost_eur`, `choice_cost_eur` | EUR | cost of all trips |
| `fuel_l` | l | fuel of all trips |

Layer `penalised_edges`. One row per section, penalty type, structure and penalty.

| Column | Unit | Meaning |
| --- | --- | --- |
| `edge_index`, `arc_id`, `section_code`, `name`, `geometry` | | the section |
| `penalty_type` | text | `beam`, `length`, `draught`, `air_draught`, `undetermined`, `cemt` or `sea` |
| `structure_id`, `structure_type` | text | the structure with the tightest limit. For `cemt` and `sea` the section code and `waterway` |
| `limit_m` | m | that limit. Empty for `cemt` and `sea` |
| `penalty_h` | h | penalty per trip |
| `source` | text | where the limit comes from |
| `trips`, `cargo_t`, `vessel_classes` | count, t, text | the trips that met it |

`voyage_penalties.parquet`. One row per routed trip, sailed section and unmet limit or preference, in sailing order. A limit with a penalty of 0 hours is listed too, such as a draught limit while `draught_h` is 0.

| Column | Unit | Meaning |
| --- | --- | --- |
| `voyage_index`, `trip_id` | number, text | the trip |
| `seq` | number | position of the section on the route, as in `voyage_edges.parquet` |
| `edge_index`, `arc_id`, `section_code`, `name` | | the section |
| `penalty_type` | text | `beam`, `length`, `draught`, `air_draught`, `undetermined`, `cemt` or `sea` |
| `structure_id`, `structure_type` | text | the structure with the tightest limit. For `cemt` and `sea` the section code and `waterway` |
| `required_m` | m | the vessel value plus its margin. Empty for an unknown vessel value and for `cemt` and `sea` |
| `limit_m` | m | the tightest limit. Empty for `cemt` and `sea` |
| `penalty_h` | h | the penalty hours of this limit for this trip |
| `source` | text | where the limit comes from |
| `vessel_rws_class`, `is_loaded` | text, true or false | repeated from the trip |

`penalised_voyages.csv`. One row per routed trip with penalty hours, in trip order. `penalised_trip_table(result)` returns the same table.

| Column | Unit | Meaning |
| --- | --- | --- |
| `voyage_index`, `trip_id`, `departure_time`, `vessel_rws_class`, `appearance`, `is_loaded`, `cargo_t` | | repeated from `voyages.parquet` |
| `n_edges`, `distance_km`, `reported_time_h`, `choice_time_h` | count, km, h | repeated from `voyages.parquet` |
| `penalty_beam_h` to `penalty_weir_h` | h | hours per penalty type, summed over the trip's sections |
| `penalty_total_h` | h | their sum |
| `sections_with_penalty_hours` | count | sections with at least one penalty hour |
| `reported_total_cost_eur` | EUR | cost without penalties |
| `penalty_cost_eur` | EUR | the penalty hours priced at the vessel's hourly rate |
| `choice_total_cost_eur` | EUR | cost with penalties: the two above together |
| `limits_with_penalty` | text | each limit or preference that added hours, in sailing order, such as `beam NL0013200000 13.5 m; cemt NL0013200000` |

Trips with `vessel_fail`, `cost_fail`, `snap_fail` or `no_path` have no route. They are in `voyages.parquet` with a reason but absent from `voyage_edges.parquet` and the intensity tables, so intensity counts routed trips only.

[Back to contents](#contents)

## Running it

From the IDE, with no data needed:

```powershell
poetry run python examples/assign_synthetic_trips.py
```

In one call, from files:

```python
from iww_route_assignment import AssignmentConfig, AssignmentPaths, run_assignment

paths = AssignmentPaths(
    trips=trips_path, graph=graph_path, structures=structures_dir, reference=reference_dir
)
config = AssignmentConfig(scenario=scenario, cargo_weight_unit="t")
run = run_assignment(paths, config, output_dir)
```

`reference_dir` holds `cost_rates.csv`, `fuel_observations.csv`, `vessel_references.csv` and `navigability_vessels.csv`. See [Workflow](workflow.md).

Step by step, with full control:

```python
from iww_route_assignment import AssignmentSettings, CostInputs, VesselCatalogue, assign_traffic
from iww_route_assignment.io import (
    load_cost_rates_csv,
    load_euris_inputs,
    load_fuel_provider,
    load_vessel_references_csv,
    read_assignment_trips,
    write_assignment_outputs,
)

settings = AssignmentSettings(metric="travel_cost_eur", routing_ratio_step=0.05)
trips = read_assignment_trips(
    frame,
    source_dataset="ivs_2026",
    format="extended_2026",
    cargo_weight_unit="t",
    drop_export_index=True,
    duplicate_trip_ids="exclude",
    settings=settings,
)
euris = load_euris_inputs(graph_path, structures_dir)
catalogue = VesselCatalogue(load_vessel_references_csv(vessel_path))
costs = CostInputs(
    load_cost_rates_csv(rates_path), load_fuel_provider(fuel_path, vessel_path), scenario
)
result = assign_traffic(
    trips, euris.network, costs, catalogue, euris.restrictions, settings=settings
)
write_assignment_outputs(result, output_dir)
```

The real-data run script lives in the external IWW scripts folder. Guard it with `if __name__ == "__main__":` when `n_workers > 1` on Windows.

[Back to contents](#contents)

## What not to conclude

- A penalised route is not proof that a vessel sailed through a too-small structure. Penalties steer route choice only.
- Routes are between counting points by default, not between ports. Distances are then shorter than full trips.
- Reported time has no waiting, congestion or calibration. It is not an observed travel time.
- Intensity is not a yearly or daily figure. It counts every trip in the input file, so divide by the number of days the file covers.
- A rounded search load can choose a slightly different route than the exact load would. Reported cost is exact for the chosen route.

[Back to contents](#contents)

## Assumptions and open points

1. Speed per edge is the first positive EuRIS speed attribute, at least 1 km/h, else 10 km/h. It does not depend on the vessel.
2. Lock passage time is 0.5 h per lock on a section. No lock waiting is modelled, unless the optional [lock queue simulation](lock-simulation.md) is used.
3. The network is undirected. Direction-dependent speeds and one-way rules are not modelled.
4. The beam rule distinguishes Dutch structures (flat penalty) from others (per metre), using the first two letters of the structure id.
5. Draught uses the full loaded draught for any loaded trip.
6. Penalty sizes come from the previous assignment and are not calibrated.

[Back to contents](#contents)
