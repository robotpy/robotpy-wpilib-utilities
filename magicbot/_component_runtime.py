"""Shared component mechanics; robot scheduling belongs to each robot base."""

import inspect
import logging
import sys
import types
import typing

import toposort

from .inject import find_injections, get_injection_requests
from .magic_reset import collect_resets
from .magic_tunable import collect_feedbacks, setup_tunables, tunable


def collect_injectables(owner):
    injectables = {}
    for name in dir(owner):
        if (
            name.startswith("_")
            or name in owner._exclude_from_injection
            or isinstance(getattr(type(owner), name, None), (property, tunable))
        ):
            continue
        value = getattr(owner, name)
        if not inspect.ismethod(value):
            injectables[name] = value
    return injectables


def create_component(owner, name, ctyp, injectables):
    hints = typing.get_type_hints(ctyp.__init__)
    result_type = hints.pop("return", type(None))
    assert result_type is type(
        None
    ), f"{ctyp!r} __init__ had an unexpected non-None return type hint"
    requests = get_injection_requests(hints, name)
    component = ctyp(**find_injections(requests, injectables, name))
    setattr(owner, name, component)
    if not callable(getattr(component, "execute", None)):
        raise ValueError(
            f"Component {name} ({component!r}) must have a method named 'execute'"
        )
    component.logger = logging.getLogger(name)
    owner.logger.info("-> %s (class: %s)", name, ctyp.__name__)
    return component


def discover_components(owner, factory, injectables):
    # pybind11 base annotations refer to this synthetic module.
    sys.modules["pybind11_builtins"] = types.SimpleNamespace()
    components = []
    for name, ctyp in typing.get_type_hints(type(owner)).items():
        if name.startswith("_") or hasattr(owner, name):
            continue
        if not isinstance(ctyp, type):
            raise TypeError(
                f"{type(owner).__name__} has a non-type annotation on {name} "
                f"({ctyp!r}); lone non-injection variable annotations are disallowed, "
                "did you want to assign a static variable?"
            )
        component = factory(name, ctyp, injectables)
        components.append((name, component))
        injectables[name] = component

    names = {id(component): name for name, component in components}
    dag = {}
    for name, component in components:
        deps = []
        if getattr(component, "setup", None) is not None:
            requests = get_injection_requests(
                typing.get_type_hints(type(component)), name, component
            )
            for request in requests:
                value = injectables.get(request)
                if value is None:
                    value = injectables.get(f"{name}_{request}")
                dependency = names.get(id(value))
                if dependency is not None:
                    deps.append(dependency)
        dag[name] = deps
    ordered = [(name, injectables[name]) for name in toposort.toposort_flatten(dag)]
    return components, ordered


def inject_attributes(name, obj, injectables):
    requests = get_injection_requests(typing.get_type_hints(type(obj)), name, obj)
    obj.__dict__.update(find_injections(requests, injectables, name))


class ComponentRuntime:
    """Persistent components plus removable, per-opmode bookkeeping."""

    def __init__(self, owner):
        self.owner = owner
        self.components = []
        self._feedbacks = []
        self._resets = []
        self._modes = {}
        self.injectables = {}

    def create_components(self):
        owner = self.owner
        self.injectables = collect_injectables(owner)
        self.components, ordered = discover_components(
            owner,
            lambda name, ctyp, values: create_component(owner, name, ctyp, values),
            self.injectables,
        )
        for name, component in self.components:
            setup_tunables(component, name, "components")
            inject_attributes(name, component, self.injectables)
            resets = collect_resets(type(component))
            component.__dict__.update(resets)
            self._resets.append((component, resets))
        setup_tunables(owner, "robot", None)
        self._feedbacks.extend(collect_feedbacks(owner, "robot", None))
        for _, component in ordered:
            setup = getattr(component, "setup", None)
            if setup is not None:
                setup()
        for name, component in self.components:
            self._feedbacks.extend(collect_feedbacks(component, name, "components"))

    def prepare_mode(self, mode, name: str) -> None:
        try:
            mode.logger = logging.getLogger(name)
            setup_tunables(mode, name, "opmodes")
            inject_attributes(name, mode, self.injectables)
            resets = collect_resets(type(mode))
            mode.__dict__.update(resets)
            feedbacks = collect_feedbacks(mode, name, "opmodes")
            self._modes[id(mode)] = (mode, resets, feedbacks)
            mode.setup()
        except BaseException:
            self.release_mode(mode)
            raise

    def release_mode(self, mode) -> None:
        self._modes.pop(id(mode), None)

    def execute_components(self) -> None:
        for _, component in self.components:
            try:
                component.execute()
            except Exception:
                self.owner.on_exception()

    def publish_feedback(self) -> None:
        feedbacks = list(self._feedbacks)
        for _, _, mode_feedbacks in self._modes.values():
            feedbacks.extend(mode_feedbacks)
        for method, setter in feedbacks:
            try:
                setter(method())
            except Exception:
                self.owner.on_exception()

    def reset_requests(self) -> None:
        for component, resets in self._resets:
            component.__dict__.update(resets)
        for mode, resets, _ in self._modes.values():
            mode.__dict__.update(resets)
