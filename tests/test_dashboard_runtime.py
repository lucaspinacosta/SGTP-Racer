import unittest
from pathlib import Path

from players.dashboard.runtime import DashboardRuntime


class DashboardRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.runtime = DashboardRuntime(Path(__file__).resolve().parents[1])

    def test_catalog_includes_all_registered_planners(self):
        catalog = self.runtime.catalog()

        self.assertIn("mppi", catalog["planners"])
        self.assertIn("end2race", catalog["planners"])
        self.assertIn("Nuerburgring", catalog["maps"])
        self.assertEqual(len(catalog["maps"]), len(set(catalog["maps"])))

    def test_live_settings_are_queued_and_unknown_settings_are_rejected(self):
        self.runtime.update_setting("render_every", 3)
        self.assertEqual(self.runtime.controller.consume_updates(), {"render_every": 3})

        with self.assertRaises(ValueError):
            self.runtime.update_setting("map_name", "Austin")
