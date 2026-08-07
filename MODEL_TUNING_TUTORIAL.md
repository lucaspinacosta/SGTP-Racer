# Model Setup And Lap-Completion Tutorial

Use this workflow before training a model. A training dataset is useful only if
the controller completes safe, representative runs; collision-only data teaches
the model poor recovery behavior.

## 1. First Successful Run

Start with a single vehicle. This removes vehicle-to-vehicle collision risk and
tests the map, raceline, tracker, and planner independently.

| Dashboard setting | First-run value | Why |
| --- | --- | --- |
| Planner | `mppi` | A deterministic planning baseline is safer than an unvalidated learned Flow checkpoint. |
| Track | `Austin` | Any supported track is valid; keep the same map while tuning. |
| Agents | `1` | Removes opponent overlap and interaction costs. |
| Collect training data | On | Writes End2Race LiDAR/action supervision data. |
| Infinite laps | Off initially | Lets the 60-second limit produce a bounded first experiment. |
| Tracker steps | `1` | Replans every physics step for maximum responsiveness. |
| Render cadence | `2` or `3` | Limits UI cost without changing driving behavior. |

Set `v_global_limit: 0.35` in `players/config/run_config.yaml` for the first
run. If the car still hits a wall, retry at `0.25`. Do not start at the default
`0.7` until the car completes a lap consistently.

## 2. Tune One Variable At A Time

Watch the left dashboard rail:

- **Steering** repeatedly at `+/- delta_max` means the controller is
  saturating. Lower speed first; then increase lookahead smoothly.
- **Velocity** rising before a corner followed by a wall collision means the
  speed target is too high for the tracker/map combination.
- **Training Samples** must increase when data collection is enabled. A run
  shorter than `0.2 s` has too little data to train.

Recommended adjustment order:

1. Lower `v_global_limit`.
2. Keep `tracker_steps=1`.
3. Increase Pure Pursuit `minL`/`maxL` slightly for smoother steering at speed.
4. Increase OCP `running.u_steer` and `running.du_steer` if steering is noisy.
5. Only then increase `v_global_limit` in increments of `0.05`.

See `PLANNER_CONFIGURATION.md` for every parameter and its behavior impact.

## 3. Add Opponents Safely

Only add opponents after a single-agent lap works.

| Stage | Agents | `interval_idx` | Notes |
| --- | ---: | ---: | --- |
| Baseline | 1 | N/A | Validate track following. |
| Follow test | 2 | 80-120 | Austin waypoint spacing makes this roughly 4-7 m separation. |
| Race test | 3 | 100-160 | Give the planner space before testing blocking/overtaking. |

The failed run used `num_agents=3` and `interval_idx=20`, approximately 1.1 m
of initial raceline separation. That is too close for a first Flow Planner run.

## 4. Train A New End2Race Model

1. Complete several successful collection runs. Aim for at least 50 samples per
   run and preferably multiple tracks/start locations.
2. Open **Training Lab** and click **Refresh recorded data and checkpoints**.
3. Enable **Use recorded executions** and select a non-empty dataset.
4. For a first model, choose **Train from scratch**. For improvement, select a
   prior End2Race checkpoint.
5. Set a new output path, for example
   `results/models/end2race_austin_gen1.pth`.
6. Start with `100` epochs, batch size `1`, and learning rate `0.001`.
7. Read the log pane. It must show a positive sequence length and a decreasing
   loss. If it reports zero samples, collect longer successful runs first.

## 5. Test The Checkpoint

1. Click **Load output checkpoint in Race Control** after training succeeds.
2. The dashboard selects End2Race and the new checkpoint.
3. Return to the single-agent, conservative-speed baseline.
4. Test one lap before enabling opponents.
5. Keep the prior checkpoint; each generation is a new file, never an overwrite.

## Flow Planner Note

`flow_planner` inference requires a compatible `flow_config_path`, conditioning
schema, and checkpoint. This repository does not provide a Flow training entry
point in the dashboard. Do not use an unvalidated Flow checkpoint as the first
data-collection controller; collect stable expert data with MPPI first, then
evaluate Flow inference separately.
