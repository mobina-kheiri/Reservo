from django.db import connection
from django.http import JsonResponse


def health_check(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        db_ok = True
    except Exception:  # noqa: BLE001 -- any failure means "unhealthy"
        db_ok = False

    payload = {
        "status": "ok" if db_ok else "error",
        "database": "ok" if db_ok else "error",
    }
    status_code = 200 if db_ok else 503
    return JsonResponse(payload, status=status_code)
