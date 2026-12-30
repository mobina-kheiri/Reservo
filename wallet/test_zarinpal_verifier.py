import pytest

from wallet.zarinpal_verifier import (
    ClientVerification,
    TemporaryVerificationError,
    UnexpectedVerificationResponse,
    VerificationStatus,
    ZarinpalVerifier,
)


class FakeClient:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = []

    def verify_payment(self, *, authority, expected_amount_toman):
        self.calls.append((authority, expected_amount_toman))
        if self.error:
            raise self.error
        return self.result


def test_success_passes_saved_amount_and_authority_to_client():
    result = ClientVerification(VerificationStatus.SUCCEEDED, "receipt-123")
    client = FakeClient(result)

    assert (
        ZarinpalVerifier(client).verify(
            authority="authority-123", expected_amount_toman=100_000
        )
        == result
    )
    assert client.calls == [("authority-123", 100_000)]


def test_verified_failure_returns_failure():
    result = ClientVerification(VerificationStatus.FAILED)
    client = FakeClient(result)
    assert (
        ZarinpalVerifier(client).verify(
            authority="authority-123", expected_amount_toman=100_000
        )
        == result
    )


@pytest.mark.parametrize(
    "result",
    [
        None,
        {"status": "succeeded", "receipt_reference": "123"},
        ClientVerification("succeeded", "123"),
        ClientVerification(VerificationStatus.SUCCEEDED),
        ClientVerification(VerificationStatus.SUCCEEDED, "  "),
        ClientVerification(VerificationStatus.FAILED, "123"),
    ],
)
def test_unexpected_response_is_not_accepted(result):
    with pytest.raises(UnexpectedVerificationResponse):
        ZarinpalVerifier(FakeClient(result)).verify(
            authority="authority-123", expected_amount_toman=100_000
        )


@pytest.mark.parametrize("error_type", [TimeoutError, ConnectionError])
def test_network_error_becomes_temporary_error(error_type):
    error = error_type("provider unavailable")
    client = FakeClient(error=error)
    with pytest.raises(TemporaryVerificationError) as caught:
        ZarinpalVerifier(client).verify(
            authority="authority-123", expected_amount_toman=100_000
        )
    assert caught.value.__cause__ is error


def test_client_temporary_error_is_preserved():
    error = TemporaryVerificationError("provider unavailable")
    with pytest.raises(TemporaryVerificationError) as caught:
        ZarinpalVerifier(FakeClient(error=error)).verify(
            authority="authority-123", expected_amount_toman=100_000
        )
    assert caught.value is error


def test_unexpected_client_error_is_not_hidden():
    with pytest.raises(RuntimeError):
        ZarinpalVerifier(FakeClient(error=RuntimeError("bug"))).verify(
            authority="authority-123", expected_amount_toman=100_000
        )


@pytest.mark.parametrize(
    "authority, amount",
    [("", 1), (" ", 1), (None, 1), ("a", 0), ("a", -1), ("a", 1.5), ("a", True)],
)
def test_invalid_input_is_rejected_before_client_call(authority, amount):
    client = FakeClient()
    with pytest.raises(ValueError):
        ZarinpalVerifier(client).verify(
            authority=authority, expected_amount_toman=amount
        )
    assert client.calls == []
