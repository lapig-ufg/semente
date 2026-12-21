import pytest

from semente.models import (
    GoogleProvider,
    ModelProvider,
    OllamaProvider,
    UnknownProviderError,
    available_providers,
    get_provider,
    register_provider,
    register_providers,
    unregister_provider,
)


class FakeProvider(ModelProvider):
    name = "fake"


def test_builtins_resolve():
    assert isinstance(get_provider("google"), GoogleProvider)
    assert isinstance(get_provider("ollama"), OllamaProvider)
    assert get_provider("google") is get_provider("google")


def test_register_instance_and_class():
    inst = FakeProvider()
    assert register_provider(inst) is inst
    assert get_provider("fake") is inst

    class Other(ModelProvider):
        name = "other"

    got = register_provider(Other)
    assert isinstance(got, Other)
    assert get_provider("other") is got


def test_register_providers_list_and_none():
    out = register_providers([FakeProvider, FakeProvider()])
    assert len(out) == 2
    assert register_providers(None) == []


def test_override_builtin():
    class MyGoogle(ModelProvider):
        name = "google"

    mine = register_provider(MyGoogle())
    assert get_provider("google") is mine
    unregister_provider("google")
    assert isinstance(get_provider("google"), GoogleProvider)


def test_unknown_lists_available():
    register_provider(FakeProvider)
    with pytest.raises(UnknownProviderError) as exc:
        get_provider("nope")
    msg = str(exc.value)
    assert "nope" in msg and "fake" in msg and "google" in msg and "ollama" in msg


def test_invalid_registrations():
    class NoName(ModelProvider):
        pass

    with pytest.raises(ValueError):
        register_provider(NoName())
    with pytest.raises(TypeError):
        register_provider(object())
    with pytest.raises(TypeError):
        register_provider(int)


def test_unregister_unknown_raises():
    with pytest.raises(KeyError):
        unregister_provider("never")
    with pytest.raises(KeyError):
        unregister_provider("google")  # built-ins cannot be removed


def test_available_providers():
    assert available_providers() == ["google", "ollama"]
    register_provider(FakeProvider)
    assert available_providers() == ["fake", "google", "ollama"]
