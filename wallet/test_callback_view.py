import pytest
from django.test import Client
from django.urls import reverse

from wallet.callback_checks import VerifiedPayment
from wallet.models import TopUp, Wallet, WalletTransaction
from wallet.provider_registry import CallbackVerificationError

pytestmark = pytest.mark.django_db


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
    verifier = Verifier(VerifiedPayment("simulated", "123", 100, "succeeded"))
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
        VerifiedPayment("simulated", "missing", 100, "succeeded"),
        VerifiedPayment("simulated", "123", 80, "succeeded"),
        VerifiedPayment("simulated", "123", 100, "pending"),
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
