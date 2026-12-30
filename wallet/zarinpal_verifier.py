"""Offline verification boundary; no Zarinpal HTTP client is provided yet.

The client must use the saved amount to verify the authority with Zarinpal.
Its response format is an internal contract, not Zarinpal's wire format.
Do not register this adapter for payment processing until that client and the
provider's event and currency rules have been confirmed and implemented.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class VerificationStatus(Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"


@dataclass(frozen=True)
class ClientVerification:
    """A response translated by a trusted provider client, not callback data."""

    status: VerificationStatus
    receipt_reference: str | None = None


class VerificationClient(Protocol):
    def verify_payment(
        self, *, authority: str, expected_amount_toman: int
    ) -> ClientVerification:
        """Verify using the saved amount.

        Translate transport-specific failures into TemporaryVerificationError.
        """
        ...


class TemporaryVerificationError(Exception):
    """Verification could not finish because of a temporary transport problem."""


class UnexpectedVerificationResponse(Exception):
    """The client returned a response that cannot be safely interpreted."""


class ZarinpalVerifier:
    def __init__(self, client: VerificationClient):
        self.client = client

    def verify(
        self, *, authority: str, expected_amount_toman: int
    ) -> ClientVerification:
        """Check a client result; callers must obtain the amount from a saved top-up.

        Built-in timeout and connection errors are reported as temporary errors.
        Clients must translate their library-specific transport errors themselves.
        This method does not update a top-up or wallet.
        """
        if not isinstance(authority, str) or not authority.strip():
            raise ValueError("Authority must be a non-empty string.")
        if type(expected_amount_toman) is not int or expected_amount_toman <= 0:
            raise ValueError(
                "Expected amount must be a positive whole number of toman."
            )

        try:
            result = self.client.verify_payment(
                authority=authority, expected_amount_toman=expected_amount_toman
            )
        except (TimeoutError, ConnectionError) as exc:
            raise TemporaryVerificationError(
                "Verification could not reach provider."
            ) from exc
        if not isinstance(result, ClientVerification) or not isinstance(
            result.status, VerificationStatus
        ):
            raise UnexpectedVerificationResponse("Invalid verification response.")
        if result.status is VerificationStatus.SUCCEEDED and (
            not isinstance(result.receipt_reference, str)
            or not result.receipt_reference.strip()
        ):
            raise UnexpectedVerificationResponse(
                "A successful response needs a receipt."
            )
        if (
            result.status is VerificationStatus.FAILED
            and result.receipt_reference is not None
        ):
            raise UnexpectedVerificationResponse(
                "A failed response cannot contain a receipt."
            )
        return result
