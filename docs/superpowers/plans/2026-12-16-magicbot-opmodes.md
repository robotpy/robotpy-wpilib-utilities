# Native MagicBot OpModes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver opt-in, injectable MagicBot opmodes and state-machine opmodes using WPILib's synchronous lifecycle, without changing existing MagicRobot behavior.

**Architecture:** MagicOpModeRobot owns a persistent component runtime and delegates lifecycle scheduling to WPILib. MagicOpMode protects framework dispatch around ordinary user hooks and initializes each selected instance through a compatible metaclass. MagicStateMachineOpMode reuses autonomous state-machine completion semantics without joining the shared component execution list.

**Tech Stack:** Python >=3.12, RobotPy/WPILib 2027.0.0a8.post1, pytest, black, existing MagicBot injection/tunable/reset helpers.

**Spec:** docs/superpowers/specs/2026-12-16-magicbot-opmodes-design.md (approved)

## Global Constraints

- Keep existing MagicRobot API and behavior unchanged; users explicitly migrate.
- Do not discover or adapt legacy autonomous/ classes automatically and do not introduce a chooser bridge.
- Utility opmodes execute all shared components, just like autonomous and teleop.
- Hardware and robot-declared components persist; selected opmode instances are fresh.
- Only MagicOpMode-derived selectable behaviors are supported.
- No WPILib modifications, monkeypatches, replacement discovery scanner, or second main scheduling loop.
- Existing dependency metadata already requires wpilib>=2027.0.0a8.post1,<2027.0.0b1; retain that bound.
- Format all Python changes with black; run tests/run_tests.py.
- Work on magicbot-opmodes-native; leave the user's untracked AGENTS.md untouched.

## Review Focus

- A constructor or setup raising TypeError must execute once, not trigger upstream's argumentless fallback (Task 1).
- User overrides and super() calls must not bypass or duplicate internal lifecycle dispatch (Tasks 1 and 3).
- A partially enabled component must be cleaned up even when a previous cleanup callback throws (Task 3).
- Closing a selected-but-never-enabled mode must release bound feedback/reset references without disabling an unrelated session (Tasks 2 and 3).
- Decorated plain WPILib modes and raw factories must not silently bypass the supported-mode boundary (Task 3).

## File structure

- New magicbot/magicopmode.py: protected mode construction/dispatch, public behavior base, state-machine adapter.
- New magicbot/magicopmoderobot.py: native robot integration, active-session tracking, protected robot hooks.
- New magicbot/_opmode_compat.py: isolated dependency on upstream discovery and registry inspection.
- New magicbot/_component_runtime.py: reusable construction/injection and per-object registration helpers.
- Modify magicbot/magicrobot.py only for a behavior-preserving extraction of shared component mechanics, not its lifecycle.
- Modify magicbot/__init__.py: exports.
- New tests/test_magicbot_opmodes.py and tests/test_magicbot_component_runtime.py; extend existing injection tests for legacy extraction coverage.
- New docs/magicbot_opmodes.rst; modify docs/index.rst and docs/api.rst to expose it.
- New examples/magicbot_opmodes/robot.py, components/drivetrain.py, opmodes/driving.py, opmodes/autonomous.py, opmodes/diagnostics.py, with package __init__.py files.

## Binding approach established by reconnaissance

Installed upstream discovery registers directly through the native base, bypassing Python registration overrides. Its factory catches any TypeError and retries construction without the robot argument. Native trampolines use Python instance attribute lookup for lifecycle hooks. Focused scouting probes established that protected __getattribute__ dispatch and a metaclass derived from type(wpilib.OpMode) work with the native loop; commit regression tests before relying on these findings.

Do not generate subclasses of decorated mode classes: upstream rejects decorated classes that have subclasses. Public user hooks are ordinary Python methods. Protected dispatch calls class-resolved user hooks, allowing normal super() chains without recursing through instance dispatch. Reserve __getattribute__, framework dispatch methods, native loop ownership and mode allocation machinery. Users initialize modes in setup(), not custom constructors. For this initial API, reject custom get_callbacks()/add_periodic mode scheduling rather than letting it bypass failed-activation gating; document this limitation.

### Task 1: Prove and implement protected mode construction/dispatch

**Files:** Create magicbot/magicopmode.py and tests/test_magicbot_opmodes.py.

**Interfaces:** Public MagicOpMode inherits wpilib.OpMode and exposes setup(), start(), periodic(), disabled_periodic(), end(), close(). Internal _MagicOpModeMeta wraps construction; private _MagicOpModeInitializationError derives from RuntimeError. Robot ownership is passed positionally by upstream. Private dispatch delegates initialization/activation/iteration/teardown to the robot methods defined in Task 3.

- [ ] Write a fixture isolating HAL, DS selection/options, decorated registry, and robot lifetime; reuse tests/conftest.py timing fixtures. Use DriverStationSim plus native _loop_func(), explicitly setting robot mode and opmode ID.
- [ ] Add tests test_native_hooks_cannot_bypass_dispatch, test_user_super_hooks_run_once, and test_constructor_typeerror_not_retried. Assert ordered framework/user events and an initialization-call count of exactly one, using a minimal native robot owner stub.
- [ ] Run `python -m pytest tests/test_magicbot_opmodes.py -q`; confirm tests fail because the new base/dispatch is absent.
- [ ] Implement metaclass interception and reserved instance dispatch. Validate the construction contract before executing user initialization. Initialize native OpMode once, attach ownership, then call robot preparation. Convert initialization TypeError into the dedicated RuntimeError subclass with its cause, rolling back registrations on setup failure. Reject custom constructors/allocation and mode custom-rate scheduling with actionable errors.
- [ ] Repeat focused tests; require all passing, including the actual native factory retry test rather than a manually constructed mode alone.
- [ ] Format changed Python files with black and commit `feat: add protected MagicBot opmode lifecycle hooks`.

### Task 2: Extract reusable component and per-mode bookkeeping

**Files:** Create magicbot/_component_runtime.py and tests/test_magicbot_component_runtime.py; modify magicbot/magicrobot.py and tests/test_magicbot_injection.py.

**Interfaces:** ComponentRuntime(owner) exposes components (ordered name/object pairs), create_components() -> None, prepare_mode(mode, name: str) -> None, release_mode(mode) -> None, execute_components() -> None, publish_feedback() -> None, reset_requests() -> None. It uses the owner's exception-reporting policy. Persistent and mode-local registration collections are distinct. Legacy initialization keeps its existing autonomous handling around extracted shared helpers rather than instantiating a native opmode runtime.

- [ ] Add regression tests for existing constructor/attribute injection, setup dependency ordering versus declaration execution ordering, autonomous setup ordering, logger/tunable naming, feedback and resets.
- [ ] Add runtime tests for separate persistent/mode registrations, setup failure rollback, repeated release, transient resets, and weak-reference collection after closing a never-started mode. Assert persistent objects and registrations remain intact.
- [ ] Run `python -m pytest tests/test_magicbot_component_runtime.py tests/test_magicbot_injection.py -q`; confirm new runtime tests fail before implementation.
- [ ] Extract the smallest shared helpers from current component mechanics. Preserve legacy autonomous initialization, robot callbacks, watchdog epochs and simulation ownership. Runtime preparation injects dependencies and configures telemetry/reset bookkeeping before setup, once per mode instance; release removes every bound method/reference for that mode. Use stable metadata-derived per-mode names.
- [ ] Run focused tests and `python -m pytest tests -q`; require no legacy regressions.
- [ ] Format changed Python files and commit `refactor: share MagicBot component initialization and bookkeeping`.

### Task 3: Integrate native robot discovery, session lifecycle and execution

**Files:** Create magicbot/magicopmoderobot.py and magicbot/_opmode_compat.py; modify magicbot/magicopmode.py, magicbot/__init__.py, tests/test_magicbot_opmodes.py.

**Interfaces:** Public MagicOpModeRobot inherits wpilib.opmodes.OpModeRobot, accepts auto_discover: bool = True, and exposes create_objects() plus normal WPILib robot hooks. Preserve explicit add_opmode class registration. Private methods _prepare_mode(mode) -> None, _start_mode(mode) -> None, _periodic_mode(mode) -> None, _end_mode(mode) -> None, _close_mode(mode) -> None implement Task 1's owner protocol. _opmode_compat.discover_and_register(robot) -> None calls upstream discovery then validates registered decorated classes; clear options and raise on unsupported types. Raw add_opmode_factory is reserved/rejected as a public shortcut in this release.

- [ ] Add tests for automatic discovery of all three decorator types, explicit registration, rejection of plain WPILib modes/raw factories, and absence of legacy autonomous discovery.
- [ ] Add native-loop event tests with a mode that requests a component output. Assert `mode.periodic < component.execute < feedback/user robot_periodic < reset`, with component enable before mode start. Check utility uses exactly the same component path.
- [ ] Add tests for disabled/no-selection non-execution, direct reselection, close-before-start, fresh instances after disabling, persistent hardware, and simulation hooks exactly once. User robot_periodic overrides and super() calls must retain runtime execution.
- [ ] Add activation-failure tests for component enable and mode start. Track attempted enables before invocation, unwind each exactly once, continue cleanup when another cleanup fails, clear requests, and prevent later component execution. Test development propagation and field-consumed inert sessions. Test fatal setup/constructor errors separately from consumed runtime failures.
- [ ] Run `python -m pytest tests/test_magicbot_opmodes.py -q` and record expected failures before implementation.
- [ ] Initialize WPILib with discovery disabled, create persistent runtime/hardware/components, then discover. Implement protected robot_periodic dispatch and transactional session tracking; let WPILib own all scheduling and simulation. End/close are idempotent for component teardown. Reset in finally blocks, including errors that prevent native post-periodic dispatch. Mirror existing MagicBot development/FMS exception policy and robot telemetry without copying its old loop.
- [ ] Run focused and legacy tests; verify no lifecycle listener is being used as a pre-start hook and no duplicate component execution occurs.
- [ ] Format changed Python files and commit `feat: integrate native MagicOpModeRobot scheduling and lifecycle`.

### Task 4: Add run-once state-machine opmodes

**Files:** Modify magicbot/magicopmode.py, magicbot/__init__.py, tests/test_magicbot_opmodes.py.

**Interfaces:** Public MagicStateMachineOpMode combines MagicOpMode behavior with existing AutonomousStateMachine sequencing. Users supply @state/@timed_state methods; adapter owns start/periodic/end semantics. Ordinary StateMachine components remain unmodified.

- [ ] Add tests for a timed multi-state sequence, next_state and initial_call semantics, explicit done(), natural timed completion without restart, disabled cancellation and fresh restart. Assert a completed sequence does not disable the component session.
- [ ] Add a shared StateMachine controller test: mode engages it, controller executes once before hardware, requests are reset afterward. Verify default-state behavior and cancellation; mode adapter is never a component.
- [ ] Run focused tests to confirm failures for missing adapter.
- [ ] Implement native allocation plus exactly one StateMachine._build_states() call, avoiding StateMachine.__new__'s incompatible constructor signature. Bind tunables before setup. Adapt AutonomousStateMachine.on_enable/on_iteration/done internally; never repeatedly engage a completed routine. Ensure user setup and inherited hooks remain usable and any unsupported override is rejected clearly.
- [ ] Run `python -m pytest tests/test_magicbot_opmodes.py tests/test_magicbot_sm.py -q`; require passing allocation, timing, completion and cancellation tests.
- [ ] Format changed Python files and commit `feat: add state-machine opmodes`.

### Task 5: Document, demonstrate and verify the complete integration

**Files:** Create docs/magicbot_opmodes.rst and examples/magicbot_opmodes files listed above; modify docs/index.rst, docs/api.rst and tests/test_magicbot_opmodes.py if final coverage gaps appear.

**Interfaces:** Example imports the three public classes from magicbot and WPILib decorators from wpilib.opmodes. It exercises competition/demo teleop, a timed autonomous sequence and a utility diagnostic with shared components. Example must run under the existing builtin RobotPy test and both type checkers.

- [ ] Write example with injectable hardware/component classes, declaration ordering, reset-based safe idle requests and component shutdown. Use the installed 2027 API names, not earlier illustrative snippets. Add no legacy autonomous/ package.
- [ ] Document migration from MagicRobot and AutonomousStateMachine: explicit decorators/new bases, fresh instances, setup per instance, persistent components, utility execution/default states, disabled/no-mode policy, error behavior, reserved hooks/constructors/custom callbacks, same-cycle order and supported dependency version. Document private discovery compatibility boundary for maintainers.
- [ ] Run `python -m robotpy test --builtin`, `mypy --check-untyped-defs .`, and `pyrefly check --search-path=. --preset=default .` inside examples/magicbot_opmodes. Resolve failures without weakening lifecycle assertions.
- [ ] Run `python tests/run_tests.py` from repository root; require pytest, all example simulations and both type checkers to succeed. Run black on all changed Python files, then `python -m black --check` on those same files and `git diff --check`.
- [ ] Request a whole-branch review focusing on native callback dispatch, rollback, exception paths, object retention and unchanged legacy behavior; fix findings and rerun affected checks.
- [ ] Commit `docs: demonstrate native MagicBot opmode migration`, then report branch, commits, exact verification results and any remaining limitations. Do not merge or delete the branch without user direction.
