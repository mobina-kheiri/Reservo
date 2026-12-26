import pytest
from django.db import IntegrityError, transaction

from wallet.models import VerifiedCallbackEvent

pytestmark = pytest.mark.django_db


def event(**changes):
    values = {
        "provider": "simulated",
        "event_id": "event-1",
        "payment_reference": "ref-1",
        "payment_status": "pending",
        "original_amount": "100.50",
        "original_unit": "toman",
    }
    values.update(changes)
    return VerifiedCallbackEvent.objects.create(**values)


def test_distinct_events_can_refer_to_same_payment():
    first = event()
    second = event(
        event_id="event-2",
        payment_status="succeeded",
        original_amount="100",
        amount_toman=100,
    )
    assert first.processing_status == "pending"
    assert first.amount_toman is None
    assert first.created_at is not None
    assert second.payment_reference == first.payment_reference


def test_event_id_is_unique_per_provider():
    event()
    with pytest.raises(IntegrityError), transaction.atomic():
        event()
    event(provider="another-provider")


@pytest.mark.parametrize(
    "field",
    ["provider", "event_id", "payment_reference", "original_amount", "original_unit"],
)
def test_blank_verified_fields_are_rejected(field):
    with pytest.raises(IntegrityError), transaction.atomic():
        event(**{field: "  "})


@pytest.mark.parametrize(
    "changes", [{"payment_status": "unknown"}, {"processing_status": "unknown"}]
)
def test_invalid_status_is_rejected(changes):
    with pytest.raises(IntegrityError), transaction.atomic():
        event(**changes)
