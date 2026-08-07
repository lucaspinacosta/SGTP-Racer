# Planner Configuration Reference

This reference covers the YAML settings shipped in `players/config/`. Values
selected before a session create planners and are therefore session-only unless
the dashboard explicitly supports changing an existing planner attribute.

## Runtime Rules

| Control | How to change it | Impact |
| --- | --- | --- |
| `tracker_steps` | Dashboard Live Tuning | Physics steps per planned trajectory. Higher values reduce planning cost but make control less reactive. |
| `render_every` | Dashboard Live Tuning | Draw one UI frame every N physics steps. Higher values improve simulation throughput and reduce visual smoothness. |
| `video_capture_every` | Dashboard Live Tuning | Capture one offline MP4 frame every N physics steps. Lower values make smoother video and increase CPU/memory use. |
| `planner.<attribute>` | Dashboard advanced parameter | Changes an existing numeric/boolean planner field between physics steps. Use only fields known to the active planner. |
| `planner.conf.<attribute>` | Dashboard advanced parameter | Changes an existing numeric/boolean field on the planner configuration object between physics steps. |

Settings below are normally applied when starting a new session. A dashboard
advanced update is rejected when the attribute does not exist on the active
planner, preventing a typo from silently changing behavior.

## Session and Vehicle Settings

Source: `players/config/run_config.yaml`.

| Parameter | What it controls | Behavior impact |
| --- | --- | --- |
| `planner_family` | Ego planner implementation | Selects MPPI, Flow, Lattice, Spliner, MPC, or End2Race. This is the primary policy/trajectory-generation decision. |
| `interaction_mode` | Multi-agent interaction strategy | Determines how the selected planner treats competitors. Compatibility depends on the planner family. |
| `end2race` | Dataset collection mode | Writes LiDAR/action samples for End2Race training. The dashboard exposes this as **Collect training data**. |
| `dt` | Physics timestep | Smaller values improve integration fidelity and increase total simulation work. |
| `mpc_dt` | Flow/MPC trajectory timestep | Changes the prediction/control spacing used by compatible planners. |
| `v_global_limit` | Global speed multiplier | Reduces or increases target vehicle speed across compatible planners. Larger values increase pace and collision risk. |
| `v_max` | Vehicle speed limit | Upper speed bound used by trackers and learned policy setup. |
| `a_max` | Vehicle acceleration limit | Higher values allow more aggressive speed changes. |
| `delta_max` | Steering limit | Caps steering commands. Larger values permit tighter turns but may destabilize high-speed control. |
| `wheel_base` | Vehicle geometry | Alters steering-to-curvature conversion. Must match the simulated vehicle. |
| `length`, `width` | Vehicle footprint | Used for collision and visual geometry. Incorrect values invalidate clearance behavior. |
| `opp_speed_scale` | Opponent speed multiplier | Makes opponents slower or faster relative to the ego baseline. |
| `render_margin` | Render camera margin | UI-only camera framing; no planning effect. |
| `video_capture_every`, `out_fps` | Offline video cadence/output rate | Affect recording smoothness and cost, not the simulation state. |
| `tracker_steps` | Tracking actions before replanning | See Runtime Rules. |

## Pure Pursuit Tracker

Source: `players/config/pp_config.yaml`.

| Parameter | What it controls | Behavior impact |
| --- | --- | --- |
| `tracker_steps` | Steps to follow a trajectory before replanning | Higher values reduce planner calls and delay reactions. |
| `vel_scale` | Tracker target-speed multiplier | Scales commanded trajectory speed. Values above `1.0` increase pace and risk. |
| `minL`, `maxL` | Minimum/maximum lookahead distance | Small lookahead turns sharply; large lookahead is smoother but can cut corners. |
| `Lscale` | Speed-to-lookahead scaling | Governs how quickly lookahead grows with speed. Higher values produce smoother high-speed tracking. |
| `minP`, `maxP` | Minimum/maximum lookahead proportion | Bounds the normalized lookahead policy used by the tracker. |
| `Pscale` | Speed-to-proportion scaling | Controls how aggressively normalized lookahead changes with speed. |
| `D` | Steering derivative damping | Higher values damp rapid steering changes; too high can make corner entry late. |
| `interpScale` | Waypoint interpolation density | Higher values create smoother target sampling and add modest tracker work. |

## Sampling-Based MPPI/OCP

Source: `players/config/ocp_config.yaml`.

| Parameter | What it controls | Behavior impact |
| --- | --- | --- |
| `num_samples` | Number of sampled control sequences | More samples can improve choices and increases compute/memory approximately linearly. |
| `N` | Prediction discretization steps | More steps increase horizon resolution and optimization cost. |
| `horizon` | Predicted future duration | Longer horizons anticipate farther ahead but depend more on model accuracy. |
| `v_max`, `a_max` | Planner speed/acceleration constraints | Local planning bounds; keep consistent with vehicle-level limits. |
| `lambda_` | MPPI temperature | Lower values concentrate on lower-cost samples; higher values average more exploratory samples. |
| `sigma[0]`, `sigma[1]` | Sampling noise scales | Exploration magnitude for sampled control dimensions. Higher noise explores more and can make actions less stable. |
| `cost_weights.opp_cost_weight` | Competitor interaction penalty | Raises avoidance/game pressure around opponents. |
| `running.track` | Track deviation cost | Higher values keep plans near the track/reference corridor. |
| `running.heading` | Heading alignment cost | Higher values penalize pointing away from the desired path. |
| `running.speed` | Speed-tracking cost | Higher values prioritize requested speed over other objectives. |
| `running.u_accel`, `running.u_steer` | Absolute control effort costs | Higher values reduce aggressive acceleration or steering. |
| `running.du_accel`, `running.du_steer` | Control-rate costs | Higher values smooth command changes and can reduce responsiveness. |

## Game-Block Interaction Cost

Source: `players/config/game_cost_config.yaml`.

| Parameter | What it controls | Behavior impact |
| --- | --- | --- |
| `contest_s_gap` | Longitudinal range considered a contest | Larger values engage game behavior earlier. |
| `longitudinal_weight` | Progress-gap emphasis | Higher values prioritize longitudinal position differences. |
| `contest_weight` | Contesting incentive | Higher values make competitive interaction more prominent. |
| `block_weight` | Defensive blocking incentive | Higher values make the ego protect position more aggressively. |
| `role_s_margin` | Progress threshold for role switching | Larger values reduce rapid attacker/defender role changes. |
| `safety_weight` | Proximity safety penalty | Higher values favor clearance over aggressive positioning. |
| `safe_dist` | Desired inter-vehicle distance | Larger values produce earlier yielding/avoidance. |
| `tail_ratio` | Rearward interaction proportion | Changes how much trailing competitors influence the game cost. |
| `game_cost_weight` | Overall game-cost multiplier | Scales all game behavior relative to normal path/control objectives. |

## Lattice Planner

Source: `players/config/lattice_config.yaml`.

| Parameter | What it controls | Behavior impact |
| --- | --- | --- |
| `lh_grid_lb`, `lh_grid_ub` | Lateral/longitudinal lattice grid bounds | Wider ranges consider more maneuver options and increase candidate count. |
| `traj_points` | Points per lattice trajectory | Higher values smooth trajectory representation and add evaluation cost. |
| `traj_v_scale` | Candidate velocity scale | Raises or lowers candidate speeds. |
| `traj_v_span_min`, `traj_v_span_max`, `traj_v_span_num` | Velocity candidate range/count | More/wider candidates improve coverage and increase planning work. |
| `get_follow_optim_cost` | Enable following objective | Makes the planner score following behavior. |
| `get_map_collision` | Enable map collision checking | Disabling is unsafe; it removes map-obstacle rejection. |
| `get_similarity_cost` | Enable trajectory similarity cost | Reduces repetitive/near-duplicate candidate preference. |
| `weights_num` | Number of lattice cost weights | Must match the configured cost parameterization. |
| `ittc_thres` | Inverse time-to-collision threshold | Larger values trigger collision concern earlier. |
| `scan_num` | LiDAR scan samples used | More rays improve obstacle detail and add compute. |
| `params_num`, `params_name`, `params_dict` | Search/optimization parameter schema | Defines which candidate parameters and cost terms are optimized; keep internally consistent. |

## Flow Planner

Source: `players/config/flow_config.yaml`.

| Parameter | What it controls | Behavior impact |
| --- | --- | --- |
| `flow_cond_config` | Conditioning-data schema | Must match the model’s expected observation encoding. |
| `flow_config_path` | Flow model configuration | Determines the model architecture/runtime setup. |
| `flow_ckpt_path` | Flow checkpoint | Selects learned weights used for inference. |
| `flow_batch` | Flow inference batch size | Higher values can improve accelerator throughput and increase memory use. |
| `flow_max_cond_opps` | Maximum conditioned opponents | More opponents give richer interaction context and increase model input work. |
| `mpc_dt` | Tracking/prediction spacing | See Session and Vehicle Settings. |

## Next-Generation End2Race Training

1. Enable **Collect training data** before starting a dashboard session.
2. Drive/record successful executions. CSV samples are saved under `results/end2race/dataset_YYYYMMDD/success/`.
3. Open **Training Lab** and enable **Train next generation from recorded executions**.
4. Select a recorded execution dataset, optional prior checkpoint, and a new output checkpoint.
5. Launch training. The previous checkpoint is read-only; the next generation is saved to the specified output path.

Only successful End2Race CSV datasets are accepted because they contain the
required `time`, `steer`, `desired_speed`, and 360 LiDAR columns. Generic
rollout traces are visualization artifacts and are not valid supervised
training data.
