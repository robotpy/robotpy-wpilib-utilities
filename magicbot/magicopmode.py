"""MagicBot behaviors running under WPILib's native opmode lifecycle."""

from functools import partial

import wpilib

from .state_machine import AutonomousStateMachine, StateMachine


class _MagicOpModeInitializationError(RuntimeError):
    """Initialization failed; must not trigger WPILib's TypeError retry."""


class _MagicOpModeMeta(type(wpilib.OpMode)):
    def __new__(mcls, name, bases, namespace, **kwargs):
        if namespace.get("__module__") != __name__:
            reserved = {
                "__init__",
                "__new__",
                "__getattribute__",
                "get_callbacks",
                "add_periodic",
            }
            invalid = reserved.intersection(namespace)
            invalid.update(n for n in namespace if n.startswith("_magic_"))
            if invalid:
                raise TypeError(
                    f"{name}: reserved MagicOpMode hooks: {', '.join(sorted(invalid))}; "
                    "initialize in setup() and use the main periodic loop"
                )
        return super().__new__(mcls, name, bases, namespace, **kwargs)

    def __call__(cls, robot):
        instance = None
        try:
            instance = super().__call__(robot)
            robot._prepare_mode(instance)
            return instance
        except Exception as exc:
            if instance is not None:
                robot._release_mode(instance)
            raise _MagicOpModeInitializationError(
                f"Could not initialize opmode {cls.__name__}"
            ) from exc


_MODE_DISPATCH = {
    "start": "_start_mode",
    "periodic": "_periodic_mode",
    "end": "_end_mode",
    "close": "_close_mode",
    "disabled_periodic": "_disabled_mode",
}


class MagicOpMode(wpilib.OpMode, metaclass=_MagicOpModeMeta):
    """An injectable, selectable MagicBot behavior.

    Use WPILib's ``@autonomous``, ``@teleop`` or ``@utility`` decorators.
    Initialize instance state in :meth:`setup`, after injection. Hardware and
    shared components belong to :class:`MagicOpModeRobot`, not this object.

    Constructors, allocation, attribute dispatch and custom-rate callbacks are
    reserved by the framework. Ordinary lifecycle overrides may call ``super()``.
    """

    def __init__(self, robot):
        super().__init__()
        self._magic_robot = robot

    def __getattribute__(self, name):
        dispatch = _MODE_DISPATCH.get(name)
        if dispatch is not None:
            robot = object.__getattribute__(self, "_magic_robot")
            return partial(getattr(robot, dispatch), self)
        return super().__getattribute__(name)

    def setup(self) -> None:
        """Called once per selected instance, after dependency injection."""

    def start(self) -> None:
        """Called after shared components have been enabled."""

    def periodic(self) -> None:
        """Express intent before MagicBot executes shared components."""

    def disabled_periodic(self) -> None:
        """Disabled-safe preparation while selected but not running."""

    def end(self) -> None:
        """Cancel this behavior when its enabled session ends."""

    def close(self) -> None:
        """Release mode-local resources, even if this mode never started."""


class MagicStateMachineOpMode(MagicOpMode, AutonomousStateMachine):
    """A selectable, run-once autonomous-style state machine.

    Define ``@state``/``@timed_state`` methods and optionally ``setup()``.
    ``done()`` completes the sequence, not the enabled component session.
    The adapter owns ``start``, ``periodic`` and ``end``; do not override them.
    Shared :class:`StateMachine` components continue to work independently.
    """

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        invalid = {"start", "periodic", "end"}.intersection(cls.__dict__)
        if invalid:
            raise TypeError(
                f"State-machine opmode lifecycle is reserved: {', '.join(sorted(invalid))}"
            )

    def __new__(cls, robot):
        instance = wpilib.OpMode.__new__(cls)
        StateMachine._build_states(instance)
        return instance

    def start(self) -> None:
        AutonomousStateMachine.on_enable(self)

    def periodic(self) -> None:
        # on_iteration owns the run-once engagement latch; its time argument
        # is retained for legacy compatibility but is not used by the machine.
        AutonomousStateMachine.on_iteration(self, 0.0)

    def end(self) -> None:
        self.done()
