class TimeSlotError(Exception):
    """Base for time-slot business errors, independent of HTTP."""

    code = "time_slot_error"
    message = "The time slot operation could not be completed."

    def __init__(self):
        super().__init__(self.message)


class SlotNotFoundError(TimeSlotError):
    """The requested slot no longer exists."""

    code = "slot_not_found"
    message = "This time slot does not exist."


class SlotStartNotFutureError(TimeSlotError):
    """A new or moved slot must start in the future."""

    code = "slot_start_not_future"
    message = "Start time must be in the future."


class BookedSlotUpdateError(TimeSlotError):
    """A booked time slot cannot be changed."""

    code = "booked_slot_update"
    message = "A booked time slot cannot be changed."


class SlotServiceChangeError(TimeSlotError):
    """The service of a time slot cannot be changed."""

    code = "slot_service_change"
    message = "The service of a time slot cannot be changed."


class SlotOverlapError(TimeSlotError):
    """The requested time overlaps an existing slot of this service."""

    code = "slot_overlap"
    message = "This time overlaps another time slot of the same service."


class SlotCloseNotAllowedError(TimeSlotError):
    """Only available time slots can be closed."""

    code = "slot_close_not_allowed"
    message = "Only available time slots can be closed."


class SlotReopenNotAllowedError(TimeSlotError):
    """Only closed time slots can be reopened."""

    code = "slot_reopen_not_allowed"
    message = "Only closed time slots can be reopened."


class BookedSlotDeletionError(TimeSlotError):
    """A booked time slot cannot be deleted."""

    code = "booked_slot_deletion"
    message = "A booked time slot cannot be deleted."


class SlotHistoryDeletionError(TimeSlotError):
    """This time slot has booking history and cannot be deleted."""

    code = "slot_history_deletion"
    message = "This time slot has booking history and cannot be deleted."


class ParentDeletionError(Exception):
    """A business or service cannot be deleted without losing protected data."""

    code = "parent_deletion_not_allowed"
    message = "This record cannot be deleted."

    def __init__(self):
        super().__init__(self.message)


class ServiceDeletionError(ParentDeletionError):
    code = "service_deletion_not_allowed"
    message = "A service with booked slots or booking history cannot be deleted."


class BusinessDeletionError(ParentDeletionError):
    code = "business_deletion_not_allowed"
    message = "A business with booked slots or booking history cannot be deleted."
