"""Version-sensitive RobotPy discovery integration, kept in one place."""

from wpilib._impl import opmode as upstream

from .magicopmode import MagicOpMode


def validate_mode(cls):
    if not isinstance(cls, type) or not issubclass(cls, MagicOpMode):
        raise TypeError("MagicOpModeRobot requires MagicOpMode subclasses")


def discover_and_register(robot) -> None:
    # Upstream imports candidates and registers through the native base directly.
    # No selected instance exists yet, so validation can still fail atomically.
    upstream.discover_and_register(robot)
    try:
        for cls in upstream.decorated_opmodes():
            validate_mode(cls)
    except Exception:
        robot.clear_opmodes()
        robot.publish_opmodes()
        raise


def register_opmode(robot, cls, *args, **kwargs) -> None:
    validate_mode(cls)
    upstream.register_opmode(robot, cls, *args, **kwargs)
