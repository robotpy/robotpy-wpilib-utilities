from magicbot import MagicStateMachineOpMode, state, timed_state
from wpilib.opmodes import autonomous

from components.drivetrain import Drivetrain


@autonomous(name="Drive and turn", group="Simple")
class DriveAndTurn(MagicStateMachineOpMode):
    drivetrain: Drivetrain

    @timed_state(duration=2.0, first=True, next_state="turn")
    def forward(self) -> None:
        self.drivetrain.drive(0.3, 0.0)

    @timed_state(duration=0.5, next_state="finish")
    def turn(self) -> None:
        self.drivetrain.drive(0.0, 0.2)

    @state
    def finish(self) -> None:
        self.done()
