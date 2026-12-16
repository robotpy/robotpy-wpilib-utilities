import contextlib
import inspect
import logging
from collections.abc import Callable
from typing import Any

import hal
import tunables
import wpilib
from ntcore import NetworkTableInstance

from robotpy_ext.autonomous import AutonomousModeSelector
from robotpy_ext.misc import NotifierDelay
from robotpy_ext.misc.simple_watchdog import SimpleWatchdog

from ._component_runtime import (
    collect_injectables,
    create_component,
    discover_components,
    inject_attributes,
)
from .magic_reset import collect_resets
from .magic_tunable import collect_feedbacks, setup_tunables, tunable

__all__ = ["MagicRobot"]


class MagicInjectError(ValueError):
    pass


class MagicRobot(wpilib.RobotBase):
    """
    Robots that use the MagicBot framework should use this as their
    base robot class. If you use this as your base, you must
    implement the following methods:

    - :meth:`create_objects`
    - :meth:`teleop_periodic`

    MagicRobot uses the :class:`.AutonomousModeSelector` to allow you
    to define multiple autonomous modes and to select one of them via
    the SmartDashboard.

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
        hal.report_usage("Framework", "Magicbot")

        self._exclude_from_injection = ["logger"]

        self.__last_error_report = -10.0

        self._components: list[tuple[str, Any]] = []
        self._feedbacks: list[tuple[Callable[[], Any], Callable[[Any], Any]]] = []
        self._reset_components: list[tuple[dict[str, Any], Any]] = []

        self.__done = False

        # cache these
        self.__is_ds_attached = wpilib.RobotState.is_ds_attached
        self.__tunables_update = tunables.TunableRegistry.update

        # Create the user's objects and stuff here
        self.create_objects()

        # Load autonomous modes
        self._automodes = AutonomousModeSelector("autonomous")

        # Next, create the robot components and wire them together
        self._create_components()

        self.__nt = NetworkTableInstance.get_default().get_table("/robot")

        self.__nt_put_is_ds_attached = self.__nt.get_entry("is_ds_attached").set_boolean
        self.__nt_put_mode = self.__nt.get_entry("mode").set_string

        self.__nt.put_boolean("is_simulation", self.is_simulation())
        self.__nt_put_is_ds_attached(self.__is_ds_attached())

        self.watchdog = SimpleWatchdog(self.control_loop_wait_time)

        self.__periodics: list[tuple[Callable[[], None], str]] = [
            (self.robot_periodic, "robot_periodic()"),
        ]

        if self.is_simulation():
            self.simulation_init()
            self.__periodics.append(
                (self.__simulation_periodic, "simulation_periodic()")
            )

    def simulation_init(self) -> None:
        """Robot-wide simulation initialization code should go here.

        Users should override this method for default Robot-wide simulation
        related initialization which will be called when the robot is first
        started. It will be called exactly one time after the robot class
        constructor is called only when the robot is in simulation.
        """
        pass

    def simulation_periodic(self) -> None:
        """Periodic simulation code should go here.

        This function is called in a simulated robot after user code executes.
        """
        pass

    def __simulation_periodic(self) -> None:
        hal.sim_periodic_before()
        self.simulation_periodic()
        hal.sim_periodic_after()

    def create_objects(self) -> None:
        """
        You should override this and initialize all of your wpilib
        objects here (and not in your components, for example). This
        serves two purposes:

        - It puts all of your motor/sensor initialization in the same
          place, so that if you need to change a port/pin number it
          makes it really easy to find it. Additionally, if you want
          to create a simplified robot program to test a specific
          thing, it makes it really easy to copy/paste it elsewhere

        - It allows you to use the magic injection mechanism to share
          variables between components

        .. note:: Do not access your magic components in this function,
                  as their instances have not been created yet. Do not
                  create them either.
        """
        raise NotImplementedError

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
        pass

    def teleop_init(self) -> None:
        """
        Initialization code for teleop control code may go here.

        Users may override this method for initialization code which will be
        called each time the robot enters teleop mode.

        .. note:: The ``on_enable`` functions of all components are called
                  before this function is called.
        """
        pass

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
        pass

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
        pass

    def utility_periodic(self) -> None:
        """Periodic code for utility mode should go here."""
        pass

    def robot_periodic(self) -> None:
        """
        Periodic code for all modes should go here.

        Users must override this method to utilize it
        but it is not required.

        This function gets called last in each mode.
        You may use it for any code you need to run
        during all modes of the robot (e.g NetworkTables updates)

        The default implementation will update WPILib's Tunables
        (Not to be confused with Magicbot's which auto updates)
        """
        watchdog = self.watchdog
        self.__tunables_update()
        watchdog.add_epoch("TunableRegistry.update()")

    def on_exception(self, force_report: bool = False) -> None:
        """
        This function must *only* be called when an unexpected exception
        has occurred that would otherwise crash the robot code. Use this
        inside your :meth:`teleop_periodic` function.

        If the FMS is attached (e.g. during a real competition match),
        this function will return without raising an error. However,
        it will try to report one-off errors to the Driver Station so
        that it will be recorded in the Driver Station log.
        Repeated errors may not get logged.

        Example usage::

            def teleop_periodic(self):
                try:
                    if self.joystick.get_trigger():
                        self.shooter.shoot()
                except:
                    self.on_exception()

                try:
                    if self.gamepad.get_left_bumper_button():
                        self.ball_intake.run()
                except:
                    self.on_exception()

                # and so on...

        :param force_report: Always report the exception to the DS. Don't
                             set this to True
        """
        # If the FMS is not attached, crash the robot program
        if not wpilib.RobotState.is_fms_attached():
            raise

        # Otherwise, if the FMS is attached then try to report the error via
        # the driver station console. Maybe.
        now = wpilib.Timer.get_timestamp()

        try:
            if (
                force_report
                or (now - self.__last_error_report) > self.error_report_interval
            ):
                wpilib.report_error("Unexpected exception", True)
        except:
            pass  # ok, can't do anything here

        self.__last_error_report = now

    @contextlib.contextmanager
    def consume_exceptions(self, force_report: bool = False):
        """
        This returns a context manager which will consume any uncaught
        exceptions that might otherwise crash the robot.

        Example usage::

            def teleop_periodic(self):
                with self.consume_exceptions():
                    if self.joystick.get_trigger():
                        self.shooter.shoot()

                with self.consume_exceptions():
                    if self.gamepad.get_left_bumper_button():
                        self.ball_intake.run()

                # and so on...

        :param force_report: Always report the exception to the DS. Don't
                             set this to True

        .. seealso:: :meth:`on_exception` for more details
        """
        try:
            yield
        except:
            self.on_exception(force_report=force_report)

    #
    # Internal API
    #

    def start_competition(self) -> None:
        """
        This runs the mode-switching loop.

        .. warning:: Internal API, don't override
        """

        # Simulation waits for a notifier alarm armed after program start.
        wpilib.RobotState.observe_user_program_starting()
        with NotifierDelay(self.control_loop_wait_time) as delay:
            while not self.__done:
                word = hal.get_control_word()

                if not word.is_enabled():
                    self._disabled(delay)
                elif word.is_autonomous():
                    self.autonomous(delay)
                elif word.is_utility():
                    self._utility(delay)
                else:
                    self._operator_control(delay)

    def end_competition(self) -> None:
        """Request shutdown on the next loop tick.

        When simulation timing is paused, advance time asynchronously after
        this call so the loop can wake and free its notifier.
        """
        self.__done = True

    def autonomous(self, delay: NotifierDelay) -> None:
        """
        MagicRobot will do The Right Thing and automatically load all
        autonomous mode routines defined in the autonomous folder.

        .. warning:: Internal API, don't override
        """

        self.__nt_put_mode("auto")
        self.__nt_put_is_ds_attached(self.__is_ds_attached())

        self._on_mode_enable_components()

        try:
            self.autonomous_init()
        except:
            self.on_exception(force_report=True)

        auto_functions: tuple[Callable[[], None], ...] = (self._enabled_periodic,)

        if self.use_teleop_in_autonomous:
            auto_functions = (self.teleop_periodic,) + auto_functions

        auto = self._automodes
        watchdog = self.watchdog
        watchdog.reset()

        self.logger.info("Begin autonomous")

        try:
            auto.start()
        except:
            self.on_exception(force_report=True)
        watchdog.add_epoch("auto on_enable")

        #
        # Autonomous control loop
        #

        observe = hal.observe_user_program
        refresh_data = wpilib.DriverStationBackend.refresh_data
        get_control_word = hal.get_control_word

        while not self.__done:
            refresh_data()
            word = get_control_word()
            if not word.is_autonomous_enabled():
                break

            observe(word.get_value())
            try:
                auto.periodic()
            except:
                self.on_exception()
            watchdog.add_epoch("auto on_iteration")

            for fn in auto_functions:
                fn()

            # watchdog.disable()
            watchdog.print_if_expired()

            delay.wait()
            watchdog.reset()

        #
        # Done with autonomous, finish up
        #

        try:
            auto.disable()
        except:
            self.on_exception(force_report=True)

        self.logger.info("Autonomous mode ended")

    def _disabled(self, delay: NotifierDelay) -> None:
        """
        This function is called in disabled mode. You should not
        override this function; rather, you should override the
        :meth:`disabled_periodic` function instead.

        .. warning:: Internal API, don't override
        """
        watchdog = self.watchdog
        watchdog.reset()

        self.__nt_put_mode("disabled")
        ds_attached = None

        self._on_mode_disable_components()
        try:
            self.disabled_init()
        except:
            self.on_exception(force_report=True)
        watchdog.add_epoch("disabled_init()")

        refresh_data = wpilib.DriverStationBackend.refresh_data
        get_control_word = hal.get_control_word

        while not self.__done:
            refresh_data()
            cw = get_control_word()
            if cw.is_enabled():
                break

            if ds_attached != cw.is_ds_attached():
                ds_attached = not ds_attached
                self.__nt_put_is_ds_attached(ds_attached)

            hal.observe_user_program(cw.get_value())
            try:
                self.disabled_periodic()
            except:
                self.on_exception()
            watchdog.add_epoch("disabled_periodic()")

            self._do_periodics()
            # watchdog.disable()
            watchdog.print_if_expired()

            delay.wait()
            watchdog.reset()

    def _operator_control(self, delay: NotifierDelay) -> None:
        """
        This function is called in teleoperated mode. You should not
        override this function; rather, you should override the
        :meth:`teleop_periodic` function instead.

        .. warning:: Internal API, don't override
        """
        watchdog = self.watchdog
        watchdog.reset()

        self.__nt_put_mode("teleop")
        # don't need to update this during teleop -- presumably will switch
        # modes when ds is no longer attached
        self.__nt_put_is_ds_attached(self.__is_ds_attached())

        # initialize things
        self._on_mode_enable_components()

        try:
            self.teleop_init()
        except:
            self.on_exception(force_report=True)
        watchdog.add_epoch("teleop_init()")

        observe = hal.observe_user_program
        refresh_data = wpilib.DriverStationBackend.refresh_data
        get_control_word = hal.get_control_word

        while not self.__done:
            refresh_data()
            word = get_control_word()
            if not word.is_teleop_enabled():
                break

            observe(word.get_value())
            try:
                self.teleop_periodic()
            except:
                self.on_exception()
            watchdog.add_epoch("teleop_periodic()")

            self._enabled_periodic()
            # watchdog.disable()
            watchdog.print_if_expired()

            delay.wait()
            watchdog.reset()

    def _utility(self, delay: NotifierDelay) -> None:
        """Called when the robot is in utility mode"""
        watchdog = self.watchdog
        watchdog.reset()

        self.__nt_put_mode("utility")
        self.__nt_put_is_ds_attached(self.__is_ds_attached())

        # initialize things
        self._on_mode_enable_components()

        try:
            self.utility_init()
        except:
            self.on_exception(force_report=True)
        watchdog.add_epoch("utility_init()")

        refresh_data = wpilib.DriverStationBackend.refresh_data
        get_control_word = hal.get_control_word

        while not self.__done:
            refresh_data()
            cw = get_control_word()
            if not cw.is_utility_enabled():
                break

            hal.observe_user_program(cw.get_value())
            try:
                self.utility_periodic()
            except:
                self.on_exception()
            watchdog.add_epoch("utility_periodic()")

            self._do_periodics()
            # watchdog.disable()
            watchdog.print_if_expired()

            delay.wait()
            watchdog.reset()

    def _on_mode_enable_components(self) -> None:
        # initialize things
        for _, component in self._components:
            on_enable = getattr(component, "on_enable", None)
            if on_enable is not None:
                try:
                    on_enable()
                except:
                    self.on_exception(force_report=True)

    def _on_mode_disable_components(self) -> None:
        # deinitialize things
        for _, component in self._components:
            on_disable = getattr(component, "on_disable", None)
            if on_disable is not None:
                try:
                    on_disable()
                except:
                    self.on_exception(force_report=True)

    def _create_components(self) -> None:
        self.logger.info("Creating magic components")
        injectables = self._collect_injectables()
        components, setup_ordered_components = discover_components(
            self, self._create_component, injectables
        )

        # For each new component, perform magic injection
        for cname, component in components:
            setup_tunables(component, cname, "components")
            self._setup_vars(cname, component, injectables)
            self._setup_reset_vars(component)

        # Do it for autonomous modes too
        for mode in self._automodes.modes.values():
            mode.logger = logging.getLogger(mode.MODE_NAME)
            setup_tunables(mode, mode.MODE_NAME, "autonomous")
            self._setup_vars(mode.MODE_NAME, mode, injectables)

        # And for self too
        setup_tunables(self, "robot", None)
        self._feedbacks += collect_feedbacks(self, "robot", None)

        # Call setup functions for components
        # This is the one time we call the components out of declaration order
        # so that dependencies within them don't break
        for cname, component in setup_ordered_components:
            setup = getattr(component, "setup", None)
            if setup is not None:
                setup()

        # Grab all the feedback methods
        for cname, component in components:
            self._feedbacks += collect_feedbacks(component, cname, "components")

        # Call setup functions for autonomous modes
        for mode in self._automodes.modes.values():
            if hasattr(mode, "setup"):
                mode.setup()

        self._components = components

    def _collect_injectables(self) -> dict[str, Any]:
        return collect_injectables(self)

    def _create_component(self, name: str, ctyp: type, injectables: dict[str, Any]):
        return create_component(self, name, ctyp, injectables)

    def _setup_vars(self, cname: str, component, injectables: dict[str, Any]) -> None:
        self.logger.debug("Injecting magic variables into %s", cname)

        inject_attributes(cname, component, injectables)

    def _setup_reset_vars(self, component) -> None:
        reset_dict = collect_resets(type(component))

        if reset_dict:
            component.__dict__.update(reset_dict)
            self._reset_components.append((reset_dict, component))

    def _do_periodics(self) -> None:
        """Run periodic methods which run in every mode."""
        watchdog = self.watchdog

        for method, setter in self._feedbacks:
            try:
                value = method()
            except:
                self.on_exception()
            else:
                setter(value)

        watchdog.add_epoch("@magicbot.feedback")

        for periodic, name in self.__periodics:
            periodic()
            watchdog.add_epoch(name)

        for reset_dict, component in self._reset_components:
            component.__dict__.update(reset_dict)

    def _enabled_periodic(self) -> None:
        """Run components and all periodic methods."""
        watchdog = self.watchdog

        for name, component in self._components:
            try:
                component.execute()
            except:
                self.on_exception()
            watchdog.add_epoch(name)

        self._do_periodics()
