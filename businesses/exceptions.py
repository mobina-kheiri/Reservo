class TimeSlotError(Exception):
    """Base for time-slot business errors, independent of HTTP."""

    code = "time_slot_error"
    message = "The time slot operation could not be completed."

    def __init__(self):
        super().__init__(self.message)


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
