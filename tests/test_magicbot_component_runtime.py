import gc
import logging
import weakref

import pytest

from magicbot import MagicRobot, feedback, tunable, will_reset_to


class Output:
    events: list
    request = will_reset_to(0)
    gain = tunable(2.0)

    def setup(self):
        self.ready = True
        self.events.append("output setup")

    def execute(self):
        self.events.append(("output", self.request))

    @feedback
    def get_request(self) -> int:
        return self.request


class Controller:
    output: Output
    events: list

    def setup(self):
        assert self.output.ready
        self.events.append("controller setup")

    def execute(self):
        self.output.request = 7
        self.events.append("controller")


class Owner:
    controller: Controller
    output: Output
    logger = logging.getLogger("runtime-test")
    _exclude_from_injection = ["logger"]

    def __init__(self):
        self.events = []

    def on_exception(self, force_report=False):
        raise


class Mode:
    output: Output
    request = will_reset_to(0)
    gain = tunable(3.0)

    def setup(self):
        assert self.output.ready

    @feedback
    def get_request(self) -> int:
        return self.request


@pytest.mark.parametrize("legacy", [True, False])
def test_setup_dependency_order_and_execution_declaration_order(legacy):
    if legacy:

        class Robot(MagicRobot):
            controller: Controller
            output: Output

            def create_objects(self):
                self.events = []

        owner = Robot()
        assert owner.events == ["output setup", "controller setup"]
        owner._enabled_periodic()
    else:
        from magicbot._component_runtime import ComponentRuntime

        owner = Owner()
        runtime = ComponentRuntime(owner)
        runtime.create_components()
        assert owner.events == ["output setup", "controller setup"]
        runtime.execute_components()
        runtime.publish_feedback()
        runtime.reset_requests()
    assert owner.events[-2:] == ["controller", ("output", 7)]
    assert owner.output.request == 0
    assert owner.output.logger.name == "output"
    assert owner.output.gain == 2.0


def test_mode_release_drops_references_and_preserves_components():
    from magicbot._component_runtime import ComponentRuntime

    owner = Owner()
    runtime = ComponentRuntime(owner)
    runtime.create_components()
    mode = Mode()
    runtime.prepare_mode(mode, "auto/Mode")
    assert mode.output is owner.output
    assert mode.gain == 3.0
    mode.request = 4
    runtime.reset_requests()
    assert mode.request == 0
    ref = weakref.ref(mode)
    runtime.release_mode(mode)
    runtime.release_mode(mode)
    del mode
    gc.collect()
    assert ref() is None
    runtime.execute_components()
    runtime.reset_requests()
    assert owner.output.request == 0


def test_failed_setup_does_not_retain_mode():
    from magicbot._component_runtime import ComponentRuntime

    class Broken(Mode):
        def setup(self):
            raise ValueError("setup failed")

    owner = Owner()
    runtime = ComponentRuntime(owner)
    runtime.create_components()
    mode = Broken()
    ref = weakref.ref(mode)
    with pytest.raises(ValueError, match="setup failed"):
        runtime.prepare_mode(mode, "broken")
    del mode
    gc.collect()
    assert ref() is None
