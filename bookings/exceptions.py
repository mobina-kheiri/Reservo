class SlotUnavailableError(Exception):
    """The slot is no longer available when booking is attempted."""

    code = "slot_unavailable"
    message = "This time slot is not available."

    def __init__(self):
        super().__init__(self.message)
