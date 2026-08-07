import unittest

from players.utils.simulation_control import SimulationController, SimulationState


class SimulationControllerTests(unittest.TestCase):
    def test_play_pause_stop_and_queued_updates(self):
        controller = SimulationController(start_paused=True)

        self.assertEqual(controller.wait_for_play_or_stop(timeout=0), SimulationState.PAUSED)
        controller.queue_updates(tracker_steps=3)
        self.assertEqual(controller.consume_updates(), {"tracker_steps": 3})

        controller.play()
        self.assertEqual(controller.wait_for_play_or_stop(), SimulationState.PLAYING)

        controller.stop()
        self.assertTrue(controller.stop_requested)
        controller.play()
        self.assertEqual(controller.state, SimulationState.STOPPED)

    def test_dashboard_snapshot_is_copied(self):
        controller = SimulationController()
        controller.publish(sim_time=1.5, lap=2)

        snapshot = controller.snapshot()
        snapshot["lap"] = 99

        self.assertEqual(controller.snapshot(), {"sim_time": 1.5, "lap": 2})
