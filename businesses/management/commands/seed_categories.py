from django.core.management.base import BaseCommand
from django.db import transaction

from businesses.models import Category

STARTER_CATEGORIES = [
    ("beauty-grooming", "Beauty & Grooming"),
    ("healthcare", "Healthcare"),
    ("fitness", "Fitness & Personal Training"),
    ("education", "Education & Tutoring"),
    ("professional-services", "Professional Services"),
]


class Command(BaseCommand):
    help = "Create missing starter categories without changing existing categories."

    @transaction.atomic
    def handle(self, *args, **options):
        created_count = 0
        for slug, name in STARTER_CATEGORIES:
            # Defaults apply only to new rows, preserving admin changes.
            _, created = Category.objects.get_or_create(
                slug=slug, defaults={"name": name}
            )
            created_count += created
        self.stdout.write(
            self.style.SUCCESS(
                f"Created {created_count} categories; "
                f"{len(STARTER_CATEGORIES) - created_count} already existed."
            )
        )
