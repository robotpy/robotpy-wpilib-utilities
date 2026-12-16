from typing import override

import wpilib
from magicbot import MagicOpMode
from wpilib.opmodes import teleop

from components.drivetrain import Drivetrain


@teleop(name="Competition", group="Driving")
class CompetitionDrive(MagicOpMode):
    drivetrain: Drivetrain
    driver: wpilib.XboxController

    @override
    def periodic(self) -> None:
        self.drivetrain.drive(-self.driver.get_left_y(), self.driver.get_right_x())


@teleop(name="Demo", group="Driving")
class DemoDrive(MagicOpMode):
    drivetrain: Drivetrain
    driver: wpilib.XboxController

    @override
    def periodic(self) -> None:
        # No request means no motion on this cycle. This is not a safety-rated
        # speed limiter: supervise demonstrations and retain normal DS controls.
        if self.driver.get_left_bumper_button():
            self.drivetrain.drive(
                -self.driver.get_left_y() * 0.25,
                self.driver.get_right_x() * 0.25,
            )
