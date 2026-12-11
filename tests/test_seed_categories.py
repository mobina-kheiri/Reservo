from io import StringIO

import pytest
from django.core.management import call_command

from businesses.models import Category

pytestmark = pytest.mark.django_db


def test_seed_creates_the_five_agreed_categories():
    output = StringIO()
    call_command("seed_categories", stdout=output)
    assert set(Category.objects.values_list("slug", "name")) == {
        ("beauty-grooming", "Beauty & Grooming"),
        ("healthcare", "Healthcare"),
        ("fitness", "Fitness & Personal Training"),
        ("education", "Education & Tutoring"),
        ("professional-services", "Professional Services"),
    }
    assert not Category.objects.filter(is_active=False).exists()
    assert "Created 5 categories; 0 already existed." in output.getvalue()


def test_seed_can_run_twice_without_duplicates():
    call_command("seed_categories", stdout=StringIO())
    original_ids = set(Category.objects.values_list("id", flat=True))
    output = StringIO()
    call_command("seed_categories", stdout=output)
    assert set(Category.objects.values_list("id", flat=True)) == original_ids
    assert "Created 0 categories; 5 already existed." in output.getvalue()


def test_seed_preserves_admin_changes_and_unrelated_categories():
    healthcare = Category.objects.create(
        slug="healthcare",
        name="Medical Care",
        description="Admin text",
        is_active=False,
    )
    other = Category.objects.create(slug="other", name="Other")
    call_command("seed_categories", stdout=StringIO())
    healthcare.refresh_from_db()
    assert (healthcare.name, healthcare.description, healthcare.is_active) == (
        "Medical Care",
        "Admin text",
        False,
    )
    assert Category.objects.filter(pk=other.pk).exists()
    assert Category.objects.count() == 6
