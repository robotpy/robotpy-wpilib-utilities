# Native MagicBot opmodes

## Intent and scope

Add an opt-in MagicBot framework based on RobotPy's OpModeRobot lifecycle (2027.0.0a8.post1 or newer). Preserve the existing MagicRobot API and behavior. Users explicitly migrate: do not discover or adapt legacy autonomous/ classes automatically and do not introduce a chooser bridge.

Public additions:

- MagicOpModeRobot: persistent hardware and component ownership, dependency injection, execution, feedback, reset and exception handling.
- MagicOpMode: WPILib-compatible behavior base, usable with wpilib.opmodes autonomous/teleop/utility decorators.
- MagicStateMachineOpMode: run-once state-machine behavior base retaining the state/timed_state API and AutonomousStateMachine completion semantics.

Include tests, documentation, migration instructions, and an example containing teleop variants and a state-machine autonomous routine. No WPILib changes are required.

## Ownership and initialization

Hardware is created once in the robot's create_objects(). Robot-declared components are constructed and injected once; their setup order follows dependencies while execution retains declaration order. Existing StateMachine components remain usable unchanged.

Disable automatic WPILib discovery until hardware and components are ready, then use WPILib discovery/registration rather than maintaining an alternative scanner. New opmode instances receive shared dependencies, logger, tunables, feedback and transient-reset registration before setup(). setup() runs once per instance, not once per robot process. Preserve WPILib's start/periodic/end/close and disabled_periodic hooks.

Internal lifecycle dispatch must not be bypassable by ordinary user hook overrides. The implementer should select a wrapper/composition mechanism after inspecting Python binding dispatch; document reserved framework hooks if needed. Avoid inheriting from both robot bases or initializing hardware twice.

Shared robot/component state persists across selections. Opmode-local state does not. Unregister per-instance feedback/reset references on close so discarded modes are not retained. Use stable per-mode telemetry names rather than accumulating per-instance paths.

## Execution and lifecycle

Use WPILib's synchronous sequence: enabled_periodic, opmode periodic, robot_periodic. The latter runs unconditionally and is the framework's post-behavior integration point. Framework dispatch delegates to user hooks without losing component execution.

On activation, call component on_enable before the mode's start. On every enabled cycle with an active mode, execute behavior, then components in declaration order, feedback/user robot-periodic work, and transient resets. A shared state-machine component is executed only by the component loop; a state-machine opmode only by its adapter. Users declare controllers before the hardware components whose requests they produce.

On end, cancel the mode, call component on_disable exactly once for the activated component session, and clear transient requests. Cover direct selection transitions as well as disable transitions; teardown does not rely solely on disabled_start. Construction/selection while disabled must not enable components. Closing a never-started mode must still release mode-local registrations without pretending it had an enabled session.

Disabled and no-opmode cycles run disabled-safe feedback/user periodic work and resets, but not component execute(). Enabled-with-no-opmode follows the same idle execution policy; exiting a previously active mode performs its normal cleanup. Simulation hooks run once through WPILib, not through a second MagicBot simulation loop.

Approved choice: utility opmodes in this new opt-in API execute the shared component loop just like autonomous and teleop. This intentionally differs from legacy MagicRobot utility behavior and must be clearly documented. Diagnostic routines must not assume that unused components or StateMachine default states are dormant. Selective component activation is out of scope.

Preserve MagicBot's development-versus-field exception reporting policy where practical. Cleanup and resets must remain reliable when user callbacks fail. Never fabricate successful activation after failed initialization; tests should exercise failure paths and identify any WPILib lifecycle constraints.

## State-machine behavior

MagicStateMachineOpMode exposes the existing decorators and timing/transition methods. Starting initializes run-once autonomous execution; periodic advances it once and stops advancing after completion. done() ends the sequence, not robot enable or the shared component loop. Ending cancels pending engagement. Re-enabling creates a fresh instance. Do not repeatedly engage a completed routine, and do not register the mode itself as a shared component.

Existing AutonomousStateMachine subclasses require explicit migration to the new base and WPILib decorators. No legacy on_iteration/MODE_NAME discovery compatibility is promised.

## Compatibility and implementation choices

Reuse existing injection, tunable, feedback and reset helpers. Prefer a small shared component-runtime extraction if needed rather than duplicating large sections of MagicRobot; any extraction must be backed by legacy regression tests and preserve existing behavior. Do not reuse its AutonomousModeSelector or bespoke robot loop.

Review dependency metadata against the required RobotPy release. Keep existing project conventions and format all Python changes with black.

## Verification

Use real RobotPy simulation/lifecycle coverage where possible, not only manually invoked hooks. Test:

- Discovery of all three decorator types and explicit registration.
- Injection and setup order, persistent components versus fresh modes.
- Same-cycle behavior/controller/hardware execution followed by feedback/reset.
- Enable, disable, reselection, never-enabled close and no-selection states.
- Cleanup of per-mode registrations and exceptions during lifecycle methods.
- Utility execution policy and disabled non-execution.
- Ordinary StateMachine components, run-once state-machine modes, completion, cancellation and restart.
- User overrides cannot skip framework dispatch; simulation callbacks are not duplicated.
- Existing suite remains passing using tests/run_tests.py; black and diff checks.

## Approval points

The established decisions are opt-in APIs, upstream lifecycle ownership, persistent shared components, fresh injected modes, state-machine support, explicit user migration, and executing all shared components in utility modes. The user approved this design and the implementation plan, choosing native execution on the feature branch without a worktree.

Recommended boundaries for the initial release: only MagicOpMode-derived classes are supported as selectable behaviors; reject plain WPILib modes clearly rather than silently omitting injection or component lifecycle. Construction/setup failures are fatal initialization errors, not automatic retries. Component-enable or mode-start failures unwind the attempted activation (including cleanup of a component whose enable hook partially ran), clear transient requests, and must not proceed to periodic execution. In development, propagate the error after cleanup; where the existing field error policy consumes it, keep that activation inert until a subsequent lifecycle restart. Do not claim this software cleanup disables DS hardware outputs.

Before implementing discovery integration, prove the binding dispatch with focused tests: upstream automatic registration bypasses Python registration overrides and start listeners run after mode start. Do not rely on either for pre-start component activation. Use protected dispatch in MagicOpMode or a factory adapter that actually intercepts construction, and ensure a TypeError raised by user initialization cannot trigger upstream's fallback construction a second time. If that cannot be achieved with the installed WPILib interfaces without recreating discovery, stop and report the upstream gap.
