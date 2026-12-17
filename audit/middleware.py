from .context import reset_request, set_request


class AuditContextMiddleware:
    """Make the current request available to audit log signals."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = set_request(request)
        try:
            return self.get_response(request)
        finally:
            reset_request(token)
