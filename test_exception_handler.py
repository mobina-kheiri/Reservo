from config.exceptions import exception_handler


def test_unexpected_error_is_not_disguised_as_a_business_error():
    assert exception_handler(RuntimeError("unexpected failure"), {}) is None
