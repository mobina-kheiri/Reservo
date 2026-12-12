from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.contrib.auth.models import AnonymousUser
from django.urls import reverse

from accounts.models import User
from accounts.permissions import IsCustomer

pytestmark = pytest.mark.django_db

REGISTER_URL = "/api/v1/auth/register/"
LOGIN_URL = "/api/v1/auth/login/"
ME_URL = "/api/v1/auth/me/"
PASSWORD = "x-Strong-pass-123"


@pytest.fixture
def register_data():
    return {
        "email": "sara@example.com",
        "username": "sara",
        "password": PASSWORD,
        "role": "customer",
    }


def test_register_creates_user_with_hashed_password(api_client, register_data):
    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 201
    assert "password" not in response.data
    user = User.objects.get(email="sara@example.com")
    assert user.password != PASSWORD
    assert user.check_password(PASSWORD)
    assert user.wallet.balance == 0


def test_wallet_failure_rolls_back_user_creation(register_data):
    with (
        patch(
            "accounts.services.Wallet.objects.using",
            side_effect=RuntimeError("wallet failed"),
        ),
        pytest.raises(RuntimeError, match="wallet failed"),
    ):
        User.objects.create_user(**register_data)

    assert not User.objects.filter(email=register_data["email"]).exists()


def test_create_superuser_also_creates_wallet():
    user = User.objects.create_superuser("admin@example.com", "admin", PASSWORD)

    assert user.is_superuser
    assert user.is_staff
    assert user.wallet.balance == 0


def test_create_user_also_creates_wallet():
    user = User.objects.create_user("direct@example.com", "direct", PASSWORD)

    assert user.wallet.balance == 0


def test_wallet_failure_rolls_back_superuser_creation():
    with (
        patch(
            "accounts.services.Wallet.objects.using",
            side_effect=RuntimeError("wallet failed"),
        ),
        pytest.raises(RuntimeError, match="wallet failed"),
    ):
        User.objects.create_superuser("admin@example.com", "admin", PASSWORD)

    assert not User.objects.filter(email="admin@example.com").exists()


@pytest.fixture
def user_admin_client(client):
    admin = User.objects.create_superuser("admin@example.com", "admin", PASSWORD)
    client.force_login(admin)
    return client


@pytest.fixture
def admin_user_data():
    return {
        "email": "new@example.com",
        "username": "newuser",
        "role": "customer",
        "password1": PASSWORD,
        "password2": PASSWORD,
        "_save": "Save",
    }


def test_admin_creates_user_and_wallet(user_admin_client, admin_user_data):
    response = user_admin_client.post(
        reverse("admin:accounts_user_add"), admin_user_data
    )

    assert response.status_code == 302
    user = User.objects.get(email=admin_user_data["email"])
    assert user.check_password(PASSWORD)
    assert user.wallet.balance == 0


def test_admin_wallet_failure_rolls_back_user(user_admin_client, admin_user_data):
    with (
        patch(
            "accounts.admin.create_wallet_for_user",
            side_effect=RuntimeError("wallet failed"),
        ),
        pytest.raises(RuntimeError, match="wallet failed"),
    ):
        user_admin_client.post(reverse("admin:accounts_user_add"), admin_user_data)

    assert not User.objects.filter(email=admin_user_data["email"]).exists()


def test_register_rejects_duplicate_email(api_client, register_data):
    api_client.post(REGISTER_URL, register_data)
    register_data["username"] = "sara2"

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 400
    assert "email" in response.data["error"]["details"]
    assert User.objects.count() == 1


def test_register_rejects_weak_password(api_client, register_data):
    register_data["password"] = "123"

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 400
    assert "password" in response.data["error"]["details"]
    assert not User.objects.exists()


def test_register_rejects_unknown_role(api_client, register_data):
    register_data["role"] = "admin"

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 400
    assert "role" in response.data["error"]["details"]
    assert not User.objects.exists()


def test_register_ignores_is_superuser_and_is_staff(api_client, register_data):
    register_data["is_superuser"] = True
    register_data["is_staff"] = True

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 201
    user = User.objects.get(email=register_data["email"])
    assert not user.is_superuser
    assert not user.is_staff


@pytest.fixture
def user():
    return User.objects.create_user(
        "ali@example.com", "ali", PASSWORD, role=User.Role.CUSTOMER
    )


@pytest.fixture
def tokens(api_client, user):
    response = api_client.post(LOGIN_URL, {"email": user.email, "password": PASSWORD})
    return response.data


def test_login_returns_access_and_refresh_tokens(api_client, user):
    response = api_client.post(LOGIN_URL, {"email": user.email, "password": PASSWORD})

    assert response.status_code == 200
    assert "access" in response.data
    assert "refresh" in response.data


def test_login_rejects_wrong_password(api_client, user):
    response = api_client.post(
        LOGIN_URL, {"email": user.email, "password": "wrong-password"}
    )

    assert response.status_code == 401
    assert "access" not in response.data


def test_me_requires_a_token(api_client):
    response = api_client.get(ME_URL)

    assert response.status_code == 401


def test_me_rejects_a_garbage_token(api_client):
    api_client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")

    response = api_client.get(ME_URL)

    assert response.status_code == 401


def test_me_returns_the_logged_in_user(api_client, user, tokens):
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    response = api_client.get(ME_URL)

    assert response.status_code == 200
    assert response.data["email"] == user.email
    assert "password" not in response.data


def test_me_rejects_a_refresh_token(api_client, tokens):
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['refresh']}")

    response = api_client.get(ME_URL)

    assert response.status_code == 401
    assert (
        response.data["error"]["details"]["messages"][0]["message"]
        == "Token has wrong type"
    )


@pytest.fixture
def anonymous_user():
    return AnonymousUser()


@pytest.mark.parametrize(
    ("user_fixture", "expected"),
    [
        ("customer", True),
        ("owner", False),
        ("anonymous_user", False),
    ],
)
def test_is_customer_permission(request, user_fixture, expected):
    user = request.getfixturevalue(user_fixture)
    fake_request = SimpleNamespace(user=user)

    assert IsCustomer().has_permission(fake_request, None) is expected
