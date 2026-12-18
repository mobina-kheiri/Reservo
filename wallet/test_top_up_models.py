import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError

from wallet.models import TopUp, WalletTransaction

pytestmark = pytest.mark.django_db


def make_top_up(customer, **changes):
    values = {"wallet": customer.wallet, "amount": 100, "provider": "simulated"}
    values.update(changes)
    return TopUp.objects.create(**values)


def test_new_top_ups_are_pending_and_can_have_no_reference(customer):
    first = make_top_up(customer)
    second = make_top_up(customer)
    assert first.status == "pending"
    assert first.provider_reference is None and second.provider_reference is None
    assert first.created_at is not None
    assert customer.wallet.balance == 0


def test_initiator_and_key_are_paired_and_unique_per_user(customer, owner):
    make_top_up(customer, initiated_by=customer, idempotency_key="abc")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, initiated_by=customer, idempotency_key="abc")
    make_top_up(customer, initiated_by=owner, idempotency_key="abc")
    for fields in [
        {"initiated_by": customer},
        {"idempotency_key": "abc"},
        {"initiated_by": customer, "idempotency_key": "   "},
    ]:
        with pytest.raises(IntegrityError), transaction.atomic():
            make_top_up(customer, **fields)


def test_provider_request_key_is_unique_when_present(customer):
    from uuid import uuid4

    provider_key = uuid4()
    make_top_up(customer, provider_request_key=provider_key)
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, provider_request_key=provider_key)


@pytest.mark.django_db(transaction=True)
def test_older_top_up_has_no_provider_key_after_migration(customer):
    old_target = [("wallet", "0007_topup_idempotency_key_topup_initiated_by_and_more")]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(old_target)
        old_top_up = executor.loader.project_state(old_target).apps.get_model(
            "wallet", "TopUp"
        )
        old = old_top_up.objects.create(
            wallet_id=customer.wallet.pk, amount=100, provider="simulated"
        )
        MigrationExecutor(connection).migrate(latest)
        assert TopUp.objects.get(pk=old.pk).provider_request_key is None
    finally:
        MigrationExecutor(connection).migrate(latest)


@pytest.mark.django_db(transaction=True)
def test_existing_top_up_keeps_empty_initiator_and_key_after_migration(customer):
    old_target = [("wallet", "0006_topup")]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(old_target)
        old_top_up = executor.loader.project_state(old_target).apps.get_model(
            "wallet", "TopUp"
        )
        old = old_top_up.objects.create(
            wallet_id=customer.wallet.pk, amount=100, provider="simulated"
        )
        MigrationExecutor(connection).migrate(latest)
        updated = TopUp.objects.get(pk=old.pk)
        assert updated.initiated_by_id is None
        assert updated.idempotency_key is None
    finally:
        MigrationExecutor(connection).migrate(latest)


@pytest.mark.parametrize("amount", [0, -1])
def test_nonpositive_amount_rejected_by_python_and_database(customer, amount):
    entry = TopUp(wallet=customer.wallet, amount=amount, provider="simulated")
    with pytest.raises(ValidationError):
        entry.full_clean()
    with pytest.raises(IntegrityError), transaction.atomic():
        entry.save()


def test_provider_reference_is_unique_and_not_blank(customer):
    make_top_up(customer, provider_reference="123")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, provider_reference="123")
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, provider_reference="  ")


def test_status_must_match_transaction_link(customer):
    entry = WalletTransaction.objects.create(
        wallet=customer.wallet, type="top_up", amount=100, balance_after=100
    )
    for fields in [
        {"status": "completed"},
        {"status": "pending", "wallet_transaction": entry},
        {"status": "failed", "wallet_transaction": entry},
    ]:
        top_up = TopUp(
            wallet=customer.wallet, amount=100, provider="simulated", **fields
        )
        with pytest.raises(ValidationError):
            top_up.full_clean()
        with pytest.raises(IntegrityError), transaction.atomic():
            top_up.save()
    completed = make_top_up(customer, status="completed", wallet_transaction=entry)
    with pytest.raises(IntegrityError), transaction.atomic():
        make_top_up(customer, status="completed", wallet_transaction=entry)
    with pytest.raises(ProtectedError):
        entry.delete()
    with pytest.raises(ProtectedError):
        customer.wallet.delete()
    assert completed.wallet_transaction == entry


@pytest.mark.parametrize("difference", ["wallet", "amount", "type"])
def test_python_validation_rejects_mismatched_transaction(customer, owner, difference):
    entry = WalletTransaction.objects.create(
        wallet=customer.wallet, type="top_up", amount=100, balance_after=100
    )
    if difference == "wallet":
        entry.wallet = owner.wallet
    elif difference == "amount":
        entry.amount = 99
    else:
        entry.type = "refund"
    entry.save()
    top_up = TopUp(
        wallet=customer.wallet,
        amount=100,
        provider="simulated",
        status="completed",
        wallet_transaction=entry,
    )
    with pytest.raises(ValidationError):
        top_up.full_clean()
