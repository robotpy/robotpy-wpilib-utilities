#
# Copyright (c) FIRST and other WPILib contributors.
# Open Source Software; you can modify and/or share it under the terms of
# the WPILib BSD license file in the root directory of this project.
#

import logging

import wpilib

from magicbot import feedback, will_reset_to

from .component1 import Component1


class Component2:
    component1: Component1
    some_motor: wpilib.PWMMotorController

    # This is set to the value in robot.py
    SOME_CONSTANT: int

    # Loggers are automatically created by magicbot.
    # You don't need this annotation, but this type hint helps type checkers (like your IDE)
    logger: logging.Logger

    # This gets reset after each invocation of execute()
    did_something = will_reset_to(False)

    def on_enable(self) -> None:
        """Called when the robot enters teleop or autonomous mode"""
        self.logger.info(
            "Robot is enabled: I have SOME_CONSTANT=%s", self.SOME_CONSTANT
        )

    def do_something(self) -> None:
        self.did_something = True

    # Use @feedback to send state external to the robot code to NetworkTables.
    # This will be called after execute().
    @feedback
    def get_motor_voltage(self) -> float:
        return self.some_motor.get_voltage()

    def execute(self) -> None:
        if self.did_something:
            self.some_motor.set_throttle(1)
        else:
            self.some_motor.set_throttle(0)
