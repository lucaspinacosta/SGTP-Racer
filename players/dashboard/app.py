"""Native GTK4/libadwaita racing operations dashboard."""

from __future__ import annotations

import os
import sys
from pathlib import Path

# GTK's Vulkan renderer has been crashing on this Radeon/Wayland session while
# composing the frequently redrawn map canvases. Cairo is slower but stable.
os.environ.setdefault("GSK_RENDERER", "cairo")
# GTK's Wayland teardown is still crashing in the installed GTK build. This
# desktop has XWayland on DISPLAY=:1, which keeps the native dashboard stable.
if os.environ.get("DISPLAY"):
    os.environ.setdefault("GDK_BACKEND", "x11")
# ROCm 6.0 wheels target gfx1030; this RDNA2 gfx1031 card executes those
# kernels correctly when presented through the supported compatibility target.
os.environ.setdefault("HSA_OVERRIDE_GFX_VERSION", "10.3.0")

import gi
import yaml

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Adw, Gdk, GdkPixbuf, GLib, Gtk

from players.dashboard.runtime import DashboardRuntime


ROOT = Path(__file__).resolve().parents[2]


class RacingDashboard(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id="io.sgtp.racer.dashboard")
        self.runtime = DashboardRuntime(ROOT)
        self.catalog = self.runtime.catalog()
        self.map_pixbuf = None
        self.map_origin = (0.0, 0.0)
        self.map_resolution = 1.0
        self.map_size = (1, 1)
        self.map_zoom = 1.0
        self.map_pan = [0.0, 0.0]
        self.map_pan_start = [0.0, 0.0]
        self.vehicle_trails = {}
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)

    def do_activate(self) -> None:
        self._install_css()
        window = Adw.ApplicationWindow(application=self, title="SGTP Race Control")
        window.set_default_size(1680, 1000)
        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.status_label = Gtk.Label(label="STANDBY")
        self.status_label.add_css_class("pill")
        header.pack_end(self.status_label)
        toolbar.add_top_bar(header)

        self.stack = Adw.ViewStack()
        self.stack.add_titled(self._race_page(), "race", "Race Control")
        self.stack.add_titled(self._training_page(), "training", "Training Lab")
        self.stack.add_titled(self._models_page(), "models", "Models & Setup")
        switcher = Adw.ViewSwitcher(stack=self.stack)
        switcher.set_policy(Adw.ViewSwitcherPolicy.WIDE)
        header.set_title_widget(switcher)
        toolbar.set_content(self.stack)
        window.set_content(toolbar)
        window.present()
        GLib.timeout_add(150, self._refresh)

    def do_shutdown(self) -> None:
        # Stop native simulation work before GTK destroys its X11 window.
        self.runtime.stop()
        self.runtime.stop_training()
        Adw.Application.do_shutdown(self)

    def _race_page(self) -> Gtk.Widget:
        layout = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        layout.set_homogeneous(False)
        layout.add_css_class("race-layout")
        layout.append(self._telemetry_rail())
        self.canvas = Gtk.DrawingArea()
        self.canvas.set_draw_func(self._draw_track)
        self.canvas.set_hexpand(True)
        self.canvas.set_vexpand(True)
        self._attach_map_navigation()
        layout.append(self.canvas)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        panel.add_css_class("control-rail")
        panel.set_margin_top(18); panel.set_margin_bottom(18); panel.set_margin_start(18); panel.set_margin_end(18)
        panel.set_size_request(340, -1)
        panel.set_hexpand(False)
        panel.append(self._section("SESSION"))
        self.planner = Gtk.DropDown.new_from_strings(self.catalog["planners"])
        self.map = Gtk.DropDown.new_from_strings(self.catalog["maps"])
        self.model = Gtk.DropDown.new_from_strings(["No checkpoint selected", *self.catalog["models"]])
        self.agents = Gtk.SpinButton.new_with_range(1, 12, 1); self.agents.set_value(3)
        self.speed_limit = Gtk.SpinButton.new_with_range(.1, 1.0, .05); self.speed_limit.set_digits(2); self.speed_limit.set_value(.7)
        self.infinite = Gtk.Switch.new(); self.infinite.set_active(True)
        self.record = Gtk.Switch.new(); self.record.set_active(True)
        self.collect_training_data = Gtk.Switch.new()
        self.map.connect("notify::selected", lambda *_: self._load_selected_map())
        self.planner.connect("notify::selected", lambda *_: self._refresh_parameter_picker())
        for text, widget, tooltip in (
            ("Planner", self.planner, "Planning algorithm used for the ego vehicle in the next session."),
            ("Track", self.map, "MapZoo circuit loaded by the simulator and shown on the race canvas."),
            ("Agents", self.agents, "Total vehicles, including the ego vehicle. More agents increase planning cost."),
            ("Speed limit scale", self.speed_limit, "Global target-speed multiplier. Start at 0.35 for a conservative first lap."),
            ("Checkpoint", self.model, "Optional learned-model checkpoint. It is used by compatible Flow and End2Race planners."),
        ):
            panel.append(self._field(text, widget, tooltip))
        panel.append(self._switch_field("Infinite laps", self.infinite, "Keep the simulation running until Stop & record is pressed."))
        panel.append(self._switch_field("Record MP4 + trace", self.record, "Capture an MP4 and JSON rollout trace. Recording lowers simulation throughput."))
        panel.append(self._switch_field("Collect training data", self.collect_training_data, "Save 360-beam LiDAR/action CSV samples for a future End2Race generation."))
        safe_collection = Gtk.Button(label="Apply safe collection preset")
        safe_collection.set_tooltip_text("Sets MPPI, one agent, and End2Race data collection for a conservative first dataset.")
        safe_collection.connect("clicked", self._apply_safe_collection_preset)
        panel.append(safe_collection)
        start = Gtk.Button(label="Start session"); start.add_css_class("suggested-action"); start.set_tooltip_text("Create the selected simulation session in a paused state."); start.connect("clicked", self._start)
        buttons = Gtk.Grid(column_spacing=8, row_spacing=8)
        play = Gtk.Button(label="Play"); play.set_tooltip_text("Continue physics and planning from the current state."); play.connect("clicked", lambda *_: self.runtime.play())
        pause = Gtk.Button(label="Pause"); pause.set_tooltip_text("Freeze at the next control boundary without losing the session."); pause.connect("clicked", lambda *_: self.runtime.pause())
        stop = Gtk.Button(label="Stop & record"); stop.add_css_class("destructive-action"); stop.set_tooltip_text("End the session cleanly and write enabled recordings."); stop.connect("clicked", lambda *_: self.runtime.stop())
        buttons.attach(play, 0, 0, 1, 1); buttons.attach(pause, 1, 0, 1, 1); buttons.attach(stop, 0, 1, 2, 1)
        panel.append(start); panel.append(buttons)
        tuning = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        tuning.set_margin_top(8)
        self.tracker = self._slider(tuning, "Tracker steps", 1, 10, 1, "tracker_steps", "Physics steps executed for each fresh plan. Higher values reduce planning load but react more slowly.")
        self.render_every = self._slider(tuning, "Render cadence", 1, 8, 2, "render_every", "Draw one frame every N physics steps. Increase it when rendering limits throughput.")
        self.video_every = self._slider(tuning, "Video capture", 1, 30, 10, "video_capture_every", "Save one offline-video frame every N physics steps. Lower values make smoother video but use more CPU and memory.")
        self.parameter_specs = []
        self.parameter_picker = Gtk.DropDown.new_from_strings(["Choose a planner parameter"])
        self.parameter_picker.connect("notify::selected", self._select_parameter)
        self.parameter_info = Gtk.Label(xalign=0, wrap=True)
        self.parameter_info.add_css_class("dim-label")
        self.parameter = Gtk.Entry(placeholder_text="planner.conf.parameter")
        self.parameter_value = Gtk.Entry(placeholder_text="value")
        apply_button = Gtk.Button(label="Apply advanced parameter")
        self.parameter.set_tooltip_text("Existing mutable planner attribute, for example planner.v_max or planner.conf.tracker_steps.")
        self.parameter_value.set_tooltip_text("Numeric or boolean value to apply at the next simulation control boundary.")
        apply_button.set_tooltip_text("Validate and queue the advanced parameter update without restarting the session.")
        apply_button.connect("clicked", self._apply_parameter)
        tuning.append(self._field("Planner parameter", self.parameter_picker, "Pick a shipped configuration parameter and its default value."))
        tuning.append(self.parameter_info); tuning.append(self.parameter); tuning.append(self.parameter_value); tuning.append(apply_button)
        note = Gtk.Label(label="The picker sets the shipped default. Apply queues the change between physics steps when the active planner exposes that field.", wrap=True, xalign=0)
        note.add_css_class("dim-label"); tuning.append(note)
        tuning_expander = Gtk.Expander(label="Live tuning", child=tuning, expanded=False)
        tuning_expander.set_tooltip_text("Open live controls only when you need to adjust simulation parameters.")
        panel.append(tuning_expander)
        reset_map = Gtk.Button(label="Reset map view")
        reset_map.set_tooltip_text("Fit the complete circuit and clear zoom and pan offsets.")
        reset_map.connect("clicked", self._reset_map_view)
        panel.append(reset_map)
        scroll = Gtk.ScrolledWindow(); scroll.set_size_request(375, -1); scroll.set_hexpand(False); scroll.set_child(panel); layout.append(scroll)
        self._refresh_parameter_picker()
        self._load_selected_map()
        return layout

    def _refresh_parameter_picker(self) -> None:
        if not hasattr(self, "parameter_picker"):
            return
        planner_name = self.catalog["planners"][self.planner.get_selected()]
        self.parameter_specs = self.catalog["parameters"].get(planner_name, [])
        labels = ["Choose a planner parameter"] + [
            f"{spec['source']} · {spec['key']} = {spec['default']}"
            for spec in self.parameter_specs
        ]
        self.parameter_picker.set_model(Gtk.StringList.new(labels))
        self.parameter_picker.set_selected(0)
        self.parameter_info.set_label("Choose a parameter to load its default value and configuration source.")

    def _select_parameter(self, _picker, _property) -> None:
        selected = self.parameter_picker.get_selected()
        if selected == 0 or selected > len(self.parameter_specs):
            return
        spec = self.parameter_specs[selected - 1]
        default = spec["default"]
        value = str(default).lower() if isinstance(default, bool) else str(default)
        self.parameter.set_text(spec["key"])
        self.parameter_value.set_text(value)
        mode = "live control" if spec["live"] else "session-only"
        self.parameter_info.set_label(f"Source: {spec['source']} · {mode}")

    def _attach_map_navigation(self) -> None:
        scroll = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
        scroll.connect("scroll", self._on_map_scroll)
        self.canvas.add_controller(scroll)
        drag = Gtk.GestureDrag.new()
        drag.connect("drag-begin", self._on_map_drag_begin)
        drag.connect("drag-update", self._on_map_drag_update)
        self.canvas.add_controller(drag)
        self.canvas.set_tooltip_text("Scroll to zoom, drag to pan, or use Reset map view to fit the circuit.")

    def _on_map_scroll(self, _controller, _dx: float, dy: float) -> bool:
        factor = 1.15 if dy < 0 else 1 / 1.15
        self.map_zoom = min(12.0, max(1.0, self.map_zoom * factor))
        self.canvas.queue_draw()
        return True

    def _on_map_drag_begin(self, _gesture, _start_x: float, _start_y: float) -> None:
        self.map_pan_start = list(self.map_pan)

    def _on_map_drag_update(self, _gesture, offset_x: float, offset_y: float) -> None:
        self.map_pan = [self.map_pan_start[0] + offset_x, self.map_pan_start[1] + offset_y]
        self.canvas.queue_draw()

    def _reset_map_view(self, *_args) -> None:
        self.map_zoom = 1.0
        self.map_pan = [0.0, 0.0]
        self.canvas.queue_draw()

    def _telemetry_rail(self) -> Gtk.Widget:
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        rail.add_css_class("telemetry-rail")
        rail.set_size_request(220, -1)
        rail.set_margin_top(18); rail.set_margin_bottom(18); rail.set_margin_start(18); rail.set_margin_end(18)
        eyebrow = Gtk.Label(label="RACE TELEMETRY", xalign=0); eyebrow.add_css_class("eyebrow"); rail.append(eyebrow)
        self.metric_track = self._metric(rail, "TRACK", "-")
        self.metric_lap = self._metric(rail, "LAP", "0")
        self.metric_time = self._metric(rail, "SIM TIME", "0.00 s")
        rail.append(self._section("CONTROL INPUTS"))
        self.metric_steer = self._metric(rail, "STEERING", "0.000 rad")
        self.metric_speed = self._metric(rail, "VELOCITY", "0.0 m/s")
        self.metric_training_samples = self._metric(rail, "TRAINING SAMPLES", "0")
        rail.append(self._section("VEHICLE LEGEND"))
        for color, label in (("ego-swatch", "Ego vehicle"), ("opp-swatch", "Opponent vehicles"), ("path-swatch", "Planned trajectory")):
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            swatch = Gtk.Label(label=""); swatch.add_css_class(color); swatch.set_size_request(14, 14)
            row.append(swatch); row.append(Gtk.Label(label=label, xalign=0)); rail.append(row)
        rail.append(self._section("TOP-DOWN TRACK"))
        self.minimap = Gtk.DrawingArea()
        self.minimap.set_draw_func(self._draw_track)
        self.minimap.set_content_width(220); self.minimap.set_content_height(220)
        self.minimap.set_vexpand(True)
        rail.append(self.minimap)
        return rail

    @staticmethod
    def _metric(rail: Gtk.Box, title: str, initial: str) -> Gtk.Label:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("metric-card")
        title_label = Gtk.Label(label=title, xalign=0); title_label.add_css_class("metric-label")
        value = Gtk.Label(label=initial, xalign=0); value.add_css_class("metric-value")
        box.append(title_label); box.append(value); rail.append(box)
        return value

    def _training_page(self) -> Gtk.Widget:
        box = Gtk.Paned.new(Gtk.Orientation.HORIZONTAL)
        box.set_position(500)
        form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        form.set_margin_top(24); form.set_margin_bottom(24); form.set_margin_start(24); form.set_margin_end(24)
        form.set_size_request(460, -1); form.set_hexpand(False)
        title = Gtk.Label(label="Training Lab", xalign=0); title.add_css_class("title-1"); form.append(title)
        form.append(Gtk.Label(label="Collect a successful run, train a new generation, then load its checkpoint into Race Control.", wrap=True, xalign=0))
        form.append(self._section("1 · COLLECT EXECUTIONS"))
        collect_button = Gtk.Button(label="Open Race Control and collect data")
        collect_button.set_tooltip_text("Enable Collect training data, run a successful session, then return here.")
        collect_button.connect("clicked", lambda *_: self.stack.set_visible_child_name("race"))
        form.append(collect_button)
        form.append(self._section("2 · SELECT TRAINING DATA"))
        self.train_planner = Gtk.DropDown.new_from_strings(["end2race"])
        self.dataset = Gtk.Entry(text="Dataset_Austin_0324/success")
        self.train_from_executions = Gtk.Switch.new()
        self.execution_dataset = Gtk.DropDown.new_from_strings(["No recorded datasets", *self.catalog["execution_datasets"]])
        self.end2race_models = self._end2race_models()
        self.base_model = Gtk.DropDown.new_from_strings(["Train from scratch", *self.end2race_models])
        self.output_model = Gtk.Entry(text="results/models/end2race_next.pth")
        self.epochs = Gtk.SpinButton.new_with_range(1, 10000, 1); self.epochs.set_value(100)
        self.batch = Gtk.SpinButton.new_with_range(1, 4096, 1); self.batch.set_value(1)
        self.learning_rate = Gtk.SpinButton.new_with_range(0.00001, 1, 0.0001); self.learning_rate.set_digits(5); self.learning_rate.set_value(.001)
        form.append(self._switch_field("Use recorded executions", self.train_from_executions, "Use a successful dashboard collection instead of manually entering a dataset path."))
        refresh = Gtk.Button(label="Refresh recorded data and checkpoints")
        refresh.connect("clicked", self._refresh_training_catalog)
        form.append(refresh)
        for text, widget in (("Planner", self.train_planner), ("Recorded execution dataset", self.execution_dataset), ("Dataset path (manual)", self.dataset), ("Prior checkpoint (optional)", self.base_model)):
            form.append(self._field(text, widget))
        form.append(self._section("3 · TRAIN A NEW GENERATION"))
        for text, widget in (("Output checkpoint", self.output_model), ("Epochs", self.epochs), ("Batch size", self.batch), ("Learning rate", self.learning_rate)):
            form.append(self._field(text, widget))
        launch = Gtk.Button(label="Train next generation"); launch.add_css_class("suggested-action"); launch.connect("clicked", self._train)
        stop = Gtk.Button(label="Stop training"); stop.add_css_class("destructive-action"); stop.connect("clicked", lambda *_: self.runtime.stop_training())
        form.append(launch); form.append(stop)
        form.append(self._section("4 · TEST THE CHECKPOINT"))
        test = Gtk.Button(label="Load output checkpoint in Race Control")
        test.set_tooltip_text("Refreshes checkpoint choices, selects the output checkpoint, and opens Race Control.")
        test.connect("clicked", self._load_output_checkpoint)
        form.append(test)
        self.training_status = Gtk.Label(label="Ready: collect data or select a valid End2Race dataset.", wrap=True, xalign=0)
        self.training_status.add_css_class("metric-card")
        form.append(self.training_status)
        self.training_log = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.training_log.get_buffer().set_text("Training output will appear here.\n")
        log_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True); log_scroll.set_child(self.training_log)
        box.set_start_child(form); box.set_end_child(log_scroll)
        return box

    def _models_page(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(24); box.set_margin_bottom(24); box.set_margin_start(24); box.set_margin_end(24)
        title = Gtk.Label(label="Models & Setup", xalign=0); title.add_css_class("title-1"); box.append(title)
        box.append(Gtk.Label(label="All planner families are available for simulation. End2Race training is enabled because this repository provides its local training entry point.", wrap=True, xalign=0))
        models = Gtk.ListBox(); models.add_css_class("boxed-list")
        for model in self.catalog["models"] or ["No checkpoints found"]:
            models.append(Gtk.Label(label=model, xalign=0, margin_top=8, margin_bottom=8, margin_start=12))
        scroll = Gtk.ScrolledWindow(vexpand=True); scroll.set_child(models); box.append(scroll)
        return box

    @staticmethod
    def _section(text: str) -> Gtk.Widget:
        label = Gtk.Label(label=text, xalign=0); label.add_css_class("heading"); return label

    @staticmethod
    def _field(text: str, widget: Gtk.Widget, tooltip: str = "") -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        row.set_tooltip_text(tooltip)
        row.append(Gtk.Label(label=text, xalign=0)); row.append(widget); return row

    @staticmethod
    def _switch_field(text: str, switch: Gtk.Switch, tooltip: str) -> Gtk.Widget:
        """Keep boolean controls compact instead of stretching across the panel."""
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.set_margin_top(5)
        row.set_margin_bottom(5)
        row.set_tooltip_text(tooltip)
        label = Gtk.Label(label=text, xalign=0, hexpand=True)
        switch.set_hexpand(False)
        switch.set_halign(Gtk.Align.END)
        row.append(label)
        row.append(switch)
        return row

    def _slider(self, panel: Gtk.Box, label: str, minimum: int, maximum: int, value: int, key: str, tooltip: str) -> Gtk.Scale:
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, minimum, maximum, 1)
        scale.set_value(value); scale.set_draw_value(True)
        scale.connect("value-changed", lambda control: self.runtime.update_setting(key, int(control.get_value())))
        panel.append(self._field(label, scale, tooltip)); return scale

    def _start(self, *_args) -> None:
        model_index = self.model.get_selected()
        model = "" if model_index == 0 else self.catalog["models"][model_index - 1]
        self.runtime.start_simulation({
            "planner_family": self.catalog["planners"][self.planner.get_selected()],
            "map_name": self.catalog["maps"][self.map.get_selected()],
            "model_path": model,
            "num_agents": int(self.agents.get_value()),
            "v_global_limit": self.speed_limit.get_value(),
            "infinite_laps": self.infinite.get_active(),
            "save_video": self.record.get_active(),
            "collect_end2race_data": self.collect_training_data.get_active(),
            "render_every": int(self.render_every.get_value()),
        })
        self._load_selected_map()

    def _apply_safe_collection_preset(self, *_args) -> None:
        """Configure a collision-resistant baseline for collecting supervision data."""
        self.planner.set_selected(self.catalog["planners"].index("mppi"))
        self.agents.set_value(1)
        self.speed_limit.set_value(.35)
        self.collect_training_data.set_active(True)
        self.infinite.set_active(False)
        self.record.set_active(False)
        self.tracker.set_value(1)
        self.render_every.set_value(3)
        self.runtime.last_error = "Safe collection preset applied: MPPI, one agent, and 0.35 speed scale."

    def _load_selected_map(self) -> None:
        if not self.catalog["maps"]:
            return
        map_name = self.catalog["maps"][self.map.get_selected()]
        map_dir = ROOT / "MapZoo" / map_name
        image_path = map_dir / f"{map_name}.png"
        metadata_path = map_dir / f"{map_name}.yaml"
        try:
            metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8"))
            self.map_pixbuf = GdkPixbuf.Pixbuf.new_from_file(str(image_path))
            self.map_origin = tuple(metadata["origin"][:2])
            self.map_resolution = float(metadata["resolution"])
            self.map_size = (self.map_pixbuf.get_width(), self.map_pixbuf.get_height())
            self.vehicle_trails = {}
            self.map_zoom = 1.0
            self.map_pan = [0.0, 0.0]
        except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            self.map_pixbuf = None
            self.runtime.last_error = f"Could not load {map_name} map: {exc}"
        if hasattr(self, "canvas"):
            self.canvas.queue_draw()

    def _apply_parameter(self, *_args) -> None:
        key = self.parameter.get_text().strip()
        raw = self.parameter_value.get_text().strip()
        try:
            value = float(raw) if "." in raw else int(raw)
        except ValueError:
            value = raw.lower() == "true" if raw.lower() in {"true", "false"} else raw
        try:
            self.runtime.update_setting(key, value)
        except ValueError as exc:
            self.runtime.last_error = str(exc)

    def _train(self, *_args) -> None:
        try:
            from_executions = self.train_from_executions.get_active()
            dataset_path = self.dataset.get_text()
            if from_executions:
                dataset_index = self.execution_dataset.get_selected()
                if dataset_index == 0:
                    raise ValueError("Select a recorded End2Race execution dataset first")
                dataset_path = self.catalog["execution_datasets"][dataset_index - 1]
            base_index = self.base_model.get_selected()
            init_model_path = "" if base_index == 0 else self.end2race_models[base_index - 1]
            self.runtime.start_training({
                "planner": "end2race",
                "data_path": dataset_path, "model_path": self.output_model.get_text(),
                "init_model_path": init_model_path, "from_executions": from_executions,
                "epochs": int(self.epochs.get_value()), "batch_size": int(self.batch.get_value()),
                "learning_rate": self.learning_rate.get_value(),
            })
            self.training_status.set_label("Starting End2Race training. Live subprocess output is shown on the right.")
        except ValueError as exc:
            self.runtime.last_error = str(exc)
            self.training_status.set_label(f"Cannot start training: {exc}")

    def _refresh_training_catalog(self, *_args) -> None:
        """Discover datasets/checkpoints created since the dashboard opened."""
        self.catalog = self.runtime.catalog()
        self.execution_dataset.set_model(
            Gtk.StringList.new(["No recorded datasets", *self.catalog["execution_datasets"]])
        )
        self.execution_dataset.set_selected(0)
        self.end2race_models = self._end2race_models()
        self.base_model.set_model(Gtk.StringList.new(["Train from scratch", *self.end2race_models]))
        self.base_model.set_selected(0)
        self.model.set_model(Gtk.StringList.new(["No checkpoint selected", *self.catalog["models"]]))
        self.model.set_selected(0)
        if not self.catalog["execution_datasets"]:
            self.training_status.set_label(
                "No usable recorded datasets. Run Collect training data for at least 0.2 simulated seconds."
            )
        else:
            self.training_status.set_label(
                f"Found {len(self.catalog['execution_datasets'])} usable recorded dataset(s)."
            )

    def _end2race_models(self) -> list[str]:
        return [model for model in self.catalog["models"] if "end2race" in model.lower()]

    def _load_output_checkpoint(self, *_args) -> None:
        self._refresh_training_catalog()
        output = self.output_model.get_text()
        if output not in self.catalog["models"]:
            self.runtime.last_error = "Train the output checkpoint successfully before loading it."
            return
        self.model.set_selected(self.catalog["models"].index(output) + 1)
        self.planner.set_selected(self.catalog["planners"].index("end2race"))
        self.stack.set_visible_child_name("race")

    def _refresh(self) -> bool:
        status = self.runtime.status(); snapshot = status["snapshot"]
        self.status_label.set_label(status["simulation_state"].upper())
        self.canvas.queue_draw()
        self.minimap.queue_draw()
        self._append_vehicle_trails(snapshot)
        lap = (snapshot.get("lap_counts") or [0])[0]
        self.metric_track.set_label(self.catalog["maps"][self.map.get_selected()])
        self.metric_lap.set_label(str(lap))
        self.metric_time.set_label(f"{snapshot.get('sim_time', 0):.2f} s")
        self.metric_steer.set_label(f"{snapshot.get('steer', 0):+.3f} rad")
        self.metric_speed.set_label(f"{snapshot.get('speed', 0):.1f} m/s")
        self.metric_training_samples.set_label(str(snapshot.get("training_samples", 0)))
        log_text = "\n".join(status["training_log"]) or "No training process has been launched."
        buffer = self.training_log.get_buffer(); buffer.set_text(log_text)
        if status["training_running"]:
            self.training_status.set_label("Training is running. Follow live output in the right panel.")
        elif status["training_exit_code"] is not None:
            result = "completed" if status["training_exit_code"] == 0 else f"failed (exit code {status['training_exit_code']})"
            self.training_status.set_label(f"Training {result}. Review the output panel for details.")
        if status["last_error"]:
            self.status_label.set_tooltip_text(status["last_error"])
            self.training_status.set_label(f"Error: {status['last_error']}")
        return True

    def _append_vehicle_trails(self, snapshot) -> None:
        y_values = snapshot.get("poses_y", [])
        for index, x in enumerate(snapshot.get("poses_x", [])):
            if index >= len(y_values):
                continue
            trail = self.vehicle_trails.setdefault(index, [])
            point = (float(x), float(y_values[index]))
            if not trail or trail[-1] != point:
                trail.append(point)
                del trail[:-500]

    @staticmethod
    def _install_css() -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(b"""
            window, .race-layout { background: #0a1019; color: #e8eef7; }
            .telemetry-rail, .control-rail { background: #101925; border-color: #253449; }
            .telemetry-rail { border-right: 1px solid #253449; }
            .control-rail { border-left: 1px solid #253449; }
            .eyebrow, .heading { color: #55d9d3; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
            .metric-card { background: #151f2d; border: 1px solid #26384e; border-radius: 8px; padding: 10px; }
            .metric-label { color: #93a4bb; font-size: 10px; font-weight: 700; }
            .metric-value { color: #f5f8fc; font-size: 20px; font-weight: 700; }
            .ego-swatch { background: #ff5d72; border-radius: 3px; }
            .opp-swatch { background: #c8f25b; border-radius: 3px; }
            .path-swatch { background: #43d7d2; border-radius: 3px; }
            .pill { background: #172738; border-radius: 999px; padding: 6px 10px; color: #c8f25b; }
        """)
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _draw_track(self, _area, cr, width: int, height: int) -> None:
        snapshot = self.runtime.status()["snapshot"]
        cr.set_source_rgb(.04, .07, .11); cr.paint()
        if self.map_pixbuf is None:
            return
        map_width, map_height = self.map_size
        is_main_view = _area is self.canvas
        padding = 48 if is_main_view else 12
        scale = min((width - padding) / map_width, (height - padding) / map_height)
        if is_main_view:
            scale *= self.map_zoom
        offset_x = (width - map_width * scale) / 2
        offset_y = (height - map_height * scale) / 2
        if is_main_view:
            offset_x += self.map_pan[0]
            offset_y += self.map_pan[1]
        cr.save(); cr.translate(offset_x, offset_y); cr.scale(scale, scale)
        # paint_with_alpha creates a Cairo mask surface that crashes the GTK
        # Vulkan renderer on this driver during repeated canvas redraws.
        Gdk.cairo_set_source_pixbuf(cr, self.map_pixbuf, 0, 0); cr.paint(); cr.restore()

        def world_to_canvas(point_x: float, point_y: float):
            pixel_x = (point_x - self.map_origin[0]) / self.map_resolution
            pixel_y = map_height - (point_y - self.map_origin[1]) / self.map_resolution
            return offset_x + pixel_x * scale, offset_y + pixel_y * scale

        for index, trail in self.vehicle_trails.items():
            if len(trail) < 2:
                continue
            cr.set_source_rgb(.98, .37, .45) if index == 0 else cr.set_source_rgb(.78, .95, .36)
            cr.set_line_width(1.5 if is_main_view else 1)
            for point_index, point in enumerate(trail):
                x, y = world_to_canvas(*point)
                cr.move_to(x, y) if point_index == 0 else cr.line_to(x, y)
            cr.stroke()

        path = snapshot.get("planned_path", [])
        if path:
            cr.set_source_rgb(.26, .84, .82); cr.set_line_width(2); cr.set_dash([5, 6]);
            for index, point in enumerate(path):
                x, y = world_to_canvas(point[0], point[1])
                cr.move_to(x, y) if index == 0 else cr.line_to(x, y)
            cr.stroke(); cr.set_dash([])
        headings = snapshot.get("poses_theta", [])
        vehicle_length = .58 / self.map_resolution * scale
        vehicle_width = .31 / self.map_resolution * scale
        for index, x in enumerate(snapshot.get("poses_x", [])):
            y = snapshot.get("poses_y", [0])[index]
            heading = headings[index] if index < len(headings) else 0.0
            cr.set_source_rgb(.98, .37, .45) if index == 0 else cr.set_source_rgb(.78, .95, .36)
            canvas_x, canvas_y = world_to_canvas(x, y)
            # Map coordinates use +Y up; Cairo's canvas uses +Y down.
            cr.save()
            cr.translate(canvas_x, canvas_y)
            cr.rotate(-heading)
            cr.rectangle(-vehicle_length / 2, -vehicle_width / 2, vehicle_length, vehicle_width)
            cr.fill()
            # A short nose mark makes the vehicle's heading obvious at a glance.
            cr.set_source_rgb(.04, .07, .11)
            cr.set_line_width(max(1, vehicle_width * .15))
            cr.move_to(vehicle_length * .12, 0)
            cr.line_to(vehicle_length * .44, 0)
            cr.stroke()
            cr.restore()
        if is_main_view:
            cr.set_source_rgb(.72, .8, .9); cr.select_font_face("Sans", 0, 1); cr.set_font_size(14)
            cr.move_to(22, 30); cr.show_text(f"LIVE  |  {snapshot.get('sim_time', 0):.2f} s  |  LAP {(snapshot.get('lap_counts') or [0])[0]}")


def main() -> int:
    return RacingDashboard().run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
