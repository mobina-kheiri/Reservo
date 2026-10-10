from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from businesses.models import BusinessProfile, Category, Service, TimeSlot


class TimeSlotOverlapTests(APITestCase):
    def setUp(self):
        self.owner = User.objects.create_user(
            "owner@example.com", "owner", "x-Strong-pass-123", role="business_owner"
        )
        category = Category.objects.create(name="Salon", slug="salon")
        business = BusinessProfile.objects.create(
            owner=self.owner, category=category, name="Salon One", city="Tehran"
        )
        self.service = Service.objects.create(
            business=business,
            name="Haircut",
            duration=timedelta(minutes=30),
            price="20.00",
        )
        # 10:00 UTC, three days from now: always in the future
        self.ten = (timezone.now() + timedelta(days=3)).replace(
            hour=10, minute=0, second=0, microsecond=0
        )
        self.existing = TimeSlot.objects.create(
            service=self.service,
            start_time=self.ten,
            end_time=self.ten + timedelta(minutes=30),
        )
        self.client.force_authenticate(self.owner)

    def at(self, hours=0, minutes=0):
        return self.ten + timedelta(hours=hours, minutes=minutes)

    def create_slot(self, start_time, service=None):
        return self.client.post(
            "/api/v1/time-slots/",
            {"service": (service or self.service).id, "start_time": start_time},
        )

    def move_slot(self, slot, start_time):
        return self.client.patch(
            f"/api/v1/time-slots/{slot.id}/", {"start_time": start_time}
        )

    def test_partial_overlap_is_rejected(self):
        response = self.create_slot(self.at(minutes=15))  # 10:15-10:45

        self.assertEqual(response.status_code, 400)
        self.assertEqual(TimeSlot.objects.count(), 1)

    def test_new_slot_inside_existing_slot_is_rejected(self):
        # Existing slot is 10:00-12:00 (made when the service was 2 hours long)
        self.existing.end_time = self.at(hours=2)
        self.existing.save()

        response = self.create_slot(self.at(minutes=30))  # 10:30-11:00

        self.assertEqual(response.status_code, 400)
        self.assertEqual(TimeSlot.objects.count(), 1)

    def test_new_slot_covering_existing_slot_is_rejected(self):
        self.service.duration = timedelta(hours=2)
        self.service.save()

        response = self.create_slot(self.at(minutes=-30))  # 09:30-11:30

        self.assertEqual(response.status_code, 400)
        self.assertEqual(TimeSlot.objects.count(), 1)

    def test_adjacent_slot_after_is_allowed(self):
        response = self.create_slot(self.at(minutes=30))  # 10:30-11:00

        self.assertEqual(response.status_code, 201)

    def test_adjacent_slot_before_is_allowed(self):
        response = self.create_slot(self.at(minutes=-30))  # 09:30-10:00

        self.assertEqual(response.status_code, 201)

    def test_same_time_in_other_service_is_allowed(self):
        other_service = Service.objects.create(
            business=self.service.business,
            name="Nails",
            duration=timedelta(minutes=30),
            price="15.00",
        )

        response = self.create_slot(self.ten, service=other_service)

        self.assertEqual(response.status_code, 201)

    def test_moving_slot_over_its_own_old_time_is_allowed(self):
        response = self.move_slot(self.existing, self.at(minutes=15))  # -> 10:15

        self.assertEqual(response.status_code, 200)
        self.existing.refresh_from_db()
        self.assertEqual(self.existing.start_time, self.at(minutes=15))

    def test_moving_slot_onto_another_slot_is_rejected(self):
        second = TimeSlot.objects.create(
            service=self.service,
            start_time=self.at(hours=1),
            end_time=self.at(hours=1, minutes=30),
        )

        response = self.move_slot(second, self.at(minutes=15))  # 11:00 -> 10:15

        self.assertEqual(response.status_code, 400)
        second.refresh_from_db()
        self.assertEqual(second.start_time, self.at(hours=1))
