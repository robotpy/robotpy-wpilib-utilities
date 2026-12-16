"""Native-loop integration tests (not manual invocations of user hooks)."""

import gc
import threading

import pytest
import wpilib
from magicbot import feedback, will_reset_to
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


class MotorComponent:
    events: list
    request = will_reset_to(0)

    def on_enable(self):
        self.events.append("enable")

    def on_disable(self):
        self.events.append("disable")

    def execute(self):
        self.events.append(("output", self.request))

    @feedback
    def get_request(self) -> int:
        self.events.append("feedback")
        return self.request


def make_robot(*, discover=False, component=MotorComponent):
    from magicbot import MagicOpModeRobot

    class Robot(MagicOpModeRobot):
        motor: component

        def create_objects(self):
            self.events = []
            self.hardware = object()

        def robot_periodic(self):
            super().robot_periodic()
            self.events.append(("robot", self.motor.request))

        def simulation_periodic(self):
            self.events.append("simulation")

    return Robot(auto_discover=discover)


def add_mode(robot, name="drive", robot_mode=RobotMode.TELEOPERATED, **hooks):
    from magicbot import MagicOpMode

    class Mode(MagicOpMode):
        motor: MotorComponent
        events: list

        def setup(self):
            self.events.append("setup")

        def start(self):
            self.events.append("start")

        def periodic(self):
            self.events.append("periodic")
            self.motor.request = 5

        def end(self):
            self.events.append("end")

        def close(self):
            self.events.append("close")

    for hook, fn in hooks.items():
        setattr(Mode, hook, fn)
    robot.add_opmode(Mode, robot_mode, name)
    robot.publish_opmodes()
    return Mode


@pytest.mark.parametrize(
    "mode", [RobotMode.TELEOPERATED, RobotMode.AUTONOMOUS, RobotMode.UTILITY]
)
def test_same_cycle_order_and_utility_components(mode):
    robot = make_robot()
    add_mode(robot, robot_mode=mode)
    try:
        select(robot, "drive", mode=mode)
        assert robot.events == [
            "setup",
            "enable",
            "start",
            "periodic",
            ("output", 5),
            "feedback",
            ("robot", 5),
            "simulation",
        ]
        assert robot.motor.request == 0
    finally:
        robot.end_competition()


def test_disabled_and_no_selection_do_not_execute_components():
    robot = make_robot()
    add_mode(robot)
    try:
        robot._loop_func()
        assert robot.events == ["feedback", ("robot", 0), "simulation"]
        robot.events.clear()
        select(robot, "drive", enabled=False)
        assert robot.events == ["setup", "feedback", ("robot", 0), "simulation"]
        robot.events.clear()
        DriverStationSim.set_opmode(0)
        DriverStationSim.set_enabled(True)
        DriverStationSim.notify_new_data()
        robot._loop_func()
        assert robot.events == ["close", "feedback", ("robot", 0), "simulation"]
    finally:
        robot.end_competition()


def test_reselection_and_restart_keep_components_but_replace_modes():
    robot = make_robot()
    instances = []
    add_mode(robot, setup=lambda self: instances.append(self))
    add_mode(robot, "other", setup=lambda self: instances.append(self))
    hardware, motor = robot.hardware, robot.motor
    try:
        select(robot, "drive")
        robot.events.clear()
        select(robot, "other")
        assert robot.events[:4] == ["end", "disable", "close", "enable"]
        assert len(instances) == 2 and instances[0] is not instances[1]
        robot.events.clear()
        select(robot, "other", enabled=False)
        assert robot.events[:3] == ["end", "disable", "close"]
        select(robot, "other", enabled=False)
        select(robot, "other")
        assert len(instances) == 3
        assert robot.motor is motor and robot.hardware is hardware
    finally:
        robot.end_competition()


@pytest.mark.parametrize("stage", ["enable", "start"])
@pytest.mark.parametrize("field", [False, True])
def test_activation_failure_unwinds_and_stays_inert(stage, field):
    class BrokenMotor(MotorComponent):
        def on_enable(self):
            super().on_enable()
            self.request = 12
            if stage == "enable":
                raise ValueError("enable failed")

    robot = make_robot(component=BrokenMotor)

    def start(self):
        self.events.append("start")
        if stage == "start":
            raise ValueError("start failed")

    add_mode(robot, start=start)
    DriverStationSim.set_fms_attached(field)
    try:
        if field:
            select(robot, "drive")
        else:
            with pytest.raises(ValueError, match="failed"):
                select(robot, "drive")
        assert robot.events.count("disable") == 1
        assert robot.motor.request == 0
        robot.events.clear()
        select(robot, "drive")
        assert "periodic" not in robot.events
        assert not any(isinstance(e, tuple) and e[0] == "output" for e in robot.events)
        select(robot, "drive", enabled=False)
        assert "disable" not in robot.events
    finally:
        robot.end_competition()


def test_discovery_registers_magic_modes_and_rejects_plain_modes():
    from magicbot import MagicOpMode
    from wpilib.opmodes import autonomous, teleop, utility

    for decorator in (autonomous, teleop, utility):
        decorator(
            type(
                f"Behavior{decorator.__name__}",
                (MagicOpMode,),
                {
                    "__module__": __name__,
                    "__qualname__": f"test.<locals>.{decorator.__name__}",
                },
            )
        )
    robot = make_robot(discover=True)
    try:
        assert len(DriverStationSim.get_opmode_options()) == 3
        with pytest.raises(TypeError, match="MagicOpMode"):
            robot.add_opmode(wpilib.OpMode, RobotMode.TELEOPERATED, "plain")
        with pytest.raises(TypeError, match="reserved"):
            robot.add_opmode_factory(RobotMode.TELEOPERATED, "plain", wpilib.OpMode)
    finally:
        robot.end_competition()

    @teleop
    class Plain(wpilib.OpMode):
        pass

    with pytest.raises(TypeError, match="MagicOpMode"):
        make_robot(discover=True)
    assert not DriverStationSim.get_opmode_options()


def test_partial_enable_cleanup_continues_after_disable_failure():
    from magicbot import MagicOpModeRobot

    class First(MotorComponent):
        def on_disable(self):
            self.events.append("first disable")
            raise RuntimeError("cleanup failed")

    class Second(MotorComponent):
        def on_enable(self):
            self.events.append("second enable")
            self.request = 9
            raise ValueError("activation failed")

        def on_disable(self):
            self.events.append("second disable")

    class Robot(MagicOpModeRobot):
        motor: First
        second: Second

        def create_objects(self):
            self.events = []

    robot = Robot(auto_discover=False)
    add_mode(robot)
    try:
        with pytest.raises(ValueError, match="activation failed"):
            select(robot, "drive")
        assert "first disable" in robot.events
        assert "second disable" in robot.events
        assert robot.second.request == 0
        assert "start" not in robot.events
    finally:
        robot.end_competition()


@pytest.mark.parametrize("phase", ["behavior", "component", "robot"])
def test_exception_resets_requests_even_if_native_loop_aborts(phase):
    class Broken(MotorComponent):
        def execute(self):
            self.request = 20
            if phase == "component":
                raise ValueError("component failed")
            super().execute()

    robot = make_robot(component=Broken)

    def periodic(self):
        self.motor.request = 15
        if phase == "behavior":
            raise ValueError("behavior failed")

    add_mode(robot, periodic=periodic)
    if phase == "robot":

        def robot_periodic(self):
            raise ValueError("robot failed")

        type(robot).robot_periodic = robot_periodic
    try:
        with pytest.raises(ValueError, match="failed"):
            select(robot, "drive")
        assert robot.motor.request == 0
    finally:
        robot.end_competition()


def test_never_started_close_releases_mode_and_requests():
    import weakref

    refs = []
    robot = make_robot()
    add_mode(robot, setup=lambda self: refs.append(weakref.ref(self)))
    add_mode(robot, "other")
    try:
        select(robot, "drive", enabled=False)
        assert refs[0]() is not None
        select(robot, "other", enabled=False)
        gc.collect()
        assert refs[0]() is None
        assert "enable" not in robot.events and "disable" not in robot.events
        assert robot.events.count("close") == 1
    finally:
        robot.end_competition()


def test_state_machine_opmode_runs_once_and_restarts_fresh(wpitime):
    from magicbot import MagicStateMachineOpMode, state, timed_state

    calls = []

    class Routine(MagicStateMachineOpMode):
        motor: MotorComponent

        def setup(self):
            calls.append(("setup", id(self)))

        @timed_state(duration=0.1, first=True, next_state="finish")
        def driving(self, initial_call):
            calls.append(("driving", initial_call))
            self.motor.request = 8

        @state
        def finish(self, initial_call):
            calls.append(("finish", initial_call))
            self.done()

    robot = make_robot()
    robot.add_opmode(Routine, RobotMode.AUTONOMOUS, "routine")
    robot.publish_opmodes()
    try:
        select(robot, "routine", mode=RobotMode.AUTONOMOUS)
        assert calls[1:] == [("driving", True)]
        assert ("output", 8) in robot.events
        wpitime.step(0.05)
        robot._loop_func()
        assert calls[-1] == ("driving", False)
        wpitime.step(0.06)
        robot._loop_func()
        assert calls[-1] == ("finish", True)
        before = list(calls)
        robot.events.clear()
        robot._loop_func()
        assert calls == before
        assert ("output", 0) in robot.events
        select(robot, "routine", enabled=False, mode=RobotMode.AUTONOMOUS)
        select(robot, "routine", mode=RobotMode.AUTONOMOUS)
        assert calls[-1] == ("driving", True)
        assert len([c for c in calls if c[0] == "setup"]) == 2
    finally:
        robot.end_competition()


def test_state_machine_timed_completion_does_not_repeat(wpitime):
    from magicbot import MagicStateMachineOpMode, timed_state

    calls = []

    class Routine(MagicStateMachineOpMode):
        @timed_state(duration=0.1, first=True)
        def running(self):
            calls.append("running")

    robot = make_robot()
    robot.add_opmode(Routine, RobotMode.AUTONOMOUS, "routine")
    robot.publish_opmodes()
    try:
        select(robot, "routine", mode=RobotMode.AUTONOMOUS)
        wpitime.step(0.11)
        robot._loop_func()
        robot._loop_func()
        assert calls == ["running"]
    finally:
        robot.end_competition()


def test_shared_state_machine_component_order_and_default(wpitime):
    from magicbot import (
        MagicOpMode,
        MagicOpModeRobot,
        StateMachine,
        default_state,
        state,
    )

    class Assist(StateMachine):
        motor: MotorComponent
        events: list

        @state(first=True)
        def driving(self):
            self.events.append("controller")
            self.motor.request = 3

        @default_state
        def idle(self):
            self.events.append("default")

    class Robot(MagicOpModeRobot):
        assist: Assist
        motor: MotorComponent

        def create_objects(self):
            self.events = []

    class Behavior(MagicOpMode):
        assist: Assist

        def periodic(self):
            self.assist.engage()

    robot = Robot(auto_discover=False)
    robot.add_opmode(Behavior, RobotMode.TELEOPERATED, "assisted")
    add_mode(robot, "idle", periodic=lambda self: None)
    try:
        select(robot, "assisted")
        assert robot.events.count("controller") == 1
        assert robot.events.index("controller") < robot.events.index(("output", 3))
        assert robot.motor.request == 0
        select(robot, "assisted", enabled=False)
        assert not robot.assist.is_executing
        robot.events.clear()
        select(robot, "idle")
        assert "default" in robot.events
        assert ("output", 0) in robot.events
    finally:
        robot.end_competition()


def test_failed_start_cancels_pending_shared_machine_engagement():
    from magicbot import MagicOpMode, MagicOpModeRobot, StateMachine, state

    calls = []

    class Assist(StateMachine):
        @state(first=True)
        def running(self):
            calls.append("unexpected run")

    class Robot(MagicOpModeRobot):
        assist: Assist

        def create_objects(self):
            pass

    class Broken(MagicOpMode):
        assist: Assist

        def start(self):
            self.assist.engage()
            raise ValueError("start failed")

    class Idle(MagicOpMode):
        pass

    robot = Robot(auto_discover=False)
    robot.add_opmode(Broken, RobotMode.TELEOPERATED, "broken")
    robot.add_opmode(Idle, RobotMode.TELEOPERATED, "idle")
    robot.publish_opmodes()
    try:
        with pytest.raises(ValueError, match="start failed"):
            select(robot, "broken")
        select(robot, "idle")
        assert not calls
    finally:
        robot.end_competition()


def test_state_machine_opmode_cancels_on_disable_and_supports_next_state():
    from magicbot import MagicStateMachineOpMode, state

    instances = []
    calls = []

    class Routine(MagicStateMachineOpMode):
        def setup(self):
            instances.append(self)

        @state(first=True)
        def first(self, initial_call):
            calls.append(("first", initial_call))
            self.next_state("second")

        @state
        def second(self, initial_call):
            calls.append(("second", initial_call))

    robot = make_robot()
    robot.add_opmode(Routine, RobotMode.AUTONOMOUS, "routine")
    robot.publish_opmodes()
    try:
        select(robot, "routine", mode=RobotMode.AUTONOMOUS)
        robot._loop_func()
        assert calls == [("first", True), ("second", True)]
        select(robot, "routine", enabled=False, mode=RobotMode.AUTONOMOUS)
        assert not instances[0].is_executing
        select(robot, "routine", mode=RobotMode.AUTONOMOUS)
        assert instances[1] is not instances[0]
        assert calls[-1] == ("first", True)
    finally:
        robot.end_competition()


def test_state_machine_lifecycle_overrides_rejected():
    from magicbot import MagicStateMachineOpMode

    with pytest.raises(TypeError, match="reserved"):

        class Invalid(MagicStateMachineOpMode):
            def periodic(self):
                pass


def test_native_disabled_hooks_run_and_reset_requests_on_error():
    robot = make_robot()
    add_mode(robot)

    def disabled_start(self):
        self.events.append("disabled start")
        self.motor.request = 17
        raise ValueError("disabled start failed")

    def disabled_end(self):
        self.events.append("disabled end")

    robot._loop_func()  # Establish the initial disabled state before enabling.
    type(robot).disabled_start = disabled_start
    type(robot).disabled_end = disabled_end
    try:
        select(robot, "drive")
        assert "disabled end" in robot.events
        with pytest.raises(ValueError, match="disabled start failed"):
            select(robot, "drive", enabled=False)
        assert "disabled start" in robot.events
        assert robot.motor.request == 0
    finally:
        robot.end_competition()


def test_simulation_start_runs_once_through_native_competition_loop():
    from magicbot import MagicOpModeRobot

    started = threading.Event()
    calls = []
    errors = []

    class Robot(MagicOpModeRobot):
        def create_objects(self):
            pass

        def simulation_start(self):
            super().simulation_start()
            calls.append("simulation start")
            started.set()

    robot = Robot(auto_discover=False)

    def run():
        try:
            robot.start_competition()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert started.wait(2.0), errors
    finally:
        robot.end_competition()
        thread.join(2.0)
    assert not thread.is_alive()
    assert not errors
    assert calls == ["simulation start"]


def test_simulation_start_error_resets_requests():
    robot = make_robot()

    def simulation_start(self):
        self.motor.request = 23
        raise ValueError("simulation start failed")

    type(robot).simulation_start = simulation_start
    try:
        with pytest.raises(ValueError, match="simulation start failed"):
            robot.start_competition()
        assert robot.motor.request == 0
    finally:
        robot.end_competition()


@pytest.mark.parametrize("blocked_hook", ["on_enable", "execute"])
def test_shutdown_waits_for_callbacks_and_cleans_up_on_robot_thread(blocked_hook):
    import hal.simulation

    entered = threading.Event()
    release = threading.Event()
    events = []
    errors = []

    class BlockingMotor(MotorComponent):
        def on_enable(self):
            events.append(("enable", threading.get_ident()))
            if blocked_hook == "on_enable":
                entered.set()
                if not release.wait(3.0):
                    raise TimeoutError("release activation")
                events.append(("enable returned", threading.get_ident()))

        def execute(self):
            events.append(("execute", threading.get_ident()))
            if blocked_hook == "execute":
                entered.set()
                if not release.wait(3.0):
                    raise TimeoutError("release execution")
                events.append(("execute returned", threading.get_ident()))

        def on_disable(self):
            events.append(("disable", threading.get_ident()))

    robot = make_robot(component=BlockingMotor)
    add_mode(robot, close=lambda self: events.append(("close", threading.get_ident())))
    option = DriverStationSim.get_opmode_options()[0]
    DriverStationSim.set_ds_attached(True)
    DriverStationSim.set_robot_mode(RobotMode.TELEOPERATED)
    DriverStationSim.set_opmode(option.id)
    DriverStationSim.set_enabled(True)
    DriverStationSim.notify_new_data()

    def run():
        try:
            robot.start_competition()
        except Exception as exc:
            errors.append(exc)

    hal.simulation.resume_timing()
    thread = threading.Thread(target=run)
    thread.start()
    try:
        assert entered.wait(2.0), errors
        robot.end_competition()
        during_stop = list(events)
    finally:
        release.set()
        robot.end_competition()
        thread.join(3.0)
    assert not thread.is_alive()
    assert not errors
    assert not any(name in {"disable", "close"} for name, _ in during_stop)
    assert [name for name, _ in events][-2:] == ["disable", "close"]
    assert all(ident == thread.ident for _, ident in events)


def test_end_exception_still_disables_all_components():
    robot = make_robot()

    def end(self):
        raise ValueError("end failed")

    add_mode(robot, end=end)
    try:
        select(robot, "drive")
        with pytest.raises(ValueError, match="end failed"):
            select(robot, "drive", enabled=False)
        assert robot.events.count("disable") == 1
        assert robot.motor.request == 0
    finally:
        robot.end_competition()
