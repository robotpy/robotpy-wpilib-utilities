import warnings

from wpilib.testing.robot_tests import test_opmode

warnings.warn(
    "test_all_autonomous is removed. Import test_opmode from wpilib.testing.robot_tests instead",
    DeprecationWarning,
    stacklevel=2,
)
