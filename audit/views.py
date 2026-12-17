from django.contrib.auth.signals import user_logged_in
from rest_framework.authtoken.models import Token
from rest_framework.authtoken.views import ObtainAuthToken
from rest_framework.response import Response


class AuditedObtainAuthToken(ObtainAuthToken):
    """DRF's token login, plus the user_logged_in signal (DRF doesn't send it), so it is logged
    like an admin login and updates last_login. Failed attempts are logged already:
    authenticate() sends user_login_failed.
    """

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        token, _ = Token.objects.get_or_create(user=user)
        user_logged_in.send(sender=user.__class__, request=request._request, user=user)
        return Response({"token": token.key})


obtain_auth_token = AuditedObtainAuthToken.as_view()
