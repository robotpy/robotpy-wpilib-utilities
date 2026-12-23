import importlib
import inspect
import logging
import os
from collections.abc import Sequence
from glob import glob
from typing import Any

import hal
import wpilib

logger = logging.getLogger("autonomous")


class AutonomousModeSelector:
    """
    This object loads all modules in a specified python package, and tries
    to automatically discover autonomous modes from them. Each autonomous
    mode is published to the Driver Station as an autonomous OpMode.
    This provides a way to use OpModes for autonomous without switching to OpModeRobot.

    Autonomous mode classes must implement the following functions:

    - ``on_enable`` - Called when autonomous mode is initially enabled
    - ``on_disable`` - Called when autonomous mode is no longer active
    - ``on_iteration`` - Called for each iteration of the autonomous control loop

    Your autonomous mode class may have the following attributes:

    - ``MODE_NAME`` - The name of the autonomous mode to display to users (required)
    - ``DISABLED`` - If True, don't allow this mode to be selected

    Here is an example of using ``AutonomousModeSelector`` in ``TimedRobot``:

    .. code-block:: python

        class MyRobot(wpilib.TimedRobot):
            def __init__(self):
                super().__init__()
                self.automodes = AutonomousModeSelector('autonomous')

            def autonomous_init(self):
                self.automodes.start()

            def autonomous_periodic(self):
                self.automodes.periodic()

            def autonomous_exit(self):
                self.automodes.disable()

    If you use AutonomousModeSelector, you may also be interested in
    the autonomous state machine helper (:class:`.StatefulAutonomous`).

    .. note::

       For your autonomous mode's ``on_disable`` method to be called,
       you must call :meth:`disable`.

       It is okay to not call :meth:`disable` if you do not need ``on_disable``.
    """

    def __init__(self, autonomous_pkgname, *args, **kwargs):
        """
        :param autonomous_pkgname: Module to load autonomous modes from
        :param args: Args to pass to created autonomous modes
        :param kwargs: Keyword args to pass to created autonomous modes
        """

        self.modes = {}
        self.active_mode = None

        logger.info("Begin initializing autonomous mode switcher")

        # load all modules in specified module
        modules = []

        try:
            autonomous_pkg = importlib.import_module(autonomous_pkgname)
        except ImportError as e:
            if e.name not in [autonomous_pkgname, autonomous_pkgname.split(".")[0]]:
                raise

            # Don't kill the robot because they didn't create an autonomous package
            logger.warning("Cannot load the '%s' package", autonomous_pkgname)
        else:
            pkgdirs = []
            pkgfile: str | None = getattr(autonomous_pkg, "__file__", None)
            if pkgfile:
                pkgdirs = [os.path.dirname(os.path.abspath(pkgfile))]
            else:
                # implicit packages have no __file__, just __path__
                pkgpath: Sequence[str] | None = getattr(
                    autonomous_pkg, "__path__", None
                )
                if pkgpath:
                    pkgdirs = list(set(pkgpath))

            if pkgdirs:
                for pkgdir in pkgdirs:
                    modules.extend(glob(os.path.join(pkgdir, "*.py")))

        for module_filename in modules:
            module = None
            module_name = os.path.basename(module_filename[:-3])

            if module_name in ["__init__"]:
                continue

            try:
                module = importlib.import_module("." + module_name, autonomous_pkgname)
            except:
                if not wpilib.RobotState.is_fms_attached():
                    raise

            #
            # Find autonomous mode classes in the modules that are present
            # -> note that we actually create the instance of the objects here,
            #    so that way we find out about any errors *before* we get out
            #    on the field..

            for name, obj in inspect.getmembers(module, inspect.isclass):
                mode_name = getattr(obj, "MODE_NAME", None)
                if mode_name is not None:
                    # don't allow the driver to select this mode
                    if getattr(obj, "DISABLED", False):
                        logger.warning(
                            "autonomous mode %s is marked as disabled", obj.MODE_NAME
                        )
                        continue

                    try:
                        instance = obj(*args, **kwargs)
                    except:
                        if not wpilib.RobotState.is_fms_attached():
                            raise
                        else:
                            continue

                    if mode_name in self.modes:
                        if not wpilib.RobotState.is_fms_attached():
                            raise RuntimeError(
                                f"Duplicate name {mode_name} in {module_filename}"
                            )

                        logger.error(
                            "Duplicate name %s specified by object type %s in module %s",
                            mode_name,
                            name,
                            module_filename,
                        )
                        self.modes[name + "_" + module_filename] = instance
                    else:
                        self.modes[instance.MODE_NAME] = instance

        # now that we have a bunch of valid autonomous mode objects, let
        # the user select one using the Driver Station's OpModes selector.

        self.opmodes: dict[int, Any] = {}

        logger.info("Loaded autonomous modes:")
        for k, v in sorted(self.modes.items()):
            if getattr(v, "DEFAULT", False):
                logger.warning(
                    "Autonomous mode '%s' marked DEFAULT which is deprecated", k
                )

            opmode_id = wpilib.RobotState.add_opmode(hal.RobotMode.AUTONOMOUS, k)
            logger.info(" -> %s", k)
            self.opmodes[opmode_id] = v

        if len(self.modes) == 0:
            logger.warning("-- no autonomous modes were loaded!")

        # must publish after setting up objects
        wpilib.RobotState.publish_opmodes()

        logger.info("Autonomous switcher initialized")

    def start(self) -> None:
        """Start autonomous mode.

        This initialises the selected autonomous mode.
        Call this from your ``autonomous_init`` method.

        .. versionadded:: 2020.1.5
        """
        self.timer = wpilib.Timer()
        self.timer.start()

        self._on_autonomous_enable()

    def periodic(self) -> None:
        """Execute one control loop iteration of the active autonomous mode.

        Call this from your ``autonomous_periodic`` method.

        .. versionadded:: 2020.1.5
        """
        self._on_iteration(self.timer.get())

    def disable(self) -> None:
        """Disables the active autonomous mode.

        You can call this from your ``autonomous_exit`` method
        to call your autonomous mode's ``on_disable`` method.

        .. versionadded:: 2020.1.5
        """
        if self.active_mode is not None:
            logger.info("Disabling '%s'", self.active_mode.MODE_NAME)
            self.active_mode.on_disable()

        self.active_mode = None

    #
    #   Internal methods used to implement autonomous mode switching, and
    #   are called automatically
    #

    def _on_autonomous_enable(self) -> None:
        """Selects the active autonomous mode and enables it"""

        opmode_id = wpilib.RobotState.get_opmode_id()
        if opmode_id != 0:
            self.active_mode = self.opmodes.get(opmode_id)
        else:
            self.active_mode = None

        if self.active_mode is not None:
            logger.info("Enabling '%s'", self.active_mode.MODE_NAME)
            self.active_mode.on_enable()
        else:
            logger.warning(
                "No autonomous modes were selected, not enabling autonomous mode"
            )

    def _on_iteration(self, time_elapsed: float) -> None:
        """Run the code for the current autonomous mode"""
        if self.active_mode is not None:
            self.active_mode.on_iteration(time_elapsed)

    def _on_exception(self, force_report: bool = False):
        if not wpilib.RobotState.is_fms_attached():
            raise
