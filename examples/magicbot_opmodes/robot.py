"""Native MagicBot opmodes: shared hardware, selectable behaviors."""

from typing import override

import wpilib
import wpilib_drivers
from magicbot import MagicOpModeRobot

from components.drivetrain import Drivetrain


class Robot(MagicOpModeRobot):
    drivetrain: Drivetrain

    @override
    def create_objects(self) -> None:
        self.left_motor = wpilib_drivers.PWMSparkMax(0)
        self.right_motor = wpilib_drivers.PWMSparkMax(1)
        self.right_motor.set_inverted(True)
        self.driver = wpilib.XboxController(0)
