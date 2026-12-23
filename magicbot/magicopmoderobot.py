import inspect
import logging
import typing
from pathlib import Path
from typing import Any

import hal
import wpilib
import wpiutil
from ntcore import NetworkTableInstance

from .inject import find_injections, get_injection_requests
from .magic_tunable import setup_tunables
from .magicrobot_base import MagicRobotBase

__all__ = ["MagicOpModeRobot"]


class MagicInjectError(ValueError):
    pass


_MODE_NAMES = {
    hal.RobotMode.AUTONOMOUS: "auto",
    hal.RobotMode.TELEOPERATED: "teleop",
    hal.RobotMode.UTILITY: "utility",
}


class MagicOpModeRobot(MagicRobotBase):
    """
    Robots that use the MagicBot framework should use this as their
    base robot class. If you use this as your base, you must
    implement the following methods:

    - :meth:`create_objects`

    MagicOpModeRobot uses OpModes to allow you
    to define multiple teleop, autonomous, and utility modes and to select one of them via
    the Driver station.

    MagicOpModeRobot will set the following NetworkTables variables
    automatically:

    - ``/robot/mode``: one of 'disabled', 'auto', 'teleop', or 'utility'
    - ``/robot/is_simulation``: True/False
    - ``/robot/is_ds_attached``: True/False

    """

    #: If True, decorated OpModes are automatically discovered, registered,
    #: and published to the Driver Station
    opmode_auto_discover = True

    def __init__(self) -> None:
        super().__init__()

        if self.opmode_auto_discover:
            self._discover_opmodes()
        self.publish_opmodes()

        nt = NetworkTableInstance.get_default().get_table("/robot")
        self.__nt_put_opmode = nt.get_entry("opmode").set_string
        self._nt_put_mode("disabled")
        self.__nt_put_opmode("")

    def _initialize_additional_state(self) -> None:
        # opmode id -> (name, class)
        self.__opmodes: dict[int, tuple[str, type, hal.RobotMode]] = {}

        # opmode lifecycle state
        self.__last_mode_id = -1
        self.__last_enabled_state = False

        self.__opmode: wpilib.OpMode | None = None
        self.__opmode_name = ""
        self.__opmode_started = False

    def simulation_init(self) -> None:
        """Robot-wide simulation initialization code should go here.

        Users should override this method for default Robot-wide simulation
        related initialization which will be called when the robot is first
        started. It will be called exactly one time after the robot class
        constructor is called only when the robot is in simulation.
        """

    def simulation_periodic(self) -> None:
        """Periodic simulation code should go here.

        This function is called in a simulated robot after user code executes.
        """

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
                "Default MagicOpModeRobot.disabled_periodic() method... Override me!"
            )
            func.firstRun = False

    def disabled_exit(self) -> None:
        """
        Code that runs once when the robot exits disabled mode may go here.

        This is called before the selected OpMode is started.
        """

    def none_periodic(self) -> None:
        """
        Periodic code for when no OpMode is selected may go here.

        This is called periodically at a regular rate while no OpMode is
        selected, including when the Driver Station is disconnected.
        """

    def driver_station_connected(self) -> None:
        """
        Code that needs to know the DS state should go here.

        Users may override this method for initialization that needs to occur
        after the DS is connected, such as needing the alliance information.
        This is called once, when the DS first connects.
        """

    def robot_periodic(self) -> None:
        """
        Periodic code for all modes should go here.

        Users must override this method to utilize it
        but it is not required.

        This function gets called last in each mode.
        You may use it for any code you need to run
        during all modes of the robot (e.g NetworkTables updates)

        WPILib's Tunables (not to be confused with Magicbot's) are updated
        by the base class each loop.
        """

    def _loop(self, word: hal.ControlWord) -> None:
        watchdog = self.watchdog

        enabled = word.is_enabled()
        ds_attached = word.is_ds_attached()
        mode_id = word.get_opmode_id() if ds_attached else 0

        mode_changed = mode_id != self.__last_mode_id
        self.__last_mode_id = mode_id

        # Opmode change
        if mode_changed and self.__opmode:
            self._end_opmode()

        # setup new opmode
        just_created_opmode = False
        if mode_changed and mode_id != 0 and self.__opmode is None:
            entry = self.__opmodes.get(mode_id)
            if entry is None:
                wpilib.report_error(f"No opmodes found for mode {mode_id}")
            else:
                opmode = self._create_opmode(*entry)
                if opmode is not None and not enabled:
                    self.__opmode_disabled_periodic(opmode)
                    just_created_opmode = True

        just_called_disabled_init = False
        if self.__last_enabled_state != enabled:
            if enabled:
                self.disabled_exit()
                watchdog.add_epoch("disabled_exit()")
            else:
                # Transitioning to disabled. Only tear down an opmode that was actually
                # running; a freshly selected opmode entering its disabled phase must
                # persist so it can be started on the next enable.
                if self.__opmode is not None:
                    self._end_opmode()
                    self.__last_mode_id = -1
                self._on_mode_disable_components()
                self.disabled_init()
                watchdog.add_epoch("disabled_init()")
            self.__last_enabled_state = enabled

        # Start the opmode if enabled and not already started. This single check
        # covers both the disabled->enabled transition and an opmode constructed
        # while the robot is already enabled.
        opmode = self.__opmode
        if enabled and opmode is not None and not self.__opmode_started:
            self._start_opmode(opmode, word.get_robot_mode())

        opmode = self.__opmode
        if opmode is not None and self.__opmode_started:
            try:
                opmode.periodic()
            except:
                self.on_exception()
            watchdog.add_epoch("opmode.periodic()")

            self._enabled_periodic()
        else:
            if not enabled:
                if not just_called_disabled_init:
                    try:
                        self.disabled_periodic()
                    except:
                        self.on_exception()
                    watchdog.add_epoch("disabled_periodic()")

                if opmode is not None and not just_created_opmode:
                    self.__opmode_disabled_periodic(opmode)

            if mode_id == 0:
                try:
                    self.none_periodic()
                except:
                    self.on_exception()
                watchdog.add_epoch("none_periodic()")

            self._do_periodics()

    def _start_opmode(self, opmode: wpilib.OpMode, robot_mode: hal.RobotMode) -> None:
        self.logger.info("Starting OpMode %s", self.__opmode_name)

        self._nt_put_mode(_MODE_NAMES.get(robot_mode, "unknown"))
        self.__nt_put_opmode(self.__opmode_name)
        self._nt_put_is_ds_attached(self._is_ds_attached())

        self.__opmode_started = True

        # initialize things
        self._on_mode_enable_components()
        self.watchdog.add_epoch("on_enable")

        try:
            opmode.start()
        except:
            self.on_exception(force_report=True)
        self.watchdog.add_epoch("opmode.start()")

    def _end_opmode(self) -> None:
        opmode = self.__opmode
        name = self.__opmode_name
        if opmode is None:
            return

        # If the opmode was started, end it
        if self.__opmode_started:
            self.logger.info("Ending OpMode %s", name)
            try:
                opmode.end()
            except:
                self.on_exception(force_report=True)
            self.watchdog.add_epoch("opmode.end()")

        # regardless of whether the opmode was started, discard it
        self.__opmode = None
        self.__opmode_name = ""
        self.__opmode_started = False
        self.__nt_put_opmode("")

        close = getattr(opmode, "close", None)
        if close is not None:
            try:
                close()
            except:
                self.on_exception(force_report=True)

    def _create_opmode(
        self, name: str, opmode_cls: type, mode: hal.RobotMode
    ) -> wpilib.OpMode | None:
        """Creates an opmode instance"""
        self.logger.info("Creating OpMode %s", name)

        injectables = self.__opmode_injectables

        try:
            # inject __init__ parameters, if the user defined __init__
            init = opmode_cls.__init__
            if inspect.isfunction(init):
                type_hints = typing.get_type_hints(init)
                type_hints.pop("return", None)
                requests = get_injection_requests(type_hints, name)
                injections = find_injections(requests, injectables, name)
            else:
                injections = {}

            opmode = opmode_cls(**injections)

            # inject class variable annotations
            opmode.logger = logging.getLogger(name)
            self._setup_vars(name, opmode, injectables)
            setup_tunables(opmode, name, "opmodes")

            setup = getattr(opmode, "setup", None)
            if setup is not None:
                setup()

            if opmode.get_callbacks():
                self.logger.warning(
                    "OpMode %s has periodic callbacks, which MagicOpModeRobot does not run",
                    name,
                )
        except:
            self.on_exception(force_report=True)
            return None
        finally:
            self.watchdog.add_epoch("opmode create")

        self.__opmode = opmode
        self.__opmode_name = name
        self.__opmode_started = False
        return opmode

    def __opmode_disabled_periodic(self, opmode: wpilib.OpMode) -> None:
        try:
            opmode.disabled_periodic()
        except:
            self.on_exception()
        self.watchdog.add_epoch("opmode.disabled_periodic()")

    def add_opmode(
        self,
        opmode_cls: type,
        mode: hal.RobotMode,
        name: str = "",
        group: str = "",
        description: str = "",
        text_color: wpiutil.Color | None = None,
        background_color: wpiutil.Color | None = None,
    ) -> None:
        """
        Adds an operating mode option. It's necessary to call
        :meth:`publish_opmodes` to make the added modes visible to the
        driver station. If you call this from :meth:`create_objects`, the
        modes are published for you.

        The OpMode is constructed each time it is selected on the driver
        station.

        The text_color and background_color parameters are optional, but
        setting only one has no effect.

        :param opmode_cls: OpMode class; must be a subclass of :class:`wpilib.OpMode`
        :param mode: robot mode
        :param name: name of the operating mode; defaults to the class name
        :param group: group of the operating mode
        :param description: description of the operating mode
        :param text_color: text color
        :param background_color: background color
        """
        if not inspect.isclass(opmode_cls) or not issubclass(opmode_cls, wpilib.OpMode):
            raise TypeError(f"{opmode_cls!r} is not a subclass of wpilib.OpMode")

        if not name:
            name = opmode_cls.__name__

        if text_color is None or background_color is None:
            opmode_id = wpilib.RobotState.add_opmode(mode, name, group, description)
        else:
            opmode_id = wpilib.RobotState.add_opmode(
                mode, name, group, description, text_color, background_color
            )

        if opmode_id == 0:
            wpilib.report_error(
                f"Error adding OpMode {opmode_cls.__name__}: duplicate name {name!r}"
            )
            return

        self.__opmodes[opmode_id] = (name, opmode_cls, mode)
        self.logger.info(
            "-> OpMode %s (%s, class: %s)", name, mode.name, opmode_cls.__name__
        )

    def remove_opmode(self, mode: hal.RobotMode, name: str) -> None:
        """
        Removes an operating mode option. It's necessary to call
        :meth:`publish_opmodes` to make the removed mode no longer visible
        to the driver station.

        :param mode: robot mode
        :param name: name of the operating mode
        """
        opmode_id = wpilib.RobotState.remove_opmode(mode, name)
        if opmode_id != 0:
            self.__opmodes.pop(opmode_id, None)

    def publish_opmodes(self) -> None:
        """Publishes the operating mode options to the driver station."""
        wpilib.RobotState.publish_opmodes()

    def clear_opmodes(self) -> None:
        """
        Clears all operating mode options and publishes an empty list to
        the driver station.
        """
        wpilib.RobotState.clear_opmodes()
        self.__opmodes.clear()

    def _discover_opmodes(self) -> None:
        """
        Registers all decorated opmodes, importing the ``opmodes`` package
        next to the robot module first. Discovery works the same way as
        :class:`wpilib.OpModeRobot`.
        """
        # TODO: Clean up when discovry func is in mostrobotpy
        from wpilib._impl import opmode as _wpi_opmode

        try:
            robot_source = Path(inspect.getfile(type(self)))
        except (TypeError, OSError):
            robot_source = None

        if robot_source is not None:
            package_dir = robot_source.parent / "opmodes"
            if package_dir.is_dir():
                robot_module = type(self).__module__
                robot_package = (
                    robot_module
                    if robot_source.name == "__init__.py"
                    else robot_module.rpartition(".")[0]
                )
                package_name = (
                    f"{robot_package}.opmodes" if robot_package else "opmodes"
                )
                modules = _wpi_opmode._scan_modules(package_dir, package_name)
                _wpi_opmode._import_candidates(modules, package_dir, package_name)

        registered = {cls for _, cls in self.__opmodes.values()}

        for cls in _wpi_opmode.decorated_opmodes():
            metadata = cls.__dict__.get("_wpilib_opmode_metadata")
            if metadata is None or cls in registered:
                continue
            registered.add(cls)
            try:
                self.add_opmode(
                    cls,
                    metadata.mode,
                    metadata.name,
                    metadata.group,
                    metadata.description,
                    metadata.text_color,
                    metadata.background_color,
                )
            except Exception as e:
                wpilib.report_error(
                    f"Could not register OpMode {cls.__module__}.{cls.__qualname__}: {e}",
                    True,
                )

    def _setup_additional_components(self, injectables: dict[str, Any]) -> None:
        self.__opmode_injectables = injectables
