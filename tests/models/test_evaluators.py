import pytest

from semente.backends.base import AgentInput
from semente.models import (
    ComplexityEvaluator,
    FixedEvaluator,
    HeuristicEvaluator,
    RoutingContext,
    available_evaluators,
    complexity_evaluator,
    get_evaluator,
    register_evaluator,
)
from semente.models import routing
from semente.tools.types import Input


def ctx(text="", *, files=0, geo=False, images=0, audio=0):
    return RoutingContext(
        text=text, images=images, audio=audio, files=files, has_geo=geo,
        session_state={}, user_id=None, input=AgentInput(text=text),
    )


@pytest.fixture(autouse=True)
def _restore_evaluators():
    saved = dict(routing._evaluators)
    yield
    routing._evaluators.clear()
    routing._evaluators.update(saved)


def test_empty_and_simple_text_go_primary():
    e = HeuristicEvaluator()
    assert e.evaluate(ctx("")) == "primary"
    assert e.evaluate(ctx("oi, tudo bem?")) == "primary"


def test_length_boundary():
    e = HeuristicEvaluator(min_chars=10)
    assert e.evaluate(ctx("x" * 9)) == "primary"
    assert e.evaluate(ctx("x" * 10)) == "heavy"


def test_keyword_accents_and_case():
    e = HeuristicEvaluator()
    assert e.evaluate(ctx("Faça uma ANÁLISE do solo")) == "heavy"
    assert e.evaluate(ctx("Compare these two")) == "heavy"
    assert e.evaluate(ctx("explique POR QUE")) == "heavy"


def test_empty_keywords_disable_keyword_rule():
    e = HeuristicEvaluator(keywords=[])
    assert e.evaluate(ctx("analise isto")) == "primary"


def test_replace_and_extend_keywords():
    assert HeuristicEvaluator(keywords=["zeta"]).evaluate(ctx("analise zeta")) == "heavy"
    assert HeuristicEvaluator(keywords=["zeta"]).evaluate(ctx("analise")) == "primary"
    e = HeuristicEvaluator(extra_keywords=["Zoneamento"])
    assert e.evaluate(ctx("quero um zoneamento")) == "heavy"
    assert e.evaluate(ctx("compare")) == "heavy"  # defaults still apply


def test_files_and_geo():
    e = HeuristicEvaluator()
    assert e.evaluate(ctx("oi", files=1)) == "heavy"
    assert e.evaluate(ctx("oi", geo=True)) == "heavy"
    off = HeuristicEvaluator(heavy_on_files=False, heavy_on_geo=False)
    assert off.evaluate(ctx("oi", files=2, geo=True)) == "primary"


def test_custom_route_name_and_routes_attr():
    e = HeuristicEvaluator(route="deep")
    assert e.routes == ("deep",)
    assert e.evaluate(ctx("compare")) == "deep"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"route": "primary"},
        {"route": "Heavy"},
        {"route": ""},
        {"min_chars": 0},
        {"min_chars": -3},
        {"min_chars": True},
        {"min_chars": "9"},
    ],
)
def test_invalid_ctor_args(kwargs):
    with pytest.raises(ValueError):
        HeuristicEvaluator(**kwargs)


def test_fixed_evaluator():
    assert FixedEvaluator().evaluate(ctx("x")) == "primary"
    assert FixedEvaluator().routes == ()
    f = FixedEvaluator("heavy")
    assert f.evaluate(ctx("x")) == "heavy" and f.routes == ("heavy",)


def test_decorator_registers_and_builds():
    @complexity_evaluator("short_is_heavy")
    class Mine(ComplexityEvaluator):
        routes = ("heavy",)

        def __init__(self, limit=5):
            self.limit = limit

        def evaluate(self, c):
            return "heavy" if len(c.text) < self.limit else "primary"

    assert "short_is_heavy" in available_evaluators()
    e = get_evaluator("short_is_heavy", limit=3)
    assert isinstance(e, Mine) and e.evaluate(ctx("ab")) == "heavy"


def test_builtins_registered():
    assert {"heuristic", "fixed"} <= set(available_evaluators())
    assert isinstance(get_evaluator("heuristic", min_chars=7), HeuristicEvaluator)


def test_unknown_evaluator_lists_available():
    with pytest.raises(ValueError, match="unknown complexity evaluator 'nope'.*heuristic"):
        get_evaluator("nope")


def test_bad_options_mention_manifest_key():
    with pytest.raises(ValueError, match=r"models\.router\.options invalid for evaluator 'heuristic'"):
        get_evaluator("heuristic", bogus=1)


def test_factory_returning_non_evaluator_is_type_error():
    register_evaluator("bad", lambda **kw: object())
    with pytest.raises(TypeError):
        get_evaluator("bad")


def test_async_default_delegates_to_sync():
    import asyncio

    assert asyncio.run(FixedEvaluator("x").aevaluate(ctx("a"))) == "x"


def test_context_prefers_run_input_text_over_decorated_text():
    inp = AgentInput(
        text="decorated: <audio transcript> raw", images=[1], audio=[1, 2], files=[1],
        run_input=Input(input="raw"),
        session_state={"a": 1}, user_id="u",
    )
    c = RoutingContext.from_input(inp)
    assert c.text == "raw"
    assert (c.images, c.audio, c.files, c.has_geo, c.user_id) == (1, 2, 1, False, "u")
    with pytest.raises(TypeError):
        c.session_state["b"] = 2  # read-only view


def test_context_falls_back_to_input_text_and_detects_geo():
    c = RoutingContext.from_input(AgentInput(text="hello"))
    assert c.text == "hello" and not c.has_geo
    geo = object()
    c2 = RoutingContext.from_input(AgentInput(text="x", run_input=Input(input=None, geo=geo)))
    assert c2.text == "x" and c2.has_geo


@pytest.mark.parametrize(
    "options",
    [
        {"keywords": "analise"},
        {"extra_keywords": "analise"},
        {"keywords": [1, 2]},
        {"extra_keywords": None},
        {"keywords": 5},
        {"heavy_on_files": "no"},
        {"heavy_on_geo": "false"},
        {"heavy_on_files": 0},
        {"min_chars": 0},
        {"min_chars": "9"},
    ],
)
def test_bad_options_through_get_evaluator_carry_the_manifest_prefix(options):
    with pytest.raises(ValueError, match=r"models\.router\.options invalid for evaluator 'heuristic'"):
        get_evaluator("heuristic", **options)


def test_string_keywords_are_rejected_not_iterated_per_character():
    with pytest.raises(ValueError, match="keywords must be a list of strings"):
        HeuristicEvaluator(keywords="abc")


def test_decorator_assigns_the_key_as_name_when_the_class_has_none():
    @complexity_evaluator("keyed")
    class NoName(ComplexityEvaluator):
        def evaluate(self, c):
            return "primary"

    assert NoName.name == "keyed" and get_evaluator("keyed").name == "keyed"

    @complexity_evaluator("other_key")
    class Named(ComplexityEvaluator):
        name = "mine"

        def evaluate(self, c):
            return "primary"

    assert Named.name == "mine"  # an explicit name is kept


def test_decorator_without_parentheses_is_a_clear_error():
    with pytest.raises(TypeError, match=r"@complexity_evaluator\('name'\)"):

        @complexity_evaluator
        class Oops(ComplexityEvaluator):
            def evaluate(self, c):
                return "primary"


def test_subclass_of_a_named_evaluator_gets_the_decorator_key():
    @complexity_evaluator("my_heuristic")
    class Sub(HeuristicEvaluator):
        pass

    assert Sub.name == "my_heuristic" and HeuristicEvaluator.name == "heuristic"
    assert get_evaluator("my_heuristic").name == "my_heuristic"

    @complexity_evaluator("explicit_key")
    class Explicit(HeuristicEvaluator):
        name = "explicit"

    assert Explicit.name == "explicit"
