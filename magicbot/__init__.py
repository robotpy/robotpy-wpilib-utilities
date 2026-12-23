from .magicrobot import MagicRobot
from .magicopmode import MagicOpMode, MagicStateMachineOpMode
from .magicopmoderobot import MagicOpModeRobot
from .magic_tunable import feedback, tunable
from .magic_reset import will_reset_to

from .state_machine import (
    AutonomousStateMachine,
    StateMachine,
    default_state,
    state,
    timed_state,
)

__all__ = (
    "MagicRobot",
    "MagicOpMode",
    "MagicOpModeRobot",
    "MagicStateMachineOpMode",
    "feedback",
    "tunable",
    "will_reset_to",
    "AutonomousStateMachine",
    "StateMachine",
    "default_state",
    "state",
    "timed_state",
)
