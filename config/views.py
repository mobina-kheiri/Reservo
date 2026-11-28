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


def api_not_found(request, exception):
    from django.views.defaults import page_not_found

    if not request.path.startswith("/api/"):
        return page_not_found(request, exception)
    return JsonResponse(
        {"error": {"code": "not_found", "message": "Not found."}}, status=404
    )


def api_server_error(request):
    from django.views.defaults import server_error

    if not request.path.startswith("/api/"):
        return server_error(request)
    return JsonResponse(
        {"error": {"code": "server_error", "message": "An unexpected error occurred."}},
        status=500,
    )
