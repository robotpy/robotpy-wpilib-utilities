Native MagicBot opmodes
======================

``MagicOpModeRobot`` is an opt-in alternative to ``MagicRobot`` that uses
WPILib's native opmode selection and lifecycle. It requires RobotPy
2027.0.0a8.post1 or newer within this package's supported dependency range.
The existing ``MagicRobot`` API and behavior remain unchanged.

An opmode is a selectable top-level behavior: an autonomous routine, a teleop
control scheme, or a utility diagnostic. Selection does not reload Python or
reconstruct hardware. WPILib owns selection, scheduling and enable transitions.

Quick start
-----------

Create persistent hardware in ``create_objects()`` and declare shared components
on the robot. Components use the same injection, ``setup()``, ``execute()``,
``@feedback``, ``tunable`` and ``will_reset_to`` APIs as existing MagicBot robots.

.. literalinclude:: ../examples/magicbot_opmodes/robot.py
   :language: python

Place behaviors in an ``opmodes`` package beside ``robot.py``. Use WPILib's
``@autonomous``, ``@teleop`` and ``@utility`` decorators on ``MagicOpMode``
subclasses. WPILib discovers these classes; MagicBot injects the robot's shared
objects into each newly selected instance before calling its ``setup()``.

.. literalinclude:: ../examples/magicbot_opmodes/opmodes/driving.py
   :language: python

The complete ``examples/magicbot_opmodes`` project also demonstrates shared
hardware, telemetry, autonomous state machines and utility diagnostics.

Lifecycle and ordering
----------------------

Hardware and components live for the robot process. Opmode instances are created
on selection, possibly while disabled, and discarded after execution ends or
selection changes. Each new instance receives injection, telemetry/reset
registration and one ``setup()`` call. Store persistent state in shared
components, not in an opmode.

On activation, component ``on_enable()`` hooks run before opmode ``start()``.
For an enabled, successfully activated mode, each main cycle is:

#. WPILib refreshes Driver Station data and handles lifecycle transitions.
#. The robot's user ``enabled_periodic()`` hook runs.
#. The active opmode's ``periodic()`` generates component requests.
#. MagicBot executes components in robot declaration order.
#. MagicBot publishes component, robot and current-opmode feedback.
#. The robot's user ``robot_periodic()`` hook runs.
#. MagicBot resets transient requests, even if user work raises an exception.
#. WPILib runs simulation callbacks and its remaining housekeeping.

Declare controller/state-machine components before the hardware components they
command. Dependency ordering controls component ``setup()`` order, not execution
order. Requests made in the user ``robot_periodic()`` hook are too late for
component execution that cycle and are reset afterward: generate requests in the
opmode or in earlier controller components instead.

On disable or an active selection change, opmode ``end()`` runs, all components
in that activation receive ``on_disable()``, and transient requests are cleared.
``close()`` releases opmode-local resources and registrations, including when a
mode was selected but never enabled. It must tolerate that case. Do not rely on
Python destruction to release resources. On program shutdown,
``end_competition()`` only requests that WPILib stop its loop. Final cleanup runs
on the robot thread after the in-flight callback returns, not concurrently on
the thread requesting shutdown.

While disabled, the robot and selected mode's ``disabled_periodic()`` hooks can
perform non-actuating preparation. Feedback, user ``robot_periodic()`` and
request resets continue, but component ``execute()`` does not run. The same
component non-execution policy applies with no selected opmode, even if enabled.
This is software lifecycle management, not an independent hardware-disable
mechanism; components must implement appropriate shutdown in ``on_disable()``.

.. warning::

   Utility opmodes execute **all shared components**, exactly like teleop and
   autonomous. This intentionally differs from legacy ``MagicRobot`` utility
   behavior. Controller default states also execute even if the utility routine
   never engages those controllers. Design diagnostics accordingly; selective
   component activation is not provided.

State machines
--------------

Existing ``StateMachine`` components remain unchanged. Inject them into the
opmode and call ``engage()`` when needed; MagicBot's component loop calls
``execute()``. Do not call it again from the opmode. Existing engagement,
``must_finish``, default-state and transition semantics apply.

To make a state machine itself the selected behavior, use
``MagicStateMachineOpMode``:

.. literalinclude:: ../examples/magicbot_opmodes/opmodes/autonomous.py
   :language: python

This adapter advances the sequence once per cycle and stops advancing after
completion. ``done()`` finishes the sequence; it does not disable the robot or
stop the shared component loop. Ending the mode cancels the sequence. The next
run receives a fresh instance. As with ``AutonomousStateMachine``, an overridden
``done()`` must call ``super().done()``.

The adapter owns ``start()``, ``periodic()`` and ``end()``; overriding them is
rejected. Initialize mode-local state in ``setup()`` and express sequencing
through states instead. ``disabled_periodic()`` and ``close()`` remain available.

Migration
---------

There is no automatic legacy autonomous adapter or chooser bridge:

* Change the robot base from ``MagicRobot`` to ``MagicOpModeRobot``. Keep hardware
  in ``create_objects()`` and retain the shared component declarations.
* Move ``teleop_periodic()`` behavior into decorated ``MagicOpMode`` classes.
  Move behavior-specific initialization into their ``setup()`` or ``start()``.
* Move autonomous classes from ``autonomous/`` to ``opmodes/``. Replace
  ``AutonomousStateMachine`` with ``MagicStateMachineOpMode`` and replace
  ``MODE_NAME``/``DEFAULT`` selection with a WPILib decorator. Legacy
  ``on_iteration``/``on_enable`` overrides are not migration hooks for the adapter.
* Replace robot-wide ``autonomous_init()``/``teleop_init()`` assumptions with
  opmode ``start()`` or shared component ``on_enable()`` hooks. There is no
  ``use_teleop_in_autonomous`` option; share controllers explicitly.
* Use WPILib's ``disabled_start()``, ``disabled_end()`` and
  ``simulation_start()`` hook names, rather than legacy ``disabled_init()``,
  ``disabled_exit()`` or ``simulation_init()`` names. Simulation startup runs
  once through the native competition loop.
* Revisit state formerly kept on autonomous instances: setup now occurs on each
  selection, and a new run constructs a new instance.
* Account for the new utility component execution policy described above.

Explicit registration
---------------------

Automatic discovery can be disabled with
``super().__init__(auto_discover=False)`` in a robot constructor. After creating
the robot, call ``add_opmode(MyMode, RobotMode.TELEOPERATED, "My mode")`` and
``publish_opmodes()``. Only ``MagicOpMode`` subclasses (including the state-machine
adapter) are supported. Plain WPILib opmodes and raw factories are rejected.

Framework boundaries and errors
-------------------------------

Ordinary lifecycle overrides, including calls to ``super()``, cannot skip the
framework's component processing. MagicBot protects the native-to-Python hook
boundary through instance attribute dispatch. Do not override ``__getattribute__``,
``_magic_*`` members, native loop ownership, or mode allocation machinery.
Opmode custom constructors are rejected: use ``setup()`` instead.

Custom-rate opmode callbacks (``get_callbacks``/``add_periodic``) are not supported
in this initial API. They would run outside the synchronous behavior/component
sequence and need a separate activation/error policy. Robot-level native
callbacks also lie outside that sequence and should not generate transient
component requests or depend on component execution order.

Construction and setup errors are fatal initialization errors; they are not
silently retried with a different constructor signature. Mode-local registrations
are rolled back. A component-enable or mode-start failure cancels the attempted
session, calls cleanup for every attempted component (including the component
that failed partway through enabling), and resets requests. Cleanup continues
across errors in other cleanup hooks.

In development, runtime errors propagate after cleanup. With FMS attached,
``on_exception()`` reports and consumes runtime errors as in existing MagicBot.
A failed activation stays inert until the mode's lifecycle restarts; behavior
and components do not run in a partially activated session. This does not claim
to disable DS hardware outputs. Ordinary periodic errors follow the reporting
policy; they do not automatically discard the active session.

Maintainer notes
----------------

``magicbot/_opmode_compat.py`` isolates the dependency on RobotPy's private
``wpilib._impl.opmode`` discovery API. Upstream discovery bypasses Python
registration overrides, so discovered classes are validated before any selected
instance can be constructed. Construction failures are translated to a non-
``TypeError`` exception because upstream factories otherwise retry with no
arguments. Native-loop regression tests pin both assumptions to the supported
RobotPy release range.

API
---

.. autoclass:: magicbot.MagicOpModeRobot
   :members:
   :show-inheritance:

.. autoclass:: magicbot.MagicOpMode
   :members:
   :show-inheritance:

.. autoclass:: magicbot.MagicStateMachineOpMode
   :members:
   :show-inheritance:
