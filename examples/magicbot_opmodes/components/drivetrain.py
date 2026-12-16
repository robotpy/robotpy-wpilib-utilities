import wpilib_drivers

from magicbot import feedback, will_reset_to


class Drivetrain:
    left_motor: wpilib_drivers.PWMSparkMax
    right_motor: wpilib_drivers.PWMSparkMax

    forward = will_reset_to(0.0)
    turn = will_reset_to(0.0)

    def drive(self, forward: float, turn: float) -> None:
        self.forward = forward
        self.turn = turn

    def execute(self) -> None:
        left = self.forward + self.turn
        right = self.forward - self.turn
        scale = max(1.0, abs(left), abs(right))
        self.left_motor.set_throttle(left / scale)
        self.right_motor.set_throttle(right / scale)

    def on_disable(self) -> None:
        self.left_motor.set_throttle(0.0)
        self.right_motor.set_throttle(0.0)

    @feedback
    def get_forward_request(self) -> float:
        return self.forward
