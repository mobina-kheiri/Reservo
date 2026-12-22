import pytest

from wallet.provider_registry import UnsupportedProviderError, get_provider_verifier


def test_application_registry_rejects_simulated_and_unknown_provider():
    for provider in ("simulated", "unknown"):
        with pytest.raises(UnsupportedProviderError):
            get_provider_verifier(provider)


def test_selects_fake_only_when_test_supplies_registry(monkeypatch):
    fake = object()
    monkeypatch.setattr("wallet.provider_registry.PROVIDER_VERIFIERS", {"test": fake})
    assert get_provider_verifier("test") is fake
    with pytest.raises(UnsupportedProviderError):
        get_provider_verifier("unknown")
