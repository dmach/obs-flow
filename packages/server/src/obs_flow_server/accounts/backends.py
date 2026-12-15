from django.conf import settings
from django.contrib import messages
from django.contrib.auth.backends import BaseBackend

from accounts.models import User
from accounts.workflows import OIDCLoginRejected, oidc_login


class OIDCBackend(BaseBackend):
    """
    Authenticates the user of an OIDC login, given the claims the provider sent.
    The claims are obtained and validated by the callback view; `oidc_login` decides the user.
    """

    def authenticate(self, request, oidc_claims=None, **kwargs):
        if oidc_claims is None:
            return None
        try:
            user = oidc_login(oidc_claims, sync_groups=settings.GROUP_SYNC_SOURCE == "oidc")
        except OIDCLoginRejected as error:
            messages.error(request, str(error))
            return None
        if not user.is_active:
            messages.error(request, f"The account '{user.username}' is disabled.")
            return None
        return user

    def get_user(self, user_id):
        return User.objects.filter(pk=user_id, is_active=True).first()
