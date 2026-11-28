class BookingError(Exception):
    """Base for booking business errors, independent of HTTP."""

    code = "booking_error"
    message = "The booking operation could not be completed."

    def __init__(self):
        super().__init__(self.message)


class SlotUnavailableError(BookingError):
    """The slot is no longer available when booking is attempted."""

    code = "slot_unavailable"
    message = "This time slot is not available."


class SlotStartedError(BookingError):
    """The slot has already started."""

    code = "slot_started"
    message = "This time slot has already started."


class SlotAlreadyBookedError(BookingError):
    """The database refused a second active booking for the slot."""

    code = "slot_already_booked"
    message = "This time slot is already booked."


class ServiceInactiveError(BookingError):
    """The slot's service is inactive."""

    code = "service_inactive"
    message = "This service is not available."


class CancellationNotAllowedError(BookingError):
    """Only confirmed bookings can be cancelled."""

    code = "cancellation_not_allowed"
    message = "Only confirmed bookings can be cancelled."


class CancellationTooLateError(BookingError):
    """A booking cannot be cancelled after its time slot has started."""

    code = "cancellation_too_late"
    message = "A booking cannot be cancelled after its time slot has started."


class CompletionNotAllowedError(BookingError):
    """Only confirmed bookings can be completed."""

    code = "completion_not_allowed"
    message = "Only confirmed bookings can be completed."


class CompletionTooEarlyError(BookingError):
    """A booking can only be completed after its time slot has ended."""

    code = "completion_too_early"
    message = "A booking can only be completed after its time slot has ended."


class ReviewError(Exception):
    """Base for review business errors, independent of HTTP."""

    code = "review_error"
    message = "The review operation could not be completed."

    def __init__(self):
        super().__init__(self.message)


class ReviewOwnershipError(ReviewError):
    """You can only review your own bookings."""

    code = "review_ownership"
    message = "You can only review your own bookings."


class ReviewBookingNotCompletedError(ReviewError):
    """Only completed bookings can be reviewed."""

    code = "review_booking_not_completed"
    message = "Only completed bookings can be reviewed."


class ReviewAlreadyExistsError(ReviewError):
    """This booking already has a review."""

    code = "review_already_exists"
    message = "This booking already has a review."
