from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

import pytest
from django.db import IntegrityError, close_old_connections

from wallet.callback_checks import VerifiedPayment
from wallet.callback_events import (
    InvalidVerifiedEventError,
    save_new_verified_event,
)
from wallet.models import (
    CallbackEventConflict,
    VerifiedCallbackEvent,
    Wallet,
    WalletTransaction,
)
from wallet.provider_registry import CallbackVerificationError, UnsupportedProviderError

pytestmark = pytest.mark.django_db


class FakeVerifier:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error

    def verify(self, message):
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def verified_payment():
    return VerifiedPayment(
        "simulated", "ref-1", 100, "succeeded", "event-1", "100", "toman"
    )


def test_saves_only_verifier_details_without_credit(
    customer, verified_payment, monkeypatch
):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(verified_payment)},
    )
    event = save_new_verified_event("simulated", {"event_id": "untrusted"}).event
    assert event.event_id == "event-1"
    assert event.original_amount == "100"
    assert event.processing_status == "pending"
    assert Wallet.objects.get(pk=customer.wallet.pk).balance == 0
    assert not WalletTransaction.objects.exists()


def test_non_exact_verified_amount_is_marked_review(verified_payment, monkeypatch):
    result = replace(verified_payment, amount_toman=None, original_amount="100.5")
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(result)},
    )
    event = save_new_verified_event("simulated", {}).event
    assert event.amount_toman is None
    assert event.original_amount == "100.5"
    assert event.processing_status == "review"


def test_untrusted_or_unverified_event_is_not_saved(monkeypatch):
    with pytest.raises(UnsupportedProviderError):
        save_new_verified_event("simulated", {})
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(error=CallbackVerificationError())},
    )
    with pytest.raises(CallbackVerificationError):
        save_new_verified_event("simulated", {"event_id": "untrusted"})
    assert not VerifiedCallbackEvent.objects.exists()


@pytest.mark.parametrize(
    "changes",
    [
        {"event_id": None},
        {"event_id": " "},
        {"original_amount": None},
        {"original_unit": ""},
        {"provider": "other"},
        {"amount_toman": True},
        {"amount_toman": 0},
        {"status": "unknown"},
    ],
)
def test_invalid_verified_fields_are_rejected(verified_payment, monkeypatch, changes):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(replace(verified_payment, **changes))},
    )
    with pytest.raises(InvalidVerifiedEventError):
        save_new_verified_event("simulated", {})
    assert not VerifiedCallbackEvent.objects.exists()


def test_duplicate_returns_original_event(verified_payment, monkeypatch):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(verified_payment)},
    )
    original = save_new_verified_event("simulated", {}).event
    assert save_new_verified_event("simulated", {}).event.pk == original.pk
    assert VerifiedCallbackEvent.objects.count() == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"reference": "other"},
        {"status": "failed"},
        {"original_amount": "101"},
        {"original_unit": "rial"},
        {"amount_toman": 101},
    ],
)
def test_conflicting_duplicate_preserves_original(
    verified_payment, monkeypatch, changes
):
    verifier = FakeVerifier(verified_payment)
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    original = save_new_verified_event("simulated", {}).event
    verifier.result = replace(verified_payment, **changes)
    first = save_new_verified_event("simulated", {})
    second = save_new_verified_event("simulated", {})
    assert first.conflict is not None
    assert first.conflict.pk == second.conflict.pk
    assert CallbackEventConflict.objects.count() == 1
    original.refresh_from_db()
    assert original.original_amount == "100"
    assert original.amount_toman == 100
    assert VerifiedCallbackEvent.objects.count() == 1


def test_unrelated_integrity_error_is_not_treated_as_duplicate(
    verified_payment, monkeypatch
):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(verified_payment)},
    )
    with (
        patch(
            "wallet.callback_events.VerifiedCallbackEvent.objects.create",
            side_effect=IntegrityError("other"),
        ),
        pytest.raises(IntegrityError, match="other"),
    ):
        save_new_verified_event("simulated", {})


def test_different_conflicts_are_kept_separately(verified_payment, monkeypatch):
    verifier = FakeVerifier(verified_payment)
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    save_new_verified_event("simulated", {})
    verifier.result = replace(verified_payment, amount_toman=80, original_amount="80")
    first = save_new_verified_event("simulated", {})
    verifier.result = replace(verified_payment, amount_toman=90, original_amount="90")
    second = save_new_verified_event("simulated", {})
    assert first.conflict.pk != second.conflict.pk
    assert CallbackEventConflict.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_simultaneous_identical_events_reuse_one_record(verified_payment, monkeypatch):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": FakeVerifier(verified_payment)},
    )
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return save_new_verified_event("simulated", {}).event.pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda _: run(), range(2)))
    assert ids[0] == ids[1]
    assert VerifiedCallbackEvent.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_simultaneous_identical_conflicts_reuse_one_record(
    verified_payment, monkeypatch
):
    verifier = FakeVerifier(verified_payment)
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    original = save_new_verified_event("simulated", {}).event
    verifier.result = replace(verified_payment, amount_toman=80, original_amount="80")
    barrier = Barrier(2)

    def run():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            return save_new_verified_event("simulated", {}).conflict.pk
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda _: run(), range(2)))
    assert ids[0] == ids[1]
    assert CallbackEventConflict.objects.count() == 1
    original.refresh_from_db()
    assert original.amount_toman == 100
    assert not WalletTransaction.objects.exists()
