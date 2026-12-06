from django.conf import settings
from django.db import models


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class BusinessProfile(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="businesses",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="businesses",
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    city = models.CharField(max_length=100)
    average_rating = models.DecimalField(
        max_digits=3,
        decimal_places=2,
        null=True,
        blank=True,
        editable=False,
    )

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name

    def is_owned_by(self, user):
        return self.owner_id == user.id


class Service(models.Model):
    business = models.ForeignKey(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="services",
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    duration = models.DurationField()
    price = models.IntegerField(help_text="Price in whole toman.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]

    def __str__(self):
        return self.name

    def is_owned_by(self, user):
        return self.business.owner_id == user.id


class TimeSlot(models.Model):
    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        BOOKED = "booked", "Booked"
        CLOSED = "closed", "Closed"

    service = models.ForeignKey(
        Service,
        on_delete=models.CASCADE,
        related_name="time_slots",
    )
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AVAILABLE
    )

    class Meta:
        ordering = ["start_time", "id"]

    def __str__(self):
        return f"{self.service.name} - {self.start_time}"

    def is_owned_by(self, user):
        return self.service.business.owner_id == user.id
