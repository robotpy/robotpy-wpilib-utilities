"""Native-loop integration tests (not manual invocations of user hooks)."""

import gc

import pytest
import wpilib
from hal import RobotMode
from wpilib._impl import opmode as registry
from wpilib.opmodes import OpModeRobot
from wpilib.simulation import DriverStationSim


@pytest.fixture(autouse=True)
def isolated_opmodes(hal):
    saved = registry._decorated_opmodes[:]
    registry._decorated_opmodes.clear()
    wpilib.RobotState.clear_opmodes()
    DriverStationSim.reset_data()
    yield
    registry._decorated_opmodes[:] = saved
    wpilib.RobotState.clear_opmodes()
    gc.collect()


def select(robot, name, *, enabled=True, mode=RobotMode.TELEOPERATED):
    options = DriverStationSim.get_opmode_options()
    option = next(o for o in options if o.name == name)
    DriverStationSim.set_ds_attached(True)
    DriverStationSim.set_robot_mode(mode)
    DriverStationSim.set_opmode(option.id)
    DriverStationSim.set_enabled(enabled)
    DriverStationSim.notify_new_data()
    robot._loop_func()


class OwnerStub(OpModeRobot):
    """Minimal owner implementing the framework protocol for binding tests."""

    def __init__(self, events):
        super().__init__(auto_discover=False)
        self.events = events

    def _prepare_mode(self, mode):
        self.events.append("prepare")
        type(mode).setup(mode)

    def _start_mode(self, mode):
        self.events.append("activate")
        type(mode).start(mode)

    def _periodic_mode(self, mode):
        self.events.append("dispatch")
        type(mode).periodic(mode)

    def _end_mode(self, mode):
        type(mode).end(mode)

    def _close_mode(self, mode):
        type(mode).close(mode)

    def _disabled_mode(self, mode):
        type(mode).disabled_periodic(mode)

    def _release_mode(self, mode):
        self.events.append("release")


def test_native_hooks_cannot_bypass_dispatch():
    from magicbot.magicopmode import MagicOpMode

    events = []

    class Mode(MagicOpMode):
        def setup(self):
            events.append("setup")

        def start(self):
            super().start()
            events.append("start")

        def periodic(self):
            super().periodic()
            events.append("periodic")

    robot = OwnerStub(events)
    robot.add_opmode(Mode, RobotMode.TELEOPERATED, "mode")
    robot.publish_opmodes()
    try:
        select(robot, "mode")
        assert events == [
            "prepare",
            "setup",
            "activate",
            "start",
            "dispatch",
            "periodic",
        ]
    finally:
        robot.end_competition()


def test_setup_typeerror_not_retried():
    from magicbot.magicopmode import MagicOpMode

    calls = []

    class Broken(MagicOpMode):
        def setup(self):
            calls.append(self)
            raise TypeError("user initialization failed")

    robot = OwnerStub([])
    robot.add_opmode(Broken, RobotMode.TELEOPERATED, "broken")
    robot.publish_opmodes()
    try:
        with pytest.raises(RuntimeError, match="initializ") as exc:
            select(robot, "broken")
        assert isinstance(exc.value.__cause__, TypeError)
        assert len(calls) == 1
        assert robot.events == ["prepare", "release"]
    finally:
        robot.end_competition()


@pytest.mark.parametrize(
    "hook", ["__init__", "__new__", "get_callbacks", "__getattribute__"]
)
def test_reserved_mode_hooks_rejected(hook):
    from magicbot.magicopmode import MagicOpMode

    with pytest.raises(TypeError, match="reserved"):
        type("Invalid", (MagicOpMode,), {hook: lambda *args: None})
