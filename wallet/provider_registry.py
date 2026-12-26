from types import MappingProxyType


class UnsupportedProviderError(Exception):
    """The application has no trusted verifier for this provider."""


class CallbackVerificationError(Exception):
    """A provider verifier could not trust the callback message."""


# Add real provider verifiers only after their verification has been implemented.
PROVIDER_VERIFIERS = MappingProxyType({})


def get_provider_verifier(provider):
    """Select a verifier from the application's trusted registry."""
    try:
        return PROVIDER_VERIFIERS[provider]
    except (KeyError, TypeError) as exc:
        raise UnsupportedProviderError(
            "No trusted verifier for this provider."
        ) from exc
