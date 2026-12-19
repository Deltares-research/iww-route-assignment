# Validation against observations

## Contents

1. [In short](#in-short)
2. [What is compared](#what-is-compared)
3. [Scores and metrics](#scores-and-metrics)
4. [Comparing two runs](#comparing-two-runs)
5. [The comparison map](#the-comparison-map)
6. [Running it](#running-it)
7. [What not to conclude](#what-not-to-conclude)
8. [Where it lives](#where-it-lives)

## In short

- Validation compares assigned routes with where vessels were seen. It is separate from [verification](verification.md), which checks the arithmetic.
- The observations are IVS waypoints: the counting points a trip passed, in order.
- A run is compared with them per trip and per network section, for the trips in both.
- Two runs, such as with and without the lock simulation, are compared the same way.
- The module is `iww_route_assignment.validation`. The notebooks in `notebooks/` use it.

[Back to contents](#contents)

## What is compared

| Source | File | Used as |
| --- | --- | --- |
| Observed waypoints | `ivs_route_with_edge_geometry.parquet`: one row per trip and counting point, with the two nodes of the EuRIS section | where a trip was seen |
| Assigned routes | `voyage_edges.parquet` of a run | where the model sends the trip |
| Network | the EuRIS graph the run read | every section, used or not |
| Trips with penalties | `voyage_penalties.parquet` of a run | why a route may differ |
| Lock tables | `planned_edges.parquet`, `reroutes.parquet`, `lock_passages.parquet` of a run with locks | the route before rerouting |

Rules:

- A waypoint is tied to a section by its two nodes, without direction.
- A trip is known only at counting points. So the comparison covers the counted sections: those with at least one waypoint in the network.
- Trips are matched on the source trip id, the last part of `trip_id`. The dataset label of a run does not matter.
- The network is read in full. A waypoint on a section no trip was assigned to counts as missed.
- A trip belongs to a period by the time of its first waypoint. The end of a period is not included.

[Back to contents](#contents)

## Scores and metrics

Each pair of trip and counted section is one of three:

| Status | Observed | On the assigned route |
| --- | --- | --- |
| hit | yes | yes |
| missed | yes | no |
| extra | no | yes |

Per trip (`trip_scores`):

- recall = hit / (hit + missed). A low recall means the route avoids a place where the vessel was seen.
- precision = hit / (hit + extra). A low precision is weaker evidence, because a vessel is not seen at every counting point it passes.
- F1 = 2 x hit / (2 x hit + missed + extra).

Per section (`edge_metrics`), with observed trips `o` and assigned trips `m`:

| Metric | Formula | Reads as |
| --- | --- | --- |
| MAE | mean of abs(m - o) | trips off per section |
| WMAE | sum of o x abs(m - o) / sum of o | the same, busy sections count more |
| WAPE | sum of abs(m - o) / sum of o | share of the observed passages that is off |
| Pearson r | correlation of o and m | 1 when the pattern over sections is the same |
| R2 | r squared | share of the variation explained |
| within 10 %, within 25 % | share of sections with at least 20 observed trips | how many sections are close |

`summarise` puts the counts, the section metrics and the mean trip scores of one period in one column. `bootstrap_difference` gives the difference between two periods with a 95 % interval.

`reroute_effect` is for a run with locks. For every rerouted trip it scores the planned route and the sailed route against the observations. The effect is better, worse or no change. No change means the two routes differ outside the counted sections only.

[Back to contents](#contents)

## Comparing two runs

`compare_edge_flows(a, b, edges, label_a, label_b)` compares two trip counts per section. `a` is the reference.

- Sections are matched without direction.
- The difference in percent is `(b - a)` divided by the mean of `a` and `b`. It lies between -200 % and +200 %, also when one count is 0.
- Each section gets a category: `both_zero`, `only_a`, `only_b`, `equal`, `b_higher` or `b_lower`.
- The result carries the same section metrics as above.

Against observations, pass `sections=` the counted sections. Between two runs, leave it out to compare every sailed section.

[Back to contents](#contents)

## The comparison map

`write_comparison_map(comparison, network, path, title=...)` writes one HTML file, in the style of the assignment map.

- Colour shows the difference: blue where `b` is lower, red where it is higher, grey within 10 %.
- Line width follows the larger of the two counts.
- The list offers the difference in percent, the difference in trips, and each count on its own.
- A table gives the sections compared, both totals, MAE, WMAE, Pearson r and R2.
- Counting points are small dots. A click shows the name, the type and the observed trips.
- A click on a section shows both counts and the difference. A table lists the trips with penalty hours there: trip, vessel class, loaded or empty, cargo, origin and destination, limit and hours. The table can be hidden. It holds at most 25 trips and states the total.
- A few example trips can be followed: the assigned route with the waypoints on it in green and those off it in red. `example_trips` draws them per group: perfect match, partial match, poor match, and poor match with penalties. With `selected`, a mapping of a label to trips, it takes those trips instead.

Inputs for the extras: `counting_points(waypoints)`, `penalty_rows(run, origin_destination)` and `example_trips(comparison, run, waypoints)`.

[Back to contents](#contents)

## Running it

```python
from iww_route_assignment.validation import (
    compare_edge_flows,
    compare_period,
    counting_points,
    load_network_edges,
    load_run,
    load_waypoints,
    summarise,
    write_comparison_map,
)

network = load_network_edges(graph_path, structures_dir)
waypoints = load_waypoints(waypoint_file, network)
run = load_run(output_dir, "without locks")

comparison = compare_period(waypoints, run.assigned)
print(summarise(comparison))

flows = compare_edge_flows(
    comparison.edges["observed"],
    comparison.edges["assigned"],
    network,
    "observed",
    run.label,
    sections=comparison.edges.index,
)
write_comparison_map(
    flows,
    network,
    "observed_vs_run.html",
    title="Observed against assigned",
    points=counting_points(waypoints),
)
```

The figures in `validation.plots` need matplotlib, and contextily for a background map. Both come with the `validation` extra: `pip install "iww-route-assignment[validation]"`. The scores, the comparison and the map need neither.

Notebooks:

| Notebook | Compares |
| --- | --- |
| `validate-assignment.ipynb` | a run with locks against the observations, with the effect of rerouting |
| `validate-assignment-free-flow.ipynb` | a run without locks against the observations |
| `compare-assignment-runs.ipynb` | observations, with locks and without locks side by side |

[Back to contents](#contents)

## What not to conclude

- A vessel not seen at a counting point did not necessarily sail elsewhere. An extra is weaker evidence than a miss.
- The comparison says nothing about sections without a counting point.
- Trips without an assigned route are left out. They are counted in the summary of each run.
- A good match of trips per section does not validate costs or times.
- The observed data set ends in the middle of August 2026.

Further functions for a closer look:

- `period_change(first, second, minimum)` gives, per counted section with enough observed trips in both periods, the relative difference of each period and the change between them. `plot_period_change` draws it.
- `trip_summary(trip, route, waypoints, voyage)` gives one trip in figures: class, cargo, distance, waypoints, hours between the first and last waypoint, and observed sections hit and missed.
- `plot_trip` draws one trip against its waypoints. With `planned` it adds the parts of the planned route that were not sailed, and with `locks` (columns `edge_index` and `wait_min`) the locks passed with their waiting time.
- `plot_reroute_effect(effects)` shows the share of rerouted trips that got better, stayed or got worse, and the change in F1.
- `plot_grouped_f1(trips, column, title, minimum)` shows the mean trip F1 per value of a column, one bar per period.

[Back to contents](#contents)

## Where it lives

| Need | Name | Module |
| --- | --- | --- |
| Network, run outputs, waypoints | `load_network_edges`, `load_run`, `load_waypoints`, `counting_points` | `validation.data` |
| Trip scores and section metrics | `compare_period`, `trip_scores`, `edge_metrics`, `summarise`, `bootstrap_difference`, `reroute_effect`, `period_change`, `trip_summary` | `validation.scores` |
| Two counts per section | `compare_edge_flows`, `symmetric_difference_percent` | `validation.compare` |
| Map | `write_comparison_map`, `comparison_map_data`, `penalty_rows`, `example_trips` | `validation.maps` |
| Figures | `plot_scatter_and_histogram`, `plot_largest_differences`, `plot_intensity_maps`, `plot_score_distributions`, `plot_grouped_f1`, `plot_period_change`, `plot_reroute_effect`, `plot_trip` | `validation.plots` |

[Back to contents](#contents)
