from collections.abc import Mapping
from dataclasses import dataclass

from django.db import transaction
from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from wallet.callback_events import EventProcessingDecision, save_and_process_callback
from wallet.provider_registry import CallbackVerificationError, UnsupportedProviderError


@dataclass(frozen=True)
class CallbackMessage:
    body: bytes
    headers: Mapping[str, str]


@transaction.non_atomic_requests
@csrf_exempt
@require_POST
def provider_callback(request, provider):
    """Receive provider messages; authenticity belongs to the provider verifier."""
    message = CallbackMessage(body=request.body, headers=request.headers)
    try:
        decision = save_and_process_callback(provider, message)
    except UnsupportedProviderError:
        return HttpResponse(status=404)
    except CallbackVerificationError:
        return HttpResponse(status=400)
    if decision == EventProcessingDecision.PROCESSED:
        return HttpResponse(status=200)
    return HttpResponse(status=503)
