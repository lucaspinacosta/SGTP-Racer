"""Simulation and training orchestration kept independent from the GTK shell."""

from __future__ import annotations

import json
import csv
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, Iterable

import yaml

from players.utils.simulation_control import SimulationController


PLANNER_FAMILIES = ("mppi", "flow_planner", "lattice_planner", "spliner", "mpc", "end2race")
MUTABLE_SETTINGS = {
    "tracker_steps", "video_capture_every", "render_every", "render_mode", "infinite_laps",
}
PARAMETER_FILES = {
    "mppi": (("Pure Pursuit", "players/config/pp_config.yaml"), ("MPPI/OCP", "players/config/ocp_config.yaml"), ("Game Cost", "players/config/game_cost_config.yaml")),
    "mpc": (("Pure Pursuit", "players/config/pp_config.yaml"), ("MPPI/OCP", "players/config/ocp_config.yaml")),
    "lattice_planner": (("Pure Pursuit", "players/config/pp_config.yaml"), ("Lattice", "players/config/lattice_config.yaml")),
    "spliner": (("Pure Pursuit", "players/config/pp_config.yaml"),),
    "flow_planner": (("Pure Pursuit", "players/config/pp_config.yaml"), ("Flow Runtime", "players/config/flow_config.yaml")),
    "end2race": (("Pure Pursuit", "players/config/pp_config.yaml"),),
}


class DashboardRuntime:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.controller = SimulationController(start_paused=True)
        self._simulation: threading.Thread | None = None
        self._training: subprocess.Popen | None = None
        self._training_log: list[str] = []
        self._lock = threading.Lock()
        self.last_error = ""
        self.last_result: Dict[str, Any] | None = None

    def catalog(self) -> Dict[str, Any]:
        maps = sorted({
            path.parent.name
            for path in (self.root / "MapZoo").glob("*/*.yaml")
            if not path.name.endswith("-cent.yaml")
        })
        models = []
        for pattern in ("**/*.pth", "**/*.pt", "**/*.ckpt"):
            for path in self.root.glob(pattern):
                if any(part in {".git", "graphify-out"} for part in path.parts):
                    continue
                models.append(str(path.relative_to(self.root)))
        execution_datasets = sorted(
            str(path.relative_to(self.root))
            for path in (self.root / "results/end2race").glob("dataset_*/success")
            if self.end2race_dataset_samples(path) >= 2
        ) if (self.root / "results/end2race").exists() else []
        return {
            "planners": PLANNER_FAMILIES,
            "maps": maps,
            "models": sorted(set(models)),
            "execution_datasets": execution_datasets,
            "parameters": {planner: self.parameters_for(planner) for planner in PLANNER_FAMILIES},
        }

    def parameters_for(self, planner: str) -> list[Dict[str, Any]]:
        """Return scalar config leaves suitable for a guided dashboard picker."""
        parameters = [
            {"key": "tracker_steps", "default": 1, "source": "Live control", "live": True},
            {"key": "render_every", "default": 2, "source": "Live control", "live": True},
            {"key": "video_capture_every", "default": 10, "source": "Live control", "live": True},
        ]
        for source, relative_path in PARAMETER_FILES.get(planner, ()):
            path = self.root / relative_path
            if not path.exists():
                continue
            data = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.FullLoader) or {}
            parameters.extend(self._flatten_parameters(data, source))
        if planner == "end2race":
            parameters.extend([
                {"key": "planner.mask_prob", "default": 0.1, "source": "End2Race model", "live": True},
                {"key": "planner.noise", "default": 0.0, "source": "End2Race policy", "live": True},
            ])
        return parameters

    @staticmethod
    def end2race_dataset_samples(path: Path) -> int:
        """Count CSV data rows without importing the training stack."""
        total = 0
        for csv_path in path.glob("*.csv"):
            with csv_path.open(newline="", encoding="utf-8") as stream:
                total += max(0, sum(1 for _ in csv.reader(stream)) - 1)
        return total

    @staticmethod
    def _flatten_parameters(data: Dict[str, Any], source: str, prefix: str = "") -> list[Dict[str, Any]]:
        entries = []
        for name, value in data.items():
            path = f"{prefix}.{name}" if prefix else str(name)
            if isinstance(value, dict):
                entries.extend(DashboardRuntime._flatten_parameters(value, source, path))
            elif isinstance(value, (str, int, float, bool)) or value is None:
                entries.append({
                    "key": f"planner.conf.{path}",
                    "default": value,
                    "source": source,
                    "live": True,
                })
        return entries

    def status(self) -> Dict[str, Any]:
        snapshot = self.controller.snapshot()
        return {
            "simulation_running": bool(self._simulation and self._simulation.is_alive()),
            "simulation_state": self.controller.state.value,
            "snapshot": snapshot,
            "last_error": self.last_error,
            "training_running": bool(self._training and self._training.poll() is None),
            "training_exit_code": None if not self._training or self._training.poll() is None else self._training.returncode,
            "training_log": self._training_log[-80:],
            "result": self.last_result,
        }

    def start_simulation(self, settings: Dict[str, Any]) -> None:
        if self._simulation and self._simulation.is_alive():
            return
        self.last_error = ""
        self.last_result = None
        self.controller = SimulationController(start_paused=True)
        args = self._build_args(settings)
        self._simulation = threading.Thread(
            target=self._run_simulation,
            args=(args,),
            name="racing-simulation",
            daemon=True,
        )
        self._simulation.start()

    def play(self) -> None:
        self.controller.play()

    def pause(self) -> None:
        self.controller.pause()

    def stop(self) -> None:
        self.controller.stop()

    def update_setting(self, key: str, value: Any) -> None:
        if key in MUTABLE_SETTINGS:
            self.controller.queue_updates(**{key: value})
        elif key.startswith("planner.") or key.startswith("planner.conf."):
            self.controller.queue_updates(**{key: value})
        else:
            raise ValueError(f"{key!r} is not safe to change during a run")

    def start_training(self, settings: Dict[str, Any]) -> None:
        if self._training and self._training.poll() is None:
            return
        planner = settings.get("planner", "end2race")
        if planner != "end2race":
            raise ValueError(f"{planner} has no local training entry point in this repository")
        dataset_path = self._absolute_path(settings["data_path"])
        output_path = self._absolute_path(settings["model_path"])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            sys.executable, "-u", "train.py",
            "--data_path", str(dataset_path),
            "--output_model_path", str(output_path),
            "--num_epochs", str(int(settings.get("epochs", 100))),
            "--batch_size", str(int(settings.get("batch_size", 1))),
            "--learning_rate", str(float(settings.get("learning_rate", 0.001))),
        ]
        if settings.get("init_model_path"):
            init_path = self._absolute_path(settings["init_model_path"])
            if not init_path.is_file():
                raise ValueError(f"Prior checkpoint not found: {init_path}")
            command.extend(["--init_model_path", str(init_path)])
        sample_count = self.end2race_dataset_samples(dataset_path)
        if sample_count < 2:
            raise ValueError(
                f"Dataset has {sample_count} samples; record at least 2 samples with Collect training data enabled."
            )
        self._training_log = [
            f"Dataset preflight: {sample_count} End2Race samples",
            "$ " + " ".join(command),
        ]
        self._training = subprocess.Popen(
            command,
            cwd=self.root / "players/planner/End2Race",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        threading.Thread(target=self._collect_training_log, daemon=True).start()

    def stop_training(self) -> None:
        if self._training and self._training.poll() is None:
            self._training.terminate()

    def _build_args(self, settings: Dict[str, Any]) -> SimpleNamespace:
        from players.run_multi_method import load_yaml_config, merge_args_with_config

        cfg = load_yaml_config(str(self.root / "players/config/run_config.yaml"))
        args = SimpleNamespace(
            map_name=settings.get("map_name", "Nuerburgring"),
            mppi_bias_mode_ego=settings.get("mppi_bias_mode_ego", "none"),
            mppi_bias_mode_opp=settings.get("mppi_bias_mode_opp", "none"),
            ego_idx=int(settings.get("ego_idx", 1100)),
            num_agents=int(settings.get("num_agents", 3)),
            sim_duration=float(settings.get("sim_duration", 60.0)),
            save_video=bool(settings.get("save_video", True)),
            interval_idx=int(settings.get("interval_idx", 20)),
            render=False,
            render_mode="human_fast",
            render_every=int(settings.get("render_every", 2)),
            render_samples=False,
            infinite_laps=bool(settings.get("infinite_laps", True)),
            record_data=True,
        )
        args = merge_args_with_config(args, cfg)
        args.planner_family = settings.get("planner_family", args.planner_family)
        args.method = f"{args.planner_family}_{args.interaction_mode}"
        args.end2race = bool(settings.get("collect_end2race_data", False))
        if "v_global_limit" in settings:
            args.v_global_limit = float(settings["v_global_limit"])
        model = settings.get("model_path")
        if model:
            if args.planner_family == "end2race":
                args.end2race_model_path = model
            elif args.planner_family == "flow_planner":
                args.flow_ckpt_path = model
        return args

    def _run_simulation(self, args: SimpleNamespace) -> None:
        try:
            from players.planner.competitive_planner import run_competitive_players

            self.last_result = run_competitive_players(
                args,
                return_metrics=True,
                controller=self.controller,
                runtime_update_handler=self._apply_planner_updates,
            )
        except Exception as exc:  # Surface runtime issues inside the dashboard.
            self.last_error = f"{type(exc).__name__}: {exc}"
            self.controller.stop()

    @staticmethod
    def _apply_planner_updates(updates: Dict[str, Any], args: Any, planners: Iterable[Any]) -> None:
        for key, value in updates.items():
            path = key.split(".")[1:]
            if not path:
                continue
            for planner in planners:
                target = getattr(planner, "planner", planner)
                if key.startswith("planner.conf."):
                    target = getattr(target, "conf", None)
                    path = path[1:]
                for name in path[:-1]:
                    target = target.get(name) if isinstance(target, dict) else getattr(target, name, None)
                    if target is None:
                        break
                exists = path[-1] in target if isinstance(target, dict) else hasattr(target, path[-1])
                if target is not None and exists:
                    previous = target[path[-1]] if isinstance(target, dict) else getattr(target, path[-1])
                    if isinstance(previous, bool):
                        value = bool(value)
                    elif isinstance(previous, int) and not isinstance(previous, bool):
                        value = int(value)
                    elif isinstance(previous, float):
                        value = float(value)
                    if isinstance(target, dict):
                        target[path[-1]] = value
                    else:
                        setattr(target, path[-1], value)

    def _collect_training_log(self) -> None:
        assert self._training and self._training.stdout
        for line in self._training.stdout:
            with self._lock:
                self._training_log.append(line.rstrip())

    def _absolute_path(self, value: str) -> Path:
        path = Path(value).expanduser()
        return path if path.is_absolute() else self.root / path
