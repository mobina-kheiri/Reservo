import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError

from wallet.models import Wallet


@pytest.mark.django_db
def test_wallet_starts_at_zero(customer):
    wallet = customer.wallet
    assert wallet.balance == 0


@pytest.mark.django_db
def test_database_rejects_duplicate_wallet(customer):
    with pytest.raises(IntegrityError), transaction.atomic():
        Wallet.objects.create(user=customer)


@pytest.mark.django_db
def test_database_rejects_negative_balance(customer):
    with pytest.raises(IntegrityError), transaction.atomic():
        Wallet.objects.filter(user=customer).update(balance=-1)


@pytest.mark.django_db
def test_wallet_protects_user_from_deletion(customer):
    with pytest.raises(ProtectedError):
        customer.delete()


@pytest.mark.django_db(transaction=True)
def test_existing_users_migration_creates_only_missing_wallets(customer, owner):
    old_target = [("wallet", "0001_initial")]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(old_target)
        existing = customer.wallet
        existing.balance = 100
        existing.save()
        owner.wallet.delete()
        MigrationExecutor(connection).migrate(latest)

        existing.refresh_from_db()
        assert existing.balance == 100
        assert Wallet.objects.get(user=owner).balance == 0
        assert Wallet.objects.count() == 2
    finally:
        MigrationExecutor(connection).migrate(latest)
