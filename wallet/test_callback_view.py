from unittest.mock import patch

import pytest
from django.test import Client
from django.urls import reverse

from wallet.callback_checks import VerifiedPayment
from wallet.models import TopUp, VerifiedCallbackEvent, Wallet, WalletTransaction
from wallet.provider_registry import CallbackVerificationError

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def top_up(customer):
    return TopUp.objects.create(
        wallet=customer.wallet,
        amount=100,
        provider="simulated",
        provider_reference="123",
    )


class Verifier:
    def __init__(self, payment=None, error=None):
        self.payment, self.error = payment, error
        self.message = None

    def verify(self, message):
        self.message = message
        if self.error:
            raise self.error
        return self.payment


def send(client, body=b'{ "value": 1 }'):
    return client.post(
        reverse("provider-callback", args=["simulated"]),
        body,
        content_type="application/json",
        HTTP_X_SIGNATURE="original-signature",
    )


def test_unknown_provider_is_rejected(top_up):
    assert send(Client(enforce_csrf_checks=True)).status_code == 404
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0


def test_verified_success_receives_original_bytes_and_credits(top_up, monkeypatch):
    verifier = Verifier(
        VerifiedPayment("simulated", "123", 100, "succeeded", "event-1", "100", "toman")
    )
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    response = send(Client(enforce_csrf_checks=True))
    assert response.status_code == 200
    assert verifier.message.body == b'{ "value": 1 }'
    assert verifier.message.headers["X-Signature"] == "original-signature"
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 100
    assert WalletTransaction.objects.count() == 1


@pytest.mark.parametrize(
    "payment",
    [
        VerifiedPayment(
            "simulated", "missing", 100, "succeeded", "event-1", "100", "toman"
        ),
        VerifiedPayment("simulated", "123", 80, "succeeded", "event-1", "80", "toman"),
        VerifiedPayment("simulated", "123", 100, "pending", "event-1", "100", "toman"),
    ],
)
def test_retry_or_review_is_not_acknowledged(top_up, monkeypatch, payment):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": Verifier(payment)}
    )
    assert send(Client(), b"original").status_code == 503
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()


def test_verification_failure_is_rejected(top_up, monkeypatch):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": Verifier(error=CallbackVerificationError())},
    )
    assert send(Client()).status_code == 400
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0


def test_unexpected_error_is_server_error(top_up, monkeypatch):
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS",
        {"simulated": Verifier(error=RuntimeError("failure"))},
    )
    client = Client(raise_request_exception=False)
    assert send(client).status_code == 500
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0


def test_endpoint_only_accepts_post():
    assert (
        Client().get(reverse("provider-callback", args=["simulated"])).status_code
        == 405
    )


def test_processing_failure_returns_500_and_preserves_pending_event(
    top_up, monkeypatch
):
    verifier = Verifier(
        VerifiedPayment("simulated", "123", 100, "succeeded", "event-1", "100", "toman")
    )
    monkeypatch.setattr(
        "wallet.provider_registry.PROVIDER_VERIFIERS", {"simulated": verifier}
    )
    original_save = VerifiedCallbackEvent.save

    def fail_on_update(self, *args, **kwargs):
        if self.pk is not None:
            raise RuntimeError("processing failed")
        return original_save(self, *args, **kwargs)

    with patch.object(VerifiedCallbackEvent, "save", fail_on_update):
        response = send(Client(raise_request_exception=False))
    assert response.status_code == 500
    event = VerifiedCallbackEvent.objects.get(event_id="event-1")
    top_up.refresh_from_db()
    assert event.processing_status == "pending"
    assert top_up.status == "pending"
    assert top_up.wallet_transaction_id is None
    assert Wallet.objects.get(pk=top_up.wallet_id).balance == 0
    assert not WalletTransaction.objects.exists()
