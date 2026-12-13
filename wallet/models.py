from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Wallet(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="wallet",
    )
    balance = models.BigIntegerField(default=0, help_text="Balance in whole toman.")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(balance__gte=0),
                name="wallet_balance_nonnegative",
            ),
        ]


class WalletTransaction(models.Model):
    class Type(models.TextChoices):
        TOP_UP = "top_up", "Top-up"
        PAYMENT = "payment", "Payment"
        REFUND = "refund", "Refund"
        ADJUSTMENT = "adjustment", "Adjustment"

    wallet = models.ForeignKey(
        Wallet, on_delete=models.PROTECT, related_name="transactions"
    )
    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        related_name="wallet_transactions",
        null=True,
        blank=True,
    )
    type = models.CharField(max_length=20, choices=Type.choices)
    amount = models.BigIntegerField(help_text="Signed amount in whole toman.")
    balance_after = models.BigIntegerField(help_text="Balance after in whole toman.")
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if self.type == self.Type.ADJUSTMENT and not (self.reason or "").strip():
            raise ValidationError({"reason": "An adjustment requires a reason."})

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(type__in=["top_up", "refund"], amount__gt=0)
                    | models.Q(type="payment", amount__lt=0)
                    | (models.Q(type="adjustment") & ~models.Q(amount=0))
                ),
                name="wallet_transaction_valid_type_amount",
            ),
            models.CheckConstraint(
                condition=models.Q(balance_after__gte=0),
                name="wallet_transaction_balance_nonnegative",
            ),
            models.CheckConstraint(
                condition=~models.Q(type="adjustment") | models.Q(reason__regex=r"\S"),
                name="wallet_adjustment_requires_reason",
            ),
        ]
