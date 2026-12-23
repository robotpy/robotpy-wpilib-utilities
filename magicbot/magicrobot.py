import logging
from typing import Any

import hal

from robotpy_ext.autonomous import AutonomousModeSelector

from .magic_tunable import setup_tunables
from .magicrobot_base import MagicRobotBase

__all__ = ["MagicRobot"]


class MagicInjectError(ValueError):
    pass


class MagicRobot(MagicRobotBase):
    """
    Robots that use the MagicBot framework should use this as their
    base robot class. If you use this as your base, you must
    implement the following methods:

    - :meth:`create_objects`
    - :meth:`teleop_periodic`

    MagicRobot uses the :class:`.AutonomousModeSelector` to allow you
    to define multiple autonomous modes and to select one of them via
    OpModes in the Driver Station.

    MagicRobot will set the following NetworkTables variables
    automatically:

    - ``/robot/mode``: one of 'disabled', 'auto', 'teleop', or 'utility'
    - ``/robot/is_simulation``: True/False
    - ``/robot/is_ds_attached``: True/False

    """

    #: Amount of time each loop takes (default is 20ms)
    control_loop_wait_time = 0.020

    #: Error report interval: when an FMS is attached, how often should
    #: uncaught exceptions be reported?
    error_report_interval = 0.5

    #: A Python logging object that you can use to send messages to the log.
    #: It is recommended to use this instead of print statements.
    logger = logging.getLogger("robot")

    #: If True, teleop_periodic will be called in autonomous mode
    use_teleop_in_autonomous = False

    def __init__(self) -> None:
        super().__init__()

        self.__last_robot_mode = None

    def simulation_init(self) -> None:
        """Robot-wide simulation initialization code should go here.

        Users should override this method for default Robot-wide simulation
        related initialization which will be called when the robot is first
        started. It will be called exactly one time after the robot class
        constructor is called only when the robot is in simulation.
        """

    def autonomous_init(self) -> None:
        """Initialization code for autonomous mode may go here.

        Users may override this method for initialization code which
        will be called each time the robot enters autonomous mode,
        regardless of the selected autonomous mode.

        This can be useful for code that must be run at the beginning of a match.

        .. note::

           This method is called after every component's ``on_enable`` method,
           but before the selected autonomous mode's ``on_enable`` method.
        """

    def teleop_init(self) -> None:
        """
        Initialization code for teleop control code may go here.

        Users may override this method for initialization code which will be
        called each time the robot enters teleop mode.

        .. note:: The ``on_enable`` functions of all components are called
                  before this function is called.
        """

    def teleop_periodic(self):
        """
        Periodic code for teleop mode should go here.

        Users should override this method for code which will be called
        periodically at a regular rate while the robot is in teleop mode.

        This code executes before the ``execute`` functions of all
        components are called.

        .. note:: If you want this function to be called in autonomous
                  mode, set ``use_teleop_in_autonomous`` to True in your
                  robot class.
        """
        func = self.teleop_periodic.__func__
        if not hasattr(func, "firstRun"):
            self.logger.warning(
                "Default MagicRobot.teleop_periodic() method... Override me!"
            )
            func.firstRun = False

    def disabled_init(self) -> None:
        """
        Initialization code for disabled mode may go here.

        Users may override this method for initialization code which will be
        called each time the robot enters disabled mode.

        .. note:: The ``on_disable`` functions of all components are called
                  before this function is called.
        """

    def disabled_periodic(self):
        """
        Periodic code for disabled mode should go here.

        Users should override this method for code which will be called
        periodically at a regular rate while the robot is in disabled mode.

        This code executes before the ``execute`` functions of all
        components are called.
        """
        func = self.disabled_periodic.__func__
        if not hasattr(func, "firstRun"):
            self.logger.warning(
                "Default MagicRobot.disabled_periodic() method... Override me!"
            )
            func.firstRun = False

    def utility_init(self) -> None:
        """Initialization code for utility mode should go here.

        Users should override this method for initialization code which will be
        called each time the robot enters utility mode.
        """

    def utility_periodic(self) -> None:
        """Periodic code for utility mode should go here."""

    #
    # Internal API
    #

    def _loop(self, word: hal.ControlWord) -> None:
        enabled = word.is_enabled()
        mode = word.get_robot_mode() if enabled else None

        previous_mode = self.__last_robot_mode

        if mode != previous_mode:
            self._handle_mode_transition(previous_mode, mode)

        self.__last_robot_mode = mode

        if not enabled:
            self._disabled_iteration()

        elif mode == hal.RobotMode.AUTONOMOUS:
            self._autonomous_iteration()

        elif mode == hal.RobotMode.UTILITY:
            self._utility_iteration()

        else:
            self._teleop_iteration()

    def _handle_mode_transition(self, previous_mode, mode) -> None:
        # Handle component lifecycle transitions.
        if previous_mode is None and mode is not None:
            self._on_mode_enable_components()

        elif previous_mode is not None and mode is None:
            self._on_mode_disable_components()

        # Clean up the previous mode.
        if previous_mode == hal.RobotMode.AUTONOMOUS:
            self._autonomous_end()

        # Initialize the new mode.
        if mode is None:
            return

        if mode == hal.RobotMode.AUTONOMOUS:
            self._autonomous_init()

        elif mode == hal.RobotMode.TELEOPERATED:
            self._teleop_init()

        elif mode == hal.RobotMode.UTILITY:
            self._utility_init()

    def _autonomous_init(self) -> None:
        self._nt_put_mode("auto")
        self._nt_put_is_ds_attached(self._is_ds_attached())

        try:
            self.autonomous_init()
        except:
            self.on_exception(force_report=True)

        self.logger.info("Begin autonomous")

        try:
            self._automodes.start()
        except:
            self.on_exception(force_report=True)

        self.watchdog.add_epoch("auto on_enable")

    def _autonomous_iteration(self) -> None:
        try:
            self._automodes.periodic()
        except:
            self.on_exception()

        self.watchdog.add_epoch("auto on_iteration")

        if self.use_teleop_in_autonomous:
            try:
                self.teleop_periodic()
            except:
                self.on_exception()

        self._enabled_periodic()

    def _autonomous_end(self) -> None:
        try:
            self._automodes.disable()
        except:
            self.on_exception(force_report=True)

        self.logger.info("Autonomous mode ended")

    def _teleop_init(self) -> None:
        self._nt_put_mode("teleop")
        self._nt_put_is_ds_attached(self._is_ds_attached())

        try:
            self.teleop_init()
        except:
            self.on_exception(force_report=True)

    def _teleop_iteration(self) -> None:
        try:
            self.teleop_periodic()
        except:
            self.on_exception()

        self.watchdog.add_epoch("teleop_periodic()")
        self._enabled_periodic()

    def _disabled_iteration(self) -> None:
        self._nt_put_mode("disabled")
        self._nt_put_is_ds_attached(self._is_ds_attached())

        try:
            self.disabled_periodic()
        except:
            self.on_exception()

        self.watchdog.add_epoch("disabled_periodic()")
        self._do_periodics()

    def _utility_init(self) -> None:
        self._nt_put_mode("utility")
        self._nt_put_is_ds_attached(self._is_ds_attached())

        try:
            self.utility_init()
        except:
            self.on_exception(force_report=True)

    def _utility_iteration(self) -> None:
        try:
            self.utility_periodic()
        except:
            self.on_exception()

        self.watchdog.add_epoch("utility_periodic()")
        self._do_periodics()

    def _create_additional_objects(self) -> None:
        self._automodes = AutonomousModeSelector("autonomous")

    def _setup_additional_components(self, injectables: dict[str, Any]) -> None:
        for mode in self._automodes.modes.values():
            mode.logger = logging.getLogger(mode.MODE_NAME)

            setup_tunables(
                mode,
                mode.MODE_NAME,
                "autonomous",
            )

            self._setup_vars(
                mode.MODE_NAME,
                mode,
                injectables,
            )

    def _finish_additional_components(self) -> None:
        for mode in self._automodes.modes.values():
            setup = getattr(mode, "setup", None)
            if setup is not None:
                setup()
