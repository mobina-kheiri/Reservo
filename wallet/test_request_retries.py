import pytest
from django.db import transaction
from django.db.transaction import TransactionManagementError

from wallet.exceptions import (
    IdempotencyKeyConflictError,
    InvalidRequestInputError,
    RequestStillProcessingError,
)
from wallet.models import BalanceChangeRequest, WalletTransaction
from wallet.services import (
    MAX_BALANCE,
    MIN_AMOUNT,
    check_existing_request,
    lock_request_actor,
    validate_request_input,
)

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("key", ""),
        ("key", "  "),
        ("key", "a" * 256),
        ("key", "a\x00b"),
        ("type", "x" * 21),
        ("type", None),
        ("amount", "100"),
        ("amount", True),
        ("amount", MAX_BALANCE + 1),
        ("amount", MIN_AMOUNT - 1),
        ("reason", None),
        ("reason", "bad\x00text"),
    ],
)
def test_invalid_input_is_rejected_without_record(field, value):
    data = {"key": "abc", "type": "top_up", "amount": 100, "reason": ""}
    data[field] = value
    with pytest.raises(InvalidRequestInputError):
        validate_request_input(**data)
    assert not BalanceChangeRequest.objects.exists()


def test_storable_input_passes_before_business_rules():
    validate_request_input(key="abc", type="payment", amount=1, reason="")
    assert not BalanceChangeRequest.objects.exists()


def test_lookup_uses_the_requesting_person_and_key(customer, owner):
    sara_request = BalanceChangeRequest.objects.create(
        actor=customer, wallet=customer.wallet, key="abc", type="top_up", amount=100
    )
    ali_request = BalanceChangeRequest.objects.create(
        actor=owner, wallet=owner.wallet, key="abc", type="top_up", amount=100
    )
    with transaction.atomic():
        actor = lock_request_actor(customer.pk)
        found = BalanceChangeRequest.objects.filter(actor=actor, key="abc").first()
        assert actor.pk == customer.pk
        assert found == sara_request
        assert found != ali_request
        missing = BalanceChangeRequest.objects.filter(
            actor=actor, key="new-key"
        ).first()
        assert missing is None


@pytest.mark.django_db(transaction=True)
def test_lookup_requires_an_atomic_block(customer):
    with pytest.raises(TransactionManagementError):
        lock_request_actor(customer.pk)


@pytest.fixture
def saved_request(customer):
    entry = WalletTransaction.objects.create(
        wallet=customer.wallet, type="top_up", amount=100, balance_after=100
    )
    return BalanceChangeRequest.objects.create(
        actor=customer,
        wallet=customer.wallet,
        key="abc",
        type="top_up",
        amount=100,
        status="succeeded",
        result_transaction=entry,
    )


@pytest.fixture
def retry_details(customer):
    return {
        "wallet_id": customer.wallet.pk,
        "type": "top_up",
        "amount": 100,
        "booking_id": None,
        "reason": "",
    }


def test_matching_retry_returns_saved_success(saved_request, retry_details):
    assert check_existing_request(saved_request, **retry_details) == saved_request
    assert WalletTransaction.objects.count() == 1


def test_matching_retry_returns_saved_failure(customer, retry_details):
    saved = BalanceChangeRequest.objects.create(
        actor=customer,
        wallet=customer.wallet,
        key="abc",
        type="top_up",
        amount=100,
        status="failed",
        error_code="example_error",
        error_message="Failed.",
    )
    assert check_existing_request(saved, **retry_details) == saved
    assert not WalletTransaction.objects.exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("wallet_id", -1),
        ("type", "refund"),
        ("amount", 200),
        ("amount", True),
        ("booking_id", -1),
        ("reason", "different"),
    ],
)
def test_retry_with_different_details_is_rejected(
    saved_request, retry_details, field, value
):
    retry_details[field] = value
    with pytest.raises(IdempotencyKeyConflictError):
        check_existing_request(saved_request, **retry_details)
    assert WalletTransaction.objects.count() == 1


def test_processing_request_does_not_return_a_finished_result(customer, retry_details):
    saved = BalanceChangeRequest.objects.create(
        actor=customer, wallet=customer.wallet, key="abc", type="top_up", amount=100
    )
    with pytest.raises(RequestStillProcessingError):
        check_existing_request(saved, **retry_details)
