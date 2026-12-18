from dataclasses import dataclass
from uuid import uuid4

import pytest


@dataclass(frozen=True)
class FakePayment:
    amount: int
    reference: str
    status: str = "pending"


class FakePaymentProvider:
    """Test-only provider that remembers requests by their provider key."""

    def __init__(self):
        self.payments = {}

    def start_payment(self, key, amount):
        existing = self.payments.get(key)
        if existing is not None:
            if existing.amount != amount:
                raise ValueError("The provider key was used with a different amount.")
            return existing.reference
        payment = FakePayment(
            amount=amount, reference=f"payment-{len(self.payments) + 1}"
        )
        self.payments[key] = payment
        return payment.reference

    def lookup_payment(self, key):
        return self.payments.get(key)


def test_fake_provider_reuses_reference_for_matching_retry():
    provider = FakePaymentProvider()
    key = uuid4()
    first = provider.start_payment(key, 100_000)
    retry = provider.start_payment(key, 100_000)
    assert first == retry
    assert len(provider.payments) == 1
    assert provider.lookup_payment(key) == FakePayment(100_000, first, "pending")


def test_fake_provider_rejects_reuse_with_different_amount():
    provider = FakePaymentProvider()
    key = uuid4()
    reference = provider.start_payment(key, 100_000)
    with pytest.raises(ValueError, match="different amount"):
        provider.start_payment(key, 200_000)
    assert provider.lookup_payment(key) == FakePayment(100_000, reference, "pending")


def test_fake_provider_distinguishes_keys_and_missing_requests():
    provider = FakePaymentProvider()
    first, second, unknown = uuid4(), uuid4(), uuid4()
    assert provider.start_payment(first, 100) != provider.start_payment(second, 100)
    assert provider.lookup_payment(unknown) is None
