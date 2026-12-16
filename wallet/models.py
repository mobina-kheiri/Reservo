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
        permissions = [("adjust_wallet_balance", "Can adjust wallet balances")]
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


class BalanceChangeRequest(models.Model):
    class Status(models.TextChoices):
        PROCESSING = "processing", "Processing"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="balance_change_requests",
    )
    wallet = models.ForeignKey(
        Wallet, on_delete=models.PROTECT, related_name="balance_change_requests"
    )
    key = models.CharField(max_length=255)
    type = models.CharField(max_length=20, choices=WalletTransaction.Type.choices)
    amount = models.BigIntegerField(help_text="Signed amount in whole toman.")
    booking = models.ForeignKey(
        "bookings.Booking",
        on_delete=models.PROTECT,
        related_name="balance_change_requests",
        null=True,
        blank=True,
    )
    reason = models.TextField(blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PROCESSING
    )
    result_transaction = models.OneToOneField(
        WalletTransaction,
        on_delete=models.PROTECT,
        related_name="change_request",
        null=True,
        blank=True,
    )
    error_code = models.CharField(max_length=100, blank=True)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["actor", "key"], name="balance_request_actor_key_unique"
            ),
            models.CheckConstraint(
                condition=models.Q(key__regex=r"\S"),
                name="balance_request_key_not_blank",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status="processing",
                        result_transaction__isnull=True,
                        error_code="",
                        error_message="",
                    )
                    | models.Q(
                        status="succeeded",
                        result_transaction__isnull=False,
                        error_code="",
                        error_message="",
                    )
                    | models.Q(
                        status="failed",
                        result_transaction__isnull=True,
                        error_code__regex=r"\S",
                        error_message__regex=r"\S",
                    )
                ),
                name="balance_request_status_matches_result",
            ),
        ]
