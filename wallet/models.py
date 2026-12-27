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


class TopUp(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    class Provider(models.TextChoices):
        SIMULATED = "simulated", "Simulated"

    wallet = models.ForeignKey(Wallet, on_delete=models.PROTECT, related_name="top_ups")
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="initiated_top_ups",
        null=True,
        blank=True,
    )
    idempotency_key = models.CharField(max_length=255, null=True, blank=True)
    provider_request_key = models.UUIDField(unique=True, null=True, blank=True)
    amount = models.BigIntegerField(help_text="Requested amount in whole toman.")
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING
    )
    provider = models.CharField(max_length=20, choices=Provider.choices)
    provider_reference = models.CharField(max_length=255, null=True, blank=True)
    wallet_transaction = models.OneToOneField(
        WalletTransaction,
        on_delete=models.PROTECT,
        related_name="top_up",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if self.wallet_transaction_id:
            entry = self.wallet_transaction
            if (
                entry.wallet_id != self.wallet_id
                or entry.amount != self.amount
                or entry.type != WalletTransaction.Type.TOP_UP
            ):
                raise ValidationError(
                    {
                        "wallet_transaction": "The transaction must be a top-up for the same wallet and amount."
                    }
                )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(initiated_by__isnull=True, idempotency_key__isnull=True)
                    | models.Q(
                        initiated_by__isnull=False,
                        idempotency_key__isnull=False,
                        idempotency_key__regex=r"\S",
                    )
                ),
                name="top_up_initiator_key_together",
            ),
            models.UniqueConstraint(
                fields=["initiated_by", "idempotency_key"],
                name="top_up_initiator_key_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="top_up_amount_positive"
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(
                        status__in=["pending", "failed"],
                        wallet_transaction__isnull=True,
                    )
                    | models.Q(status="completed", wallet_transaction__isnull=False)
                ),
                name="top_up_status_matches_transaction",
            ),
            models.CheckConstraint(
                condition=models.Q(provider_reference__isnull=True)
                | models.Q(provider_reference__regex=r"\S"),
                name="top_up_reference_not_blank",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_reference"],
                name="top_up_provider_reference_unique",
            ),
        ]


class VerifiedCallbackEvent(models.Model):
    class ProcessingStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSED = "processed", "Processed"
        REVIEW = "review", "Review"

    class PaymentStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    provider = models.CharField(max_length=20, choices=TopUp.Provider.choices)
    event_id = models.CharField(max_length=255)
    payment_reference = models.CharField(max_length=255)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices)
    original_amount = models.CharField(max_length=255)
    original_unit = models.CharField(max_length=50)
    amount_toman = models.BigIntegerField(null=True, blank=True)
    processing_status = models.CharField(
        max_length=20,
        choices=ProcessingStatus.choices,
        default=ProcessingStatus.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["provider", "event_id"],
                name="callback_event_provider_id_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    provider__regex=r"\S",
                    event_id__regex=r"\S",
                    payment_reference__regex=r"\S",
                    original_amount__regex=r"\S",
                    original_unit__regex=r"\S",
                ),
                name="callback_event_fields_nonblank",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    payment_status__in=["pending", "succeeded", "failed"]
                ),
                name="callback_event_payment_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    processing_status__in=["pending", "processed", "review"]
                ),
                name="callback_event_processing_valid",
            ),
        ]


class CallbackEventConflict(models.Model):
    original_event = models.ForeignKey(
        VerifiedCallbackEvent, on_delete=models.PROTECT, related_name="conflicts"
    )
    payment_reference = models.CharField(max_length=255)
    payment_status = models.CharField(
        max_length=20, choices=VerifiedCallbackEvent.PaymentStatus.choices
    )
    original_amount = models.CharField(max_length=255)
    original_unit = models.CharField(max_length=50)
    amount_toman = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    payment_reference__regex=r"\S",
                    original_amount__regex=r"\S",
                    original_unit__regex=r"\S",
                ),
                name="callback_conflict_fields_nonblank",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    payment_status__in=["pending", "succeeded", "failed"]
                ),
                name="callback_conflict_status_valid",
            ),
        ]
