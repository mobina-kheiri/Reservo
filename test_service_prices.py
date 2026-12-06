from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.forms import modelform_factory

from businesses.models import Service


@pytest.mark.django_db
def test_service_api_creates_and_updates_whole_toman(api_client, owner, business):
    api_client.force_authenticate(owner)
    response = api_client.post(
        "/api/v1/services/",
        {
            "business": business.pk,
            "name": "Haircut",
            "duration": "00:30:00",
            "price": 80000,
        },
        format="json",
    )
    assert response.status_code == 201
    assert response.json()["price"] == 80000
    assert type(response.json()["price"]) is int

    url = f"/api/v1/services/{response.json()['id']}/"
    response = api_client.patch(url, {"price": 95000}, format="json")
    assert response.status_code == 200
    assert response.json()["price"] == 95000
    assert Service.objects.get(pk=response.json()["id"]).price == 95000
    assert api_client.get(url).json()["price"] == 95000


@pytest.mark.django_db
@pytest.mark.parametrize("price", [80000.75, "80000.99"])
@pytest.mark.parametrize("method", ["post", "patch"])
def test_service_api_rejects_new_fractional_prices(
    api_client, owner, business, service, price, method
):
    api_client.force_authenticate(owner)
    before = Service.objects.count()
    if method == "post":
        response = api_client.post(
            "/api/v1/services/",
            {
                "business": business.pk,
                "name": "New service",
                "duration": "00:30:00",
                "price": price,
            },
            format="json",
        )
    else:
        response = api_client.patch(
            f"/api/v1/services/{service.pk}/", {"price": price}, format="json"
        )
    assert response.status_code == 400
    assert "price" in response.json()["error"]["details"]
    assert Service.objects.count() == before
    service.refresh_from_db()
    assert service.price == 20


def test_service_admin_form_rejects_fractional_prices():
    form_class = modelform_factory(Service, fields=["price"])
    form = form_class(data={"price": "95000.75"})
    assert not form.is_valid()
    assert "price" in form.errors
    form = form_class(data={"price": "95000"})
    assert form.is_valid()
    assert form.cleaned_data["price"] == 95000


@pytest.mark.django_db(transaction=True)
def test_price_migration_truncates_existing_fractions(business):
    old_target = [
        (
            "businesses",
            "0006_alter_businessprofile_options_alter_category_options_and_more",
        )
    ]
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(old_target)
        old_service = executor.loader.project_state(old_target).apps.get_model(
            "businesses", "Service"
        )
        cases = [
            ("80000.00", 80000),
            ("80000.50", 80000),
            ("80000.99", 80000),
            ("95000.75", 95000),
            ("0.99", 0),
            ("99999999.99", 99999999),
        ]
        expected = {}
        for price, result in cases:
            row = old_service.objects.create(
                business_id=business.pk,
                name=f"Price {price}",
                duration=timedelta(minutes=30),
                price=Decimal(price),
            )
            expected[row.pk] = result
        MigrationExecutor(connection).migrate(latest)
        assert dict(Service.objects.values_list("pk", "price")) == expected
    finally:
        MigrationExecutor(connection).migrate(latest)
