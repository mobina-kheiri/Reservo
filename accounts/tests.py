import pytest

from accounts.models import User

pytestmark = pytest.mark.django_db

REGISTER_URL = "/api/v1/auth/register/"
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


def test_register_rejects_duplicate_email(api_client, register_data):
    api_client.post(REGISTER_URL, register_data)
    register_data["username"] = "sara2"

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 400
    assert "email" in response.data
    assert User.objects.count() == 1


def test_register_rejects_weak_password(api_client, register_data):
    register_data["password"] = "123"

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 400
    assert "password" in response.data
    assert not User.objects.exists()


def test_register_rejects_unknown_role(api_client, register_data):
    register_data["role"] = "admin"

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 400
    assert "role" in response.data
    assert not User.objects.exists()


def test_register_ignores_is_superuser_and_is_staff(api_client, register_data):
    register_data["is_superuser"] = True
    register_data["is_staff"] = True

    response = api_client.post(REGISTER_URL, register_data)

    assert response.status_code == 201
    user = User.objects.get(email=register_data["email"])
    assert not user.is_superuser
    assert not user.is_staff
