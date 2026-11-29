class ContentSecurityPolicyMiddleware:
    """Add the Content-Security-Policy header (settings.CONTENT_SECURITY_POLICY)
    to every response that doesn't set its own. An empty policy turns it off."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        from django.conf import settings

        policy = settings.CONTENT_SECURITY_POLICY
        if policy and "Content-Security-Policy" not in response:
            response["Content-Security-Policy"] = policy
        return response
