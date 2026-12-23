import hal
import wpilib

from magicbot.magicopmoderobot import MagicOpModeRobot


class Component:
    def execute(self) -> None:
        pass


class SampleOpMode(wpilib.OpMode):
    component: Component


class SampleRobot(MagicOpModeRobot):
    opmode_auto_discover = False
    component: Component

    def create_objects(self) -> None:
        self.add_opmode(
            SampleOpMode,
            hal.RobotMode.TELEOPERATED,
            name="MagicOpModeBaseIntegration",
        )


def test_opmode_uses_base_component_injection(monkeypatch) -> None:
    published = []
    monkeypatch.setattr(
        MagicOpModeRobot,
        "publish_opmodes",
        lambda self: published.append(self),
    )

    wpilib.RobotState.clear_opmodes()
    try:
        robot = SampleRobot()
        assert published == [robot]

        opmode = robot._create_opmode(
            "MagicOpModeBaseIntegration", SampleOpMode, hal.RobotMode.TELEOPERATED
        )

        assert isinstance(opmode, SampleOpMode)
        assert opmode.component is robot.component
    finally:
        wpilib.RobotState.clear_opmodes()
