"""MagicBot component ownership with native WPILib opmode scheduling."""

import contextlib
import logging
from functools import partial

import hal
import wpilib
from ntcore import NetworkTableInstance
from wpilib.opmodes import OpModeRobot

from . import _opmode_compat
from ._component_runtime import ComponentRuntime

_ROBOT_HOOKS = frozenset(
    {
        "enabled_periodic",
        "disabled_start",
        "disabled_periodic",
        "disabled_end",
        "none_periodic",
        "driver_station_connected",
        "simulation_start",
        "simulation_periodic",
    }
)


class MagicOpModeRobot(OpModeRobot):
    """Opt-in MagicBot robot using WPILib opmode discovery and scheduling.

    Declare shared components as annotations and create hardware in
    :meth:`create_objects`. Select behaviors derived from :class:`MagicOpMode`.
    All active opmode types, including utility, execute shared components.

    ``robot_periodic`` is a user hook: framework dispatch executes components
    before it and resets transient requests afterward, even when overridden.
    Loop ownership, attribute dispatch and ``_magic_*`` names are reserved.
    """

    logger = logging.getLogger("robot")
    error_report_interval = 0.5

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        reserved = {
            "__getattribute__",
            "start_competition",
            "_loop_func",
            "end_competition",
        }
        invalid = reserved.intersection(cls.__dict__)
        invalid.update(n for n in cls.__dict__ if n.startswith("_magic_"))
        if invalid:
            raise TypeError(
                f"Reserved MagicOpModeRobot hooks: {', '.join(sorted(invalid))}"
            )

    def __init__(self, *, auto_discover: bool = True):
        super().__init__(auto_discover=False)
        hal.report_usage("Framework", "Magicbot")
        self._exclude_from_injection = ["logger"]
        self._magic_last_error = -10.0
        self._magic_mode = None
        self._magic_session = None
        self._magic_attempted = []
        self._magic_active = False
        self._magic_runtime = ComponentRuntime(self)
        self._magic_nt = NetworkTableInstance.get_default().get_table("/robot")
        self._magic_nt.put_boolean("is_simulation", self.is_simulation())
        self.create_objects()
        self._magic_runtime.create_components()
        if auto_discover:
            _opmode_compat.discover_and_register(self)

    def __getattribute__(self, name):
        if name == "robot_periodic":
            return MagicOpModeRobot._magic_robot_periodic.__get__(self)
        if name in _ROBOT_HOOKS:
            return partial(MagicOpModeRobot._magic_call_robot_hook, self, name)
        return super().__getattribute__(name)

    def create_objects(self) -> None:
        """Create shared hardware and other injectable objects here."""
        raise NotImplementedError

    def robot_periodic(self) -> None:
        """Disabled-safe user work, after component execution and feedback."""

    def enabled_periodic(self) -> None:
        """User work immediately before the enabled opmode's periodic hook."""

    def disabled_start(self) -> None:
        """User work when the robot becomes disabled."""

    def disabled_periodic(self) -> None:
        """Disabled-safe user work before the selected mode's disabled hook."""

    def disabled_end(self) -> None:
        """User work when the robot leaves disabled state."""

    def none_periodic(self) -> None:
        """User work when no opmode is selected."""

    def driver_station_connected(self) -> None:
        """Called once when the Driver Station first connects."""

    def simulation_start(self) -> None:
        """Initialize simulation, once, through WPILib."""

    def simulation_periodic(self) -> None:
        """Simulation work after the framework's post-behavior processing."""

    def add_opmode(
        self,
        opmode_cls,
        mode,
        name,
        group=None,
        description=None,
        text_color=None,
        background_color=None,
    ) -> None:
        """Register a MagicOpMode class explicitly; publish_opmodes() afterward."""
        _opmode_compat.register_opmode(
            self,
            opmode_cls,
            mode,
            name,
            group,
            description,
            text_color,
            background_color,
        )

    def add_opmode_factory(self, *args, **kwargs):
        raise TypeError(
            "Raw opmode factories are reserved; use add_opmode(MagicOpModeSubclass, ...)"
        )

    def _prepare_mode(self, mode) -> None:
        mode._magic_closed = False
        metadata = getattr(type(mode), "_wpilib_opmode_metadata", None)
        name = (
            f"{metadata.mode.name}/{metadata.name}"
            if metadata is not None
            else type(mode).__name__
        )
        self._magic_runtime.prepare_mode(mode, name)
        self._magic_mode = mode

    def _release_mode(self, mode) -> None:
        self._magic_runtime.release_mode(mode)
        if self._magic_mode is mode:
            self._magic_mode = None

    def _start_mode(self, mode) -> None:
        self._magic_session = mode
        self._magic_active = False
        self._magic_attempted = []
        try:
            for _, component in self._magic_runtime.components:
                self._magic_attempted.append(component)
                on_enable = getattr(component, "on_enable", None)
                if on_enable is not None:
                    on_enable()
            type(mode).start(mode)
        except Exception:
            # Cleanup all attempted enables before reporting the original error.
            errors = self._magic_finish_session(mode)
            for error in errors:
                self.logger.error(
                    "Error cleaning up failed activation",
                    exc_info=(type(error), error, error.__traceback__),
                )
            self.on_exception(force_report=True)
        else:
            self._magic_active = True

    def _periodic_mode(self, mode) -> None:
        if self._magic_active and self._magic_session is mode:
            try:
                type(mode).periodic(mode)
            except Exception:
                self._magic_runtime.reset_requests()
                self.on_exception()

    def _disabled_mode(self, mode) -> None:
        try:
            type(mode).disabled_periodic(mode)
        except Exception:
            self._magic_runtime.reset_requests()
            self.on_exception()

    def _magic_finish_session(self, mode):
        if self._magic_session is not mode:
            return []
        self._magic_active = False
        self._magic_session = None
        attempted, self._magic_attempted = self._magic_attempted, []
        errors = []
        try:
            try:
                type(mode).end(mode)
            except Exception as exc:
                errors.append(exc)
            for component in attempted:
                try:
                    on_disable = getattr(component, "on_disable", None)
                    if on_disable is not None:
                        on_disable()
                except Exception as exc:
                    errors.append(exc)
        finally:
            self._magic_runtime.reset_requests()
        return errors

    def _magic_report_errors(self, errors):
        for error in errors:
            try:
                raise error
            except Exception:
                self.on_exception(force_report=True)

    def _end_mode(self, mode) -> None:
        self._magic_report_errors(self._magic_finish_session(mode))

    def _close_mode(self, mode) -> None:
        if mode._magic_closed:
            return
        mode._magic_closed = True
        errors = self._magic_finish_session(mode)
        try:
            type(mode).close(mode)
        except Exception as exc:
            errors.append(exc)
        finally:
            self._release_mode(mode)
        self._magic_report_errors(errors)

    def _magic_robot_periodic(self) -> None:
        try:
            if self._magic_active:
                self._magic_runtime.execute_components()
            self._magic_runtime.publish_feedback()
            type(self).robot_periodic(self)
        except Exception:
            self.on_exception()
        finally:
            self._magic_runtime.reset_requests()
            state = wpilib.RobotState
            mode = "disabled"
            if state.is_enabled():
                mode = (
                    "auto"
                    if state.is_autonomous()
                    else "utility" if state.is_utility() else "teleop"
                )
            self._magic_nt.put_string("mode", mode)
            self._magic_nt.put_boolean("is_ds_attached", state.is_ds_attached())

    def _magic_call_robot_hook(self, name):
        try:
            getattr(type(self), name)(self)
        except Exception:
            self._magic_runtime.reset_requests()
            self.on_exception()

    def start_competition(self) -> None:
        """Run WPILib's loop and finalize resources on its owning thread."""
        try:
            super().start_competition()
        finally:
            if self._magic_mode is not None:
                self._close_mode(self._magic_mode)

    def end_competition(self) -> None:
        """Request loop termination; safe to call from another thread.

        Cleanup runs in start_competition() after the in-flight callback returns,
        never concurrently with activation or component execution.
        """
        super().end_competition()

    def on_exception(self, force_report: bool = False) -> None:
        """Propagate development errors; report and consume errors under FMS."""
        if not wpilib.RobotState.is_fms_attached():
            raise
        now = wpilib.Timer.get_timestamp()
        try:
            if (
                force_report
                or now - self._magic_last_error > self.error_report_interval
            ):
                wpilib.report_error("Unexpected exception", True)
        except Exception:
            pass
        self._magic_last_error = now

    @contextlib.contextmanager
    def consume_exceptions(self, force_report: bool = False):
        """Apply :meth:`on_exception` to errors in the enclosed user work."""
        try:
            yield
        except Exception:
            self.on_exception(force_report=force_report)
