import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login
from django.contrib.auth.views import LoginView, LogoutView
from django.views.generic import TemplateView
from django.contrib.auth.forms import AuthenticationForm
from django.http import Http404, HttpResponse
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_http_methods
from accounts.models import Token, UserPreferences
from accounts.helpers import generate_secure_token
from accounts.forms import PreferencesForm
from accounts.oidc import OIDC_CLIENT_ERRORS, oidc_client

logger = logging.getLogger(__name__)

OIDC_NEXT_SESSION_KEY = "oidc_login_next"
OIDC_FAILED_MESSAGE = "Single sign-on failed. Try again, or contact an administrator if it keeps failing."


class LoginModalView(LoginView):
    template_name = "accounts/login_modal.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        is_htmx = bool(self.request.headers.get("HX-Request"))
        context["auth_local_enabled"] = settings.AUTH_LOCAL_ENABLED
        context["auth_oidc_enabled"] = settings.AUTH_OIDC_ENABLED
        context["is_htmx"] = is_htmx
        context["extends_template"] = "partials/empty.html" if is_htmx else "base.html"
        return context


class LocalLoginFormView(TemplateView):
    template_name = "accounts/partials/local_login_form.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form"] = AuthenticationForm()
        context["next"] = self.request.GET.get("next", "")
        context["is_htmx"] = bool(self.request.headers.get("HX-Request"))
        return context


class CustomLogoutView(LogoutView):
    def post(self, request, *args, **kwargs):
        if request.headers.get("HX-Request"):
            from django.contrib.auth import logout
            logout(request)
            redirect_url = self.get_success_url()
            response = HttpResponse()
            response["HX-Redirect"] = redirect_url
            return response
        return super().post(request, *args, **kwargs)


def require_oidc_enabled():
    """The OIDC urls are always routed; they answer 404 while OIDC login is disabled."""
    if not settings.AUTH_OIDC_ENABLED:
        raise Http404


@require_GET
def oidc_authenticate(request):
    """Redirects to the provider's login page; the provider sends the user back to `oidc_callback`."""
    require_oidc_enabled()
    next_url = request.GET.get("next", "")
    if url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        request.session[OIDC_NEXT_SESSION_KEY] = next_url
    else:
        request.session.pop(OIDC_NEXT_SESSION_KEY, None)
    try:
        return oidc_client().authorize_redirect(request, request.build_absolute_uri(reverse("oidc_callback")))
    except OIDC_CLIENT_ERRORS as error:
        logger.warning("OIDC login could not start: %s", error)
        messages.error(request, OIDC_FAILED_MESSAGE)
        return redirect("home")


@require_GET
def oidc_callback(request):
    """
    Completes an OIDC login: exchanges the code, validates the ID token, fetches the userinfo
    claims and logs in the user that `OIDCBackend` returns for them.
    """
    require_oidc_enabled()
    client = oidc_client()
    try:
        token = client.authorize_access_token(request)
        claims = dict(client.userinfo(token=token))
    except OIDC_CLIENT_ERRORS as error:
        logger.warning("OIDC login failed: %s", error)
        messages.error(request, OIDC_FAILED_MESSAGE)
        return redirect("home")

    id_token_claims = token.get("userinfo") or {}
    if not claims.get("sub") or claims.get("sub") != id_token_claims.get("sub"):
        logger.warning("OIDC login failed: the userinfo sub does not match the ID token sub")
        messages.error(request, OIDC_FAILED_MESSAGE)
        return redirect("home")

    next_url = request.session.pop(OIDC_NEXT_SESSION_KEY, None)
    user = authenticate(request, oidc_claims=claims)
    if user is None:
        return redirect("home")
    login(request, user)
    return redirect(next_url or settings.LOGIN_REDIRECT_URL)


@login_required
@require_http_methods(["GET", "POST"])
def token_list(request):
    new_token = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create":
            description = request.POST.get("description", "").strip()
            raw_token, last_eight, token_hash = generate_secure_token()
            Token.objects.create(
                user=request.user,
                last_eight=last_eight,
                token_hash=token_hash,
                description=description or None,
            )
            new_token = raw_token
        elif action == "delete":
            token_id = request.POST.get("token_id")
            if token_id:
                Token.objects.filter(user=request.user, id=token_id).delete()
            return redirect("token_list")

    tokens = Token.objects.filter(user=request.user).order_by("-created_at")
    return render(request, "accounts/tokens.html", {
        "tokens": tokens,
        "new_token": new_token,
    })


@login_required
@require_http_methods(["GET", "POST"])
def preferences(request):
    user_prefs, created = UserPreferences.objects.get_or_create(user=request.user)

    if request.method == "POST":
        form = PreferencesForm(request.POST, instance=user_prefs)
        if form.is_valid():
            form.save()
            return redirect("preferences")
    else:
        form = PreferencesForm(instance=user_prefs)

    return render(request, "accounts/preferences.html", {"form": form})

