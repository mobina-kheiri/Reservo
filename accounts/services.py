from wallet.models import Wallet


def create_wallet_for_user(user):
    return Wallet.objects.using(user._state.db).create(user=user)
