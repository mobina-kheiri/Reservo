import pytest
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from wallet.models import BalanceChangeRequest, WalletTransaction

pytestmark = pytest.mark.django_db


@pytest.fixture
def request_data(customer):
    return {
        "actor": customer,
        "wallet": customer.wallet,
        "key": "abc",
        "type": "top_up",
        "amount": 100,
    }


def test_key_is_unique_per_actor(request_data, owner):
    BalanceChangeRequest.objects.create(**request_data)
    with pytest.raises(IntegrityError), transaction.atomic():
        BalanceChangeRequest.objects.create(**request_data)
    request_data["actor"] = owner
    BalanceChangeRequest.objects.create(**request_data)


@pytest.mark.parametrize("key", ["", "   ", "\t\n"])
def test_database_rejects_blank_key(request_data, key):
    request_data["key"] = key
    with pytest.raises(IntegrityError), transaction.atomic():
        BalanceChangeRequest.objects.create(**request_data)


def test_valid_results_and_protected_relations(request_data):
    pending = BalanceChangeRequest.objects.create(**request_data)
    assert pending.status == "processing"
    result = WalletTransaction.objects.create(
        wallet=request_data["wallet"], type="top_up", amount=100, balance_after=100
    )
    pending.status = "succeeded"
    pending.result_transaction = result
    pending.save()
    with pytest.raises(ProtectedError):
        result.delete()

    request_data["key"] = "def"
    BalanceChangeRequest.objects.create(
        **request_data,
        status="failed",
        error_code="insufficient_balance",
        error_message="Insufficient balance.",
    )


@pytest.mark.parametrize(
    "values",
    [
        {"status": "succeeded"},
        {"status": "failed"},
        {"status": "failed", "error_code": "x", "error_message": "   "},
        {"status": "processing", "error_code": "x", "error_message": "error"},
        {"status": "unknown"},
    ],
)
def test_database_rejects_inconsistent_results(request_data, values):
    with pytest.raises(IntegrityError), transaction.atomic():
        BalanceChangeRequest.objects.create(**request_data, **values)


def test_failed_request_cannot_point_to_transaction(request_data):
    result = WalletTransaction.objects.create(
        wallet=request_data["wallet"], type="top_up", amount=100, balance_after=100
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        BalanceChangeRequest.objects.create(
            **request_data,
            status="failed",
            result_transaction=result,
            error_code="error",
            error_message="Failed.",
        )
