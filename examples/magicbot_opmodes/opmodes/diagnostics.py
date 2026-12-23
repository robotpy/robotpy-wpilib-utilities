from typing import override

import wpilib
from magicbot import MagicOpMode
from wpilib.opmodes import utility

from components.drivetrain import Drivetrain


@utility(name="Drive check", group="Diagnostics")
class DriveCheck(MagicOpMode):
    drivetrain: Drivetrain
    driver: wpilib.XboxController

    @override
    def periodic(self) -> None:
        # Utility runs ALL shared components, including controller defaults.
        # This example's only component is the drivetrain.
        if self.driver.get_a_button():
            self.drivetrain.drive(0.1, 0.0)
