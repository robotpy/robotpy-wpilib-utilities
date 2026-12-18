import threading
from pathlib import Path

import pytest
import wpilib.simulation as sim
from wpilib.testing.pytest_plugin import RobotTestingPlugin

from magicbot import MagicRobot, magicrobot_base


class LoopDelayRobot(MagicRobot):
    def create_objects(self):
        pass


# Use WPILib's real simulation setup, controller, and teardown locally rather
# than applying robot fixtures to the other framework tests.
_plugin = RobotTestingPlugin(LoopDelayRobot, Path(__file__), isolated=False)
robot = _plugin.robot
control = _plugin.control


def test_shared_delay_across_enabled_modes(control, robot, monkeypatch):
    entered = {mode: threading.Event() for mode in ("disabled", "autonomous", "teleop")}
    delays = []
    notifier_delay = magicrobot_base.NotifierDelay

    def create_delay(period):
        delay = notifier_delay(period)
        delays.append(delay)
        return delay

    monkeypatch.setattr(
        magicrobot_base,
        "NotifierDelay",
        create_delay,
    )

    def instrument(mode, method):
        original_method = getattr(robot, method)

        def run():
            entered[mode].set()
            original_method()

        monkeypatch.setattr(robot, method, run)

    for mode, method in (
        ("disabled", "_disabled_iteration"),
        ("autonomous", "_autonomous_iteration"),
        ("teleop", "_teleop_iteration"),
    ):
        instrument(mode, method)

    with control.run_robot():
        control.step_timing(seconds=0.1, autonomous=True, enabled=False)
        assert entered["disabled"].wait(2)

        control.step_timing(seconds=0.1, autonomous=True, enabled=True)
        assert entered["autonomous"].wait(2)

        control.step_timing(seconds=0.1, autonomous=False, enabled=True)
        assert entered["teleop"].wait(2)

        assert len(delays) == 1
        assert delays[0]._notifier is not None


@pytest.mark.parametrize("mode", ["disabled", "autonomous", "teleop"])
def test_run_robot_shutdown(control, robot, mode, monkeypatch):
    delays = []
    notifier_delay = magicrobot_base.NotifierDelay

    def create_delay(period):
        delay = notifier_delay(period)
        delays.append(delay)
        return delay

    monkeypatch.setattr(magicrobot_base, "NotifierDelay", create_delay)
    try:
        with control.run_robot():
            control.step_timing(
                seconds=0.1,
                autonomous=mode == "autonomous",
                enabled=mode != "disabled",
            )
            assert len(delays) == 1
            assert delays[0]._notifier is not None
        assert not control.robot_is_alive
        assert delays[0]._notifier is None
    finally:
        # Also unblock the worker if an assertion inside the context fails:
        # the controller's normal async step is skipped on exceptional exit.
        robot.end_competition()
        sim.step_timing_async(1.0)
        thread = control._thread
        if thread is not None:
            thread.join(2)
            assert not thread.is_alive()
