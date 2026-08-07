# SGTP Race Control

Create the GTK4/libadwaita desktop dependencies in the existing project environment:

```bash
conda activate sgtp-racer
conda install -c conda-forge pygobject gtk4 libadwaita
python -m players.dashboard.app
```

The race display is a native GTK4 drawing canvas. Arch Linux currently ships
`webkit2gtk-4.1`, a GTK3 API which cannot coexist with a libadwaita GTK4
process, so the app deliberately has no WebKit dependency.

The desktop shell contains Race Control, Training Lab, and Models & Setup pages. Start a session, then use Play, Pause, and Stop & Record. Live tuning is applied between physics steps. `planner.<attribute>` and `planner.conf.<attribute>` can update existing numeric or boolean planner fields while the session is running.

End2Race training is executable through the Training Lab. The dashboard lists every planner family for inference and model selection; a training action is enabled only where this repository supplies a local training entry point.

## Train And Test A New Generation

1. In **Race Control**, enable **Collect training data**, then run and stop a successful session.
2. Open **Training Lab** and click **Refresh recorded data and checkpoints**.
3. Enable **Use recorded executions**, select the new dataset, optionally choose a prior checkpoint, then set a new output checkpoint path.
4. Click **Train next generation**. The prior checkpoint stays unchanged; the new weights are written to the output path.
5. Click **Load output checkpoint in Race Control**, then start an End2Race session to test it.

Only successful End2Race collection runs are valid training data because they
contain LiDAR observations and control targets. Regular JSON rollout traces are
not sufficient for supervised policy training.

For a staged first-lap setup, multi-agent spacing guidance, parameter tuning,
and checkpoint testing workflow, read `MODEL_TUNING_TUTORIAL.md`.

For AMD GPU/ROCm verification and direct-training setup, read `ROCM_GPU_SETUP.md`.
