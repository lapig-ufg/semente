import pytest

from semente.features.model import (
    AttributeSpec, FeatureType, FeatureValidationError, parse_feature_types,
)

FARM = {
    "description": "A rural property.",
    "attributes": {
        "owner_name": {"type": "str", "required": True, "description": "Owner's name"},
        "herd_size": {"type": "int", "default": 0, "description": "Head of cattle"},
        "crop": {"type": "str", "choices": ["soy", "corn", "pasture"]},
        "ratio": "float",
        "irrigated": "bool",
    },
}


@pytest.fixture
def farm():
    return parse_feature_types({"farm": FARM})["farm"]


def test_shorthand_and_describe(farm):
    assert farm.attributes["ratio"].type == "float"
    assert farm.describe() == (
        "- farm: A rural property. Attributes: owner_name: str, required — Owner's name; "
        "herd_size: int, default 0 — Head of cattle; crop: str, one of soy|corn|pasture; "
        "ratio: float; irrigated: bool."
    )


def test_defaults_filled_and_valid(farm):
    assert farm.validate_attributes({"owner_name": "Ana", "crop": "soy"}) == {
        "owner_name": "Ana", "herd_size": 0, "crop": "soy"}


def test_required_missing(farm):
    with pytest.raises(FeatureValidationError, match="owner_name is required"):
        farm.validate_attributes({})


@pytest.mark.parametrize("attrs, msg", [
    ({"herd_size": "abc"}, "herd_size must be int, got str 'abc'"),
    ({"herd_size": True}, "herd_size must be int, got bool"),
    ({"ratio": "1.5"}, "ratio must be float, got str"),
    ({"ratio": True}, "ratio must be float, got bool"),
    ({"ratio": float("nan")}, "finite"),
    ({"irrigated": 1}, "irrigated must be bool"),
    ({"crop": "rice"}, "crop must be one of soy|corn|pasture"),
])
def test_wrong_types(farm, attrs, msg):
    with pytest.raises(FeatureValidationError, match=msg):
        farm.validate_attributes({"owner_name": "Ana", **attrs})


def test_int_accepted_as_float(farm):
    assert farm.validate_attributes({"owner_name": "Ana", "ratio": 2})["ratio"] == 2


def test_unknown_attribute_lists_allowed(farm):
    with pytest.raises(FeatureValidationError, match=r"unknown attribute\(s\) color \(allowed: owner_name"):
        farm.validate_attributes({"owner_name": "Ana", "color": "red"})


def test_all_problems_reported_at_once(farm):
    with pytest.raises(FeatureValidationError) as exc:
        farm.validate_attributes({"herd_size": "x", "bogus": 1})
    text = str(exc.value)
    assert "owner_name is required" in text and "herd_size must be int" in text and "bogus" in text


@pytest.mark.parametrize("raw, msg", [
    ({"Farm": {}}, "feature_types.Farm"),
    ({"farm": {"attributes": {"Bad-Name": "str"}}}, "feature_types.farm"),
    ({"farm": {"attributes": {"a": "decimal"}}}, "feature_types.farm"),
    ({"farm": {"attributes": {"a": {"type": "int", "default": "x"}}}}, "default"),
    ({"farm": {"attributes": {"a": {"type": "int", "required": True, "default": 1}}}}, "required"),
    ({"farm": {"attributes": {"a": {"type": "str", "choices": ["x"], "default": "y"}}}}, "choices"),
    ({"farm": {"attributes": {"a": {"type": "int", "choices": ["x"]}}}}, "choices"),
    ({"farm": {"attributes": {"a": {"type": "int", "colour": 1}}}}, "feature_types.farm"),
    ({"farm": {"attributes": {"a": {"type": "str", "choices": []}}}}, "choices cannot be empty"),
    ({"farm": "text"}, "feature_types.farm"),
    (["farm"], "feature_types must be a mapping"),
])
def test_config_errors(raw, msg):
    with pytest.raises(ValueError, match=msg):
        parse_feature_types(raw)


def test_empty_config():
    assert parse_feature_types(None) == {}
    assert parse_feature_types({}) == {}
    assert parse_feature_types({"plot": None})["plot"].attributes == {}


def test_attribute_spec_check_ok():
    assert AttributeSpec(type="str").check("a", "x") is None
    assert isinstance(FeatureType(name="a"), FeatureType)


def test_config_errors_do_not_carry_the_pydantic_url():
    with pytest.raises(ValueError) as exc:
        parse_feature_types({"farm": {"attributes": {"a": "decimal"}}})
    assert "errors.pydantic.dev" not in str(exc.value) and "feature_types.farm" in str(exc.value)
