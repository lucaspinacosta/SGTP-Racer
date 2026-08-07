"""Thread-safe controls for a simulation driven by an external dashboard."""

from __future__ import annotations

from enum import Enum
from threading import Condition
from typing import Any, Dict, Optional


class SimulationState(str, Enum):
    PLAYING = "playing"
    PAUSED = "paused"
    STOPPED = "stopped"


class SimulationController:
    """Coordinates dashboard commands with the simulation thread.

    The dashboard may call these methods from its own event-loop thread. The
    simulator consumes commands only at its control boundaries, never from the
    dashboard thread itself.
    """

    def __init__(self, start_paused: bool = False) -> None:
        self._condition = Condition()
        self._state = SimulationState.PAUSED if start_paused else SimulationState.PLAYING
        self._pending_updates: Dict[str, Any] = {}
        self._latest_state: Dict[str, Any] = {}

    @property
    def state(self) -> SimulationState:
        with self._condition:
            return self._state

    @property
    def stop_requested(self) -> bool:
        return self.state is SimulationState.STOPPED

    def play(self) -> None:
        with self._condition:
            if self._state is not SimulationState.STOPPED:
                self._state = SimulationState.PLAYING
                self._condition.notify_all()

    def pause(self) -> None:
        with self._condition:
            if self._state is SimulationState.PLAYING:
                self._state = SimulationState.PAUSED

    def stop(self) -> None:
        with self._condition:
            self._state = SimulationState.STOPPED
            self._condition.notify_all()

    def wait_for_play_or_stop(self, timeout: Optional[float] = None) -> SimulationState:
        """Wait while paused, returning the state after a command or timeout."""
        with self._condition:
            if self._state is SimulationState.PAUSED:
                self._condition.wait_for(
                    lambda: self._state is not SimulationState.PAUSED,
                    timeout=timeout,
                )
            return self._state

    def queue_updates(self, **updates: Any) -> None:
        """Queue settings for the simulation thread to apply at its next boundary."""
        with self._condition:
            self._pending_updates.update(updates)
            self._condition.notify_all()

    def consume_updates(self) -> Dict[str, Any]:
        with self._condition:
            updates = self._pending_updates
            self._pending_updates = {}
            return updates

    def publish(self, **state: Any) -> None:
        """Publish a snapshot that dashboard code can read without touching Gym."""
        with self._condition:
            self._latest_state = dict(state)

    def snapshot(self) -> Dict[str, Any]:
        with self._condition:
            return dict(self._latest_state)
