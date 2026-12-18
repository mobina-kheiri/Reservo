from unittest.mock import patch

import pytest
from django.db import transaction

from wallet.exceptions import (
    ProviderCallInTransactionError,
    ProviderReferenceError,
    TopUpProviderStateError,
)
from wallet.models import TopUp, Wallet, WalletTransaction
from wallet.services import start_provider_payment, start_top_up
from wallet.test_fake_provider import FakePaymentProvider

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def top_up(customer):
    return start_top_up(
        customer.pk,
        wallet_id=customer.wallet.pk,
        amount=100,
        provider="simulated",
        key="abc",
    )


def test_starts_provider_attempt_without_crediting(top_up):
    provider = FakePaymentProvider()
    result = start_provider_payment(top_up.pk, provider)
    assert (
        result.provider_reference
        == provider.lookup_payment(top_up.provider_request_key).reference
    )
    assert result.status == "pending"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()
    assert start_provider_payment(top_up.pk, provider).pk == top_up.pk
    assert len(provider.payments) == 1


def test_rejects_call_inside_atomic_without_contacting_provider(top_up):
    provider = FakePaymentProvider()
    with transaction.atomic(), pytest.raises(ProviderCallInTransactionError):
        start_provider_payment(top_up.pk, provider)
    assert not provider.payments


def test_missing_provider_key_requires_review(top_up):
    TopUp.objects.filter(pk=top_up.pk).update(provider_request_key=None)
    provider = FakePaymentProvider()
    with pytest.raises(TopUpProviderStateError):
        start_provider_payment(top_up.pk, provider)
    assert not provider.payments


def test_save_failure_then_retry_reuses_provider_payment(top_up):
    provider = FakePaymentProvider()
    with (
        patch.object(TopUp, "save", side_effect=RuntimeError("save failed")),
        pytest.raises(RuntimeError),
    ):
        start_provider_payment(top_up.pk, provider)
    top_up.refresh_from_db()
    assert top_up.provider_reference is None
    result = start_provider_payment(top_up.pk, provider)
    assert (
        result.provider_reference
        == provider.lookup_payment(top_up.provider_request_key).reference
    )
    assert len(provider.payments) == 1


def test_timeout_after_provider_accepts_can_retry_same_payment(top_up):
    class TimeoutOnceProvider(FakePaymentProvider):
        def __init__(self):
            super().__init__()
            self.first = True

        def start_payment(self, key, amount):
            reference = super().start_payment(key, amount)
            if self.first:
                self.first = False
                raise TimeoutError("response lost")
            return reference

    provider = TimeoutOnceProvider()
    with pytest.raises(TimeoutError):
        start_provider_payment(top_up.pk, provider)
    top_up.refresh_from_db()
    assert top_up.provider_reference is None
    result = start_provider_payment(top_up.pk, provider)
    assert (
        result.provider_reference
        == provider.lookup_payment(top_up.provider_request_key).reference
    )
    assert len(provider.payments) == 1


def test_does_not_save_reference_after_top_up_state_changes(top_up):
    class Provider:
        def start_payment(self, key, amount):
            TopUp.objects.filter(pk=top_up.pk).update(status="failed")
            return "reference"

    with pytest.raises(TopUpProviderStateError):
        start_provider_payment(top_up.pk, Provider())
    top_up.refresh_from_db()
    assert top_up.status == "failed"
    assert top_up.provider_reference is None


def test_different_reference_never_overwrites_existing(top_up):
    class ConflictingProvider:
        def start_payment(self, key, amount):
            TopUp.objects.filter(pk=top_up.pk).update(provider_reference="first")
            return "different"

    with pytest.raises(ProviderReferenceError):
        start_provider_payment(top_up.pk, ConflictingProvider())
    top_up.refresh_from_db()
    assert top_up.provider_reference == "first"


@pytest.mark.parametrize("reference", ["", "  ", None, "a" * 256])
def test_rejects_invalid_provider_reference(top_up, reference):
    class Provider:
        def start_payment(self, key, amount):
            return reference

    with pytest.raises(ProviderReferenceError):
        start_provider_payment(top_up.pk, Provider())
    top_up.refresh_from_db()
    assert top_up.provider_reference is None
