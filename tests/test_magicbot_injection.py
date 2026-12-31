from typing import List, Tuple, Type, TypeVar
from unittest.mock import Mock

import pytest

import magicbot
from magicbot.inject import MagicInjectError


class Injectable:
    def __init__(self, num):
        self.num = num


class DumbComponent:
    def execute(self):
        pass


class Component1:
    intvar: int
    tupvar: tuple

    injectable: Injectable

    def execute(self):
        pass


class Component2:
    tupvar: tuple

    component1: Component1

    def execute(self):
        pass


class Component3:
    intvar: int

    def __init__(
        self,
        tupvar: Tuple[int, int],
        injectable: Injectable,
        component2: Component2,
    ) -> None:
        self.tuple_ = tupvar
        self.injectable_ = injectable
        self.component_2 = component2

    def execute(self):
        pass


class SimpleBot(magicbot.MagicRobot):
    intvar = 1
    tupvar = 1, 2

    component1: Component1
    component2: Component2
    component3: Component3

    def create_objects(self):
        self.injectable = Injectable(42)


class DuplicateComponent:
    var: tuple
    injectable: Injectable

    def execute(self):
        pass


class MultilevelBot(magicbot.MagicRobot):
    dup1: DuplicateComponent
    dup1_var = 1, 2

    dup2: DuplicateComponent
    dup2_var = 3, 4

    dup3: DuplicateComponent
    dup3_var = 5, 6

    def create_objects(self):
        self.injectable = Injectable(42)


class SuperComponent:
    intvar: int

    def execute(self):
        pass


class InheritedComponent(SuperComponent):
    tupvar: tuple

    def execute(self):
        pass


class InheritBot(magicbot.MagicRobot):
    component: InheritedComponent

    def create_objects(self):
        self.intvar = 1
        self.tupvar = 1, 2


class BotBase(magicbot.MagicRobot):
    component_a: DumbComponent

    def create_objects(self):
        pass


class InheritedBot(BotBase):
    component_b: DumbComponent


class TypeHintedBot(magicbot.MagicRobot):
    some_int: int = 1
    some_float: float

    component: DumbComponent

    def create_objects(self):
        self.some_float = 0.5


class TypeHintedComponent:
    injectable: Injectable
    numbers: List[float]

    some_int: int = 1
    maybe_float: float = None
    calculated_num: float

    def __init__(self):
        self.calculated_num = 1 - self.some_int
        self.numbers = [1, 2.0, 3, 5.0]

    def execute(self):
        pass


class TypeHintsBot(magicbot.MagicRobot):
    injectable: Injectable
    injectables: List[Injectable]

    component: TypeHintedComponent

    def create_objects(self):
        self.injectable = Injectable(42)
        self.injectables = [self.injectable]


class FooableComponent(DumbComponent):
    def setup(self):
        def foo(self):
            pass

        self.foo = foo.__get__(self)


class DependentComponentB(FooableComponent):
    pass


class DependentComponentD(FooableComponent):
    def setup(self):
        super().setup()


class DependentComponentC(FooableComponent):
    d: DependentComponentD

    def setup(self):
        super().setup()
        self.d.foo()


class DependentComponentA(FooableComponent):
    b: DependentComponentB
    c: DependentComponentC

    def setup(self):
        super().setup()
        self.b.foo()
        self.c.foo()


class TopoSortBot(magicbot.MagicRobot):
    a: DependentComponentA
    b: DependentComponentB
    c: DependentComponentC
    d: DependentComponentD

    def create_objects(self) -> None:
        pass


class ExternalDependencyComponent(DumbComponent):
    setting: float

    def setup(self):
        pass


class ExternalDependencyBot(magicbot.MagicRobot):
    component: ExternalDependencyComponent

    def create_objects(self) -> None:
        self.component_setting = 2.5


def test_simple_annotation_inject():
    bot = SimpleBot()

    assert bot.component1.intvar == 1
    assert isinstance(bot.component1.injectable, Injectable)
    assert bot.component1.injectable.num == 42

    assert bot.component2.tupvar == (1, 2)
    assert bot.component2.component1 is bot.component1

    assert bot.component3.intvar == 1
    assert bot.component3.tuple_ == (1, 2)
    assert isinstance(bot.component3.injectable_, Injectable)
    assert bot.component3.injectable_.num == 42
    assert bot.component3.component_2 is bot.component2

    # Check the method hasn't been mutated
    assert str(Component3.__init__.__annotations__["return"]) == "None"


def test_multilevel_annotation_inject():
    bot = MultilevelBot()

    assert bot.dup1 is not bot.dup2
    assert bot.dup1.var == (1, 2)
    assert bot.dup2.var == (3, 4)
    assert bot.dup3.var == (5, 6)


class Controller(DumbComponent):
    def __init__(self, drive: DumbComponent):
        self.drive = drive


def test_constructor_injects_later_components_in_dependency_order():
    class Bot(magicbot.MagicRobot):
        controller: Controller
        drive: Controller
        drive_drive: DumbComponent

        def create_objects(self):
            pass

    bot = Bot()
    assert bot.controller.drive is bot.drive
    assert bot.drive.drive is bot.drive_drive
    assert [name for name, _ in bot._components] == [
        "controller",
        "drive",
        "drive_drive",
    ]


@pytest.mark.parametrize("drive_first", [False, True])
def test_constructor_preserves_existing_injections(drive_first):
    class Bot(magicbot.MagicRobot):
        controller_drive: DumbComponent

        def create_objects(self):
            pass

    class DriveFirstBot(Bot):
        drive: DumbComponent
        controller: Controller

    class ControllerFirstBot(Bot):
        controller: Controller
        drive: DumbComponent

    bot = DriveFirstBot() if drive_first else ControllerFirstBot()
    expected = bot.drive if drive_first else bot.controller_drive
    assert bot.drive is not bot.controller_drive
    assert bot.controller.drive is expected


def test_constructor_ignores_none_when_resolving_later_prefixed_component():
    class Bot(magicbot.MagicRobot):
        controller: Controller
        controller_drive: DumbComponent

        def create_objects(self):
            self.drive = None

    bot = Bot()
    assert bot.drive is None
    assert bot.controller.drive is bot.controller_drive


def test_constructor_self_dependency():
    class Bot(magicbot.MagicRobot):
        drive: Controller

        def create_objects(self):
            pass

    with pytest.raises(
        MagicInjectError,
        match="Circular component constructor dependency: drive -> drive",
    ):
        Bot()


def test_constructor_dependency_cycle():
    class Drive(DumbComponent):
        def __init__(self, controller: Controller):
            pass

    class Bot(magicbot.MagicRobot):
        controller: Controller
        drive: Drive

        def create_objects(self):
            pass

    with pytest.raises(MagicInjectError, match="controller -> drive -> controller"):
        Bot()


def test_inherited_annotation_inject():
    bot = InheritBot()

    assert bot.component.tupvar == (1, 2)
    assert bot.component.intvar == 1


def test_botinherit_annotation_inject():
    bot = InheritedBot()

    assert isinstance(bot.component_a, DumbComponent)
    assert isinstance(bot.component_b, DumbComponent)
    assert bot.component_a is not bot.component_b


def test_typehintedbot():
    bot = TypeHintedBot()

    assert isinstance(bot.component, DumbComponent)
    assert bot.some_int == 1
    assert bot.some_float == 0.5


def test_typehints_inject():
    bot = TypeHintsBot()

    assert isinstance(bot.component, TypeHintedComponent)
    assert bot.component.some_int == 1
    assert isinstance(bot.component.injectable, Injectable)
    assert bot.component.injectable.num == 42


def test_toposort_inject():
    bot = TopoSortBot()
    # The above only succeeds if the components are initialised
    # with dependencies within them being accounted for.
    # We want to check that the robot still ticks execute()
    # on each component in the order it was declared.
    assert len(bot._components) == 4
    expected_names = ["a", "b", "c", "d"]
    for (name, _), expected in zip(bot._components, expected_names):
        assert name == expected


def test_toposort_ignores_non_component_dependencies():
    bot = ExternalDependencyBot()

    assert bot.component.setting == 2.5
