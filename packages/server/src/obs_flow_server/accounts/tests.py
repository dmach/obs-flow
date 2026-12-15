import os
import runpy
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from authlib.integrations.django_client import DjangoOAuth2App
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

from .helpers import generate_secure_token, get_authenticated_user
from .models import Group, Token, User, UserGroup
from .workflows import OIDCLoginRejected, oidc_login


class UserModelTests(TestCase):
    def test_user_creation_with_local_account(self):
        user = User.objects.create_user(
            username="TestUser",
            password="password123",
            is_local_account=True
        )
        self.assertTrue(user.is_local_account)
        self.assertIsNone(user.oidc_sub)
        self.assertEqual(user.username_lower, "testuser")
        self.assertTrue(user.check_password("password123"))
        self.assertIsNotNone(user.password)

    def test_user_creation_external_account(self):
        user = User.objects.create_user(
            username="ExtUser",
            is_local_account=False,
            oidc_sub="auth0|123456"
        )
        self.assertFalse(user.is_local_account)
        self.assertEqual(user.oidc_sub, "auth0|123456")
        self.assertEqual(user.username_lower, "extuser")
        self.assertFalse(user.has_usable_password())
        self.assertIsNone(user.password)

    def test_external_account_cannot_have_password(self):
        with self.assertRaises(IntegrityError):
            User.objects.create_user(
                username="ExtUserWithPass",
                password="password123",
                is_local_account=False
            )

    def test_username_lower_is_automatic(self):
        user = User.objects.create_user(username="CamelCaseUser", is_local_account=False)
        self.assertEqual(user.username_lower, "camelcaseuser")

        user.username = "NEWNAME"
        user.save()

        user.refresh_from_db()
        self.assertEqual(user.username_lower, "newname")


class GroupModelTests(TestCase):
    def test_group_name_lower_is_automatic(self):
        group = Group.objects.create(name="AdminGroup")
        self.assertEqual(group.name_lower, "admingroup")

        group.name = "NEWGROUP"
        group.save()

        group.refresh_from_db()
        self.assertEqual(group.name_lower, "newgroup")

    def test_group_is_active_by_default(self):
        group = Group.objects.create(name="NewGroup")
        self.assertTrue(group.is_active)

    def test_groups_can_share_email(self):
        Group.objects.create(name="team-a", email="team@example.com")
        Group.objects.create(name="team-b", email="team@example.com")
        self.assertEqual(Group.objects.filter(email="team@example.com").count(), 2)


class AuthViewsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser",
            password="password123",
            is_local_account=True
        )

    @override_settings(AUTH_LOCAL_ENABLED=True, AUTH_OIDC_ENABLED=False)
    def test_login_modal_local_only(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/login_modal.html")
        self.assertTrue(response.context["auth_local_enabled"])
        self.assertFalse(response.context["auth_oidc_enabled"])
        # Since OIDC is disabled, local form should be shown directly
        self.assertContains(response, 'name="username"')
        self.assertNotContains(response, "Login with SSO")

    @override_settings(AUTH_LOCAL_ENABLED=False, AUTH_OIDC_ENABLED=True)
    def test_login_modal_oidc_only(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["auth_local_enabled"])
        self.assertTrue(response.context["auth_oidc_enabled"])
        self.assertContains(response, "Login with SSO")
        self.assertNotContains(response, 'name="username"')

    @override_settings(AUTH_LOCAL_ENABLED=True, AUTH_OIDC_ENABLED=True)
    def test_login_modal_both_enabled(self):
        response = self.client.get(reverse("login"))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["auth_local_enabled"])
        self.assertTrue(response.context["auth_oidc_enabled"])
        self.assertContains(response, "Login with SSO")
        # Both SSO and Local tabs are rendered
        self.assertContains(response, 'id="tab-sso"')
        self.assertContains(response, 'id="tab-local"')
        self.assertContains(response, 'name="username"')

    def test_local_login_form_partial(self):
        response = self.client.get(reverse("local_login_form"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/partials/local_login_form.html")
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')

    def test_successful_login_and_logout(self):
        # Login
        response = self.client.post(reverse("login"), {
            "username": "testuser",
            "password": "password123",
            "next": "/git-mappings/"
        })
        self.assertRedirects(response, "/git-mappings/")

        # Logout
        response = self.client.post(reverse("logout"))
        self.assertRedirects(response, "/")

    def test_htmx_logout_redirects_via_header(self):
        # Login first
        self.client.login(username="testuser", password="password123")
        # Logout via HTMX
        response = self.client.post(reverse("logout"), HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["HX-Redirect"], "/")

    def test_default_login_redirects_to_home(self):
        # Login without next parameter
        response = self.client.post(reverse("login"), {
            "username": "testuser",
            "password": "password123",
        })
        self.assertRedirects(response, "/")

    def test_login_links_contain_next_parameter(self):
        # Get home page
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        # Login links should contain ?next=/
        self.assertContains(response, 'href="/accounts/login/?next=/"')

    def test_local_login_with_external_user_does_not_crash(self):
        # Create external user (password is None)
        User.objects.create_user(
            username="extuser",
            is_local_account=False,
            oidc_sub="auth0|123456"
        )
        # Attempt local login with external user's username
        response = self.client.post(reverse("login"), {
            "username": "extuser",
            "password": "somepassword",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], None, "Please enter a correct username and password. Note that both fields may be case-sensitive.")


class TokenTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tokenuser",
            password="password123",
            is_local_account=True
        )
        # Ensure admin user exists for fallback test
        User.objects.get_or_create(username="admin", defaults={"is_local_account": True})

    def test_token_generation_and_hashing(self):
        raw_token, last_eight, token_hash = generate_secure_token()
        self.assertTrue(raw_token.startswith("flow-"))
        self.assertEqual(len(raw_token), 69)
        self.assertEqual(last_eight, raw_token[-8:])
        self.assertEqual(len(token_hash), 64)

    def test_token_webui_flow(self):
        self.client.login(username="tokenuser", password="password123")

        # 1. View token list (should be empty)
        response = self.client.get(reverse("token_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You don't have any active personal access tokens yet.")

        # 2. Create a new token
        response = self.client.post(reverse("token_list"), {
            "action": "create",
            "description": "My Test Token",
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Token Generated Successfully!")
        self.assertContains(response, "My Test Token")

        # Verify token was created in DB
        token = Token.objects.get(user=self.user)
        self.assertEqual(token.description, "My Test Token")
        self.assertEqual(len(token.last_eight), 8)

        # 3. View token list again (raw token should NOT be displayed anymore)
        response = self.client.get(reverse("token_list"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Token Generated Successfully!")
        self.assertContains(response, f"flow-...{token.last_eight}")

        # 4. Revoke the token
        response = self.client.post(reverse("token_list"), {
            "action": "delete",
            "token_id": token.id,
        })
        self.assertRedirects(response, reverse("token_list"))
        self.assertFalse(Token.objects.filter(user=self.user).exists())

    def test_api_token_authentication(self):
        raw_token, last_eight, token_hash = generate_secure_token()
        token = Token.objects.create(
            user=self.user,
            last_eight=last_eight,
            token_hash=token_hash,
            description="API Test Token",
        )

        # Authenticate with valid token
        auth_header = f"Bearer {raw_token}"
        request = {"headers": {"authorization": auth_header}}
        authenticated_user = get_authenticated_user(request)
        self.assertEqual(authenticated_user, self.user)

        # Verify last_used_at was updated
        token.refresh_from_db()
        self.assertIsNotNone(token.last_used_at)

        # Authenticate with invalid token
        with self.assertRaises(ValueError):
            get_authenticated_user({"headers": {"authorization": "Bearer invalid-token"}})

        # Authenticate with invalid header format
        with self.assertRaises(ValueError):
            get_authenticated_user({"headers": {"authorization": "invalid-format"}})

        # Authenticate with no header (should raise ValueError)
        with self.assertRaises(ValueError):
            get_authenticated_user({"headers": {}})


class UserPreferencesTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="prefuser",
            password="password123",
            is_local_account=True
        )

    def test_default_preferences(self):
        # Accessing properties should return defaults if no preferences object exists
        self.assertEqual(self.user.theme_preference, "auto")
        self.assertEqual(self.user.font_size_preference, 14)

    def test_preferences_creation_and_update(self):
        self.client.login(username="prefuser", password="password123")

        # GET preferences page (should create preferences object)
        response = self.client.get(reverse("preferences"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "accounts/preferences.html")

        from accounts.models import UserPreferences
        self.assertTrue(UserPreferences.objects.filter(user=self.user).exists())
        prefs = UserPreferences.objects.get(user=self.user)
        self.assertEqual(prefs.theme, "auto")
        self.assertEqual(prefs.font_size, 14)
        self.assertEqual(prefs.page_size, 100)

        # POST valid preferences update
        response = self.client.post(reverse("preferences"), {
            "theme": "dark",
            "font_size": 16,
            "page_size": 200,
        })
        self.assertRedirects(response, reverse("preferences"))

        prefs.refresh_from_db()
        self.assertEqual(prefs.theme, "dark")
        self.assertEqual(prefs.font_size, 16)
        self.assertEqual(prefs.page_size, 200)
        self.assertEqual(self.user.theme_preference, "dark")
        self.assertEqual(self.user.font_size_preference, 16)
        self.assertEqual(self.user.page_size, 200)

    def test_preferences_validation(self):
        self.client.login(username="prefuser", password="password123")

        # POST invalid font size (too small)
        response = self.client.post(reverse("preferences"), {
            "theme": "light",
            "font_size": 10,
            "page_size": 100,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "font_size", "Font size must be between 12 and 20.")

        # POST invalid font size (too large)
        response = self.client.post(reverse("preferences"), {
            "theme": "light",
            "font_size": 22,
            "page_size": 100,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "font_size", "Font size must be between 12 and 20.")

        # POST invalid page size (too small)
        response = self.client.post(reverse("preferences"), {
            "theme": "light",
            "font_size": 14,
            "page_size": 50,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "page_size", "Page size must be between 100 and 1000.")

        # POST invalid page size (too large)
        response = self.client.post(reverse("preferences"), {
            "theme": "light",
            "font_size": 14,
            "page_size": 2000,
        })
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context["form"], "page_size", "Page size must be between 100 and 1000.")



def oidc_claims(**overrides):
    claims = {
        "sub": "sub-alice",
        "preferred_username": "alice",
        "name": "Alice Example",
        "email": "alice@example.invalid",
        "groups": ["group1", "group2"],
    }
    claims.update(overrides)
    return claims


def group_names(user):
    return sorted(user_group.group.name for user_group in user.user_groups.all())


class OIDCLoginWorkflowTests(TestCase):
    def test_first_login_creates_external_user(self):
        user = oidc_login(oidc_claims(), sync_groups=False)
        self.assertEqual(user.username, "alice")
        self.assertEqual(user.oidc_sub, "sub-alice")
        self.assertEqual(user.full_name, "Alice Example")
        self.assertEqual(user.email, "alice@example.invalid")
        self.assertFalse(user.is_local_account)
        self.assertIsNone(user.password)

    def test_later_login_matches_by_sub_and_keeps_username(self):
        first = oidc_login(oidc_claims(), sync_groups=False)
        user = oidc_login(oidc_claims(preferred_username="renamed", name="Alice Renamed"), sync_groups=False)
        self.assertEqual(user.pk, first.pk)
        self.assertEqual(user.username, "alice")
        self.assertEqual(user.full_name, "Alice Renamed")
        self.assertEqual(User.objects.count(), 1)

    def test_first_login_links_external_user_case_insensitively(self):
        existing = User.objects.create_user(username="Alice", is_local_account=False)
        user = oidc_login(oidc_claims(), sync_groups=False)
        self.assertEqual(user.pk, existing.pk)
        self.assertEqual(user.username, "Alice")
        self.assertEqual(user.oidc_sub, "sub-alice")

    def test_first_login_rejects_local_account(self):
        local = User.objects.create_user(username="alice", password="password123", is_local_account=True)
        with self.assertRaises(OIDCLoginRejected):
            oidc_login(oidc_claims(), sync_groups=False)
        local.refresh_from_db()
        self.assertIsNone(local.oidc_sub)

    def test_first_login_rejects_account_linked_to_another_sub(self):
        User.objects.create_user(username="alice", is_local_account=False, oidc_sub="sub-other")
        with self.assertRaises(OIDCLoginRejected):
            oidc_login(oidc_claims(), sync_groups=False)

    def test_missing_sub_is_rejected(self):
        with self.assertRaises(OIDCLoginRejected):
            oidc_login(oidc_claims(sub=""), sync_groups=False)

    def test_missing_username_is_rejected(self):
        with self.assertRaises(OIDCLoginRejected):
            oidc_login(oidc_claims(preferred_username=""), sync_groups=False)
        self.assertFalse(User.objects.exists())

    def test_email_used_by_another_user_is_not_stored(self):
        User.objects.create_user(username="bob", email="ALICE@example.invalid", is_local_account=False)
        user = oidc_login(oidc_claims(), sync_groups=False)
        self.assertIsNone(user.email)

    def test_email_never_matches_users(self):
        bob = User.objects.create_user(username="bob", email="alice@example.invalid", is_local_account=False)
        user = oidc_login(oidc_claims(), sync_groups=False)
        self.assertNotEqual(user.pk, bob.pk)
        bob.refresh_from_db()
        self.assertIsNone(bob.oidc_sub)

    def test_groups_ignored_without_sync(self):
        user = oidc_login(oidc_claims(), sync_groups=False)
        self.assertEqual(group_names(user), [])
        self.assertFalse(Group.objects.exists())

    def test_groups_reconciled_with_sync(self):
        Group.objects.create(name="Group1")
        stale = Group.objects.create(name="stale")
        user = oidc_login(oidc_claims(groups=[]), sync_groups=True)
        UserGroup.objects.create(user=user, group=stale)

        user = oidc_login(oidc_claims(), sync_groups=True)

        self.assertEqual(group_names(user), ["Group1", "group2"])
        self.assertTrue(Group.objects.filter(name="stale").exists())
        self.assertEqual(Group.objects.count(), 3)

    def test_missing_groups_claim_with_sync_is_rejected(self):
        claims = oidc_claims()
        del claims["groups"]
        with self.assertRaises(OIDCLoginRejected):
            oidc_login(claims, sync_groups=True)
        self.assertFalse(User.objects.exists())


OIDC_SETTINGS = {
    "OIDC_RP_CLIENT_ID": "obs-flow-test",
    "OIDC_RP_CLIENT_SECRET": "secret",
    "OIDC_OP_DISCOVERY_URL": "https://idp.example.invalid/.well-known/openid-configuration",
}

OIDC_DISCOVERY = {
    "issuer": "https://idp.example.invalid/",
    "authorization_endpoint": "https://idp.example.invalid/authorize/",
    "token_endpoint": "https://idp.example.invalid/token/",
    "userinfo_endpoint": "https://idp.example.invalid/userinfo/",
    "jwks_uri": "https://idp.example.invalid/jwks/",
}


@override_settings(
    AUTH_OIDC_ENABLED=True,
    AUTHENTICATION_BACKENDS=["django.contrib.auth.backends.ModelBackend", "accounts.backends.OIDCBackend"],
    **OIDC_SETTINGS,
)
class OIDCViewsTests(TestCase):
    """
    The login flow through Authlib, including its state and nonce checks. Only its calls to the
    provider are mocked: discovery, code exchange, ID token validation and userinfo.
    """

    def setUp(self):
        patcher = patch.object(DjangoOAuth2App, "load_server_metadata", return_value=OIDC_DISCOVERY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def start_login(self, next_url=None):
        params = {"next": next_url} if next_url else {}
        response = self.client.get(reverse("oidc_authenticate"), params)
        return parse_qs(urlparse(response["Location"]).query)["state"][0]

    def finish_login(self, state, claims, id_token_sub=None):
        id_token_claims = {"sub": claims["sub"] if id_token_sub is None else id_token_sub}
        with (
            patch.object(DjangoOAuth2App, "fetch_access_token", return_value={"id_token": "id", "access_token": "access"}),
            patch.object(DjangoOAuth2App, "parse_id_token", return_value=id_token_claims),
            patch.object(DjangoOAuth2App, "userinfo", return_value=claims),
        ):
            return self.client.get(reverse("oidc_callback"), {"code": "code", "state": state})

    def login(self, claims, **kwargs):
        return self.finish_login(self.start_login(), claims, **kwargs)

    def logged_in_user_id(self):
        return self.client.session.get("_auth_user_id")

    def test_authenticate_redirects_to_provider(self):
        response = self.client.get(reverse("oidc_authenticate"))
        self.assertEqual(response.status_code, 302)
        location = urlparse(response["Location"])
        self.assertEqual(f"{location.scheme}://{location.netloc}{location.path}", OIDC_DISCOVERY["authorization_endpoint"])
        query = parse_qs(location.query)
        self.assertEqual(query["client_id"], ["obs-flow-test"])
        self.assertEqual(query["redirect_uri"], ["http://testserver/oidc/callback/"])
        self.assertEqual(query["scope"], ["openid email profile"])
        self.assertIn("nonce", query)

    @override_settings(AUTH_OIDC_ENABLED=False)
    def test_urls_answer_404_when_disabled(self):
        self.assertEqual(self.client.get(reverse("oidc_authenticate")).status_code, 404)
        self.assertEqual(self.client.get(reverse("oidc_callback")).status_code, 404)

    @override_settings(AUTH_LOCAL_ENABLED=False)
    def test_login_modal_links_to_oidc(self):
        response = self.client.get(reverse("login"), {"next": "/pull-requests/"})
        self.assertContains(response, f'href="{reverse("oidc_authenticate")}?next=/pull-requests/"')

    @override_settings(GROUP_SYNC_SOURCE="obs")
    def test_login_with_obs_group_source(self):
        response = self.login(oidc_claims())
        user = User.objects.get(oidc_sub="sub-alice")
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)
        self.assertEqual(self.logged_in_user_id(), str(user.pk))
        self.assertEqual(group_names(user), [])

    @override_settings(GROUP_SYNC_SOURCE="oidc")
    def test_login_with_oidc_group_source(self):
        self.login(oidc_claims())
        user = User.objects.get(oidc_sub="sub-alice")
        self.assertEqual(self.logged_in_user_id(), str(user.pk))
        self.assertEqual(group_names(user), ["group1", "group2"])

    def test_login_returns_to_next(self):
        state = self.start_login(next_url="/pull-requests/")
        response = self.finish_login(state, oidc_claims())
        self.assertRedirects(response, "/pull-requests/", fetch_redirect_response=False)

    def test_login_ignores_next_on_another_host(self):
        state = self.start_login(next_url="https://elsewhere.example.invalid/")
        response = self.finish_login(state, oidc_claims())
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)

    def test_rejected_login_shows_error(self):
        User.objects.create_user(username="alice", password="password123", is_local_account=True)
        response = self.login(oidc_claims())
        self.assertIsNone(self.logged_in_user_id())
        self.assertRedirects(response, reverse("home"), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("home")), "cannot be used through single sign-on")

    def test_inactive_user_is_not_logged_in(self):
        User.objects.create_user(username="alice", is_local_account=False, oidc_sub="sub-alice", is_active=False)
        self.login(oidc_claims())
        self.assertIsNone(self.logged_in_user_id())
        self.assertContains(self.client.get(reverse("home")), "is disabled")

    def test_userinfo_sub_must_match_id_token(self):
        self.login(oidc_claims(), id_token_sub="sub-other")
        self.assertIsNone(self.logged_in_user_id())
        self.assertFalse(User.objects.exists())
        self.assertContains(self.client.get(reverse("home")), "Single sign-on failed")

    def test_callback_without_login_state_fails(self):
        self.finish_login("forged-state", oidc_claims())
        self.assertIsNone(self.logged_in_user_id())
        self.assertFalse(User.objects.exists())
        self.assertContains(self.client.get(reverse("home")), "Single sign-on failed")

    def test_provider_error_fails(self):
        state = self.start_login()
        self.client.get(reverse("oidc_callback"), {"error": "access_denied", "state": state})
        self.assertIsNone(self.logged_in_user_id())
        self.assertContains(self.client.get(reverse("home")), "Single sign-on failed")


SETTINGS_FILE = Path(__file__).resolve().parent.parent / "obs_flow_server" / "settings.py"


class AuthSettingsTests(TestCase):
    """Startup validation in settings.py, evaluated with a controlled environment."""

    def load_settings(self, **env):
        with patch.dict(os.environ, env, clear=True):
            return runpy.run_path(str(SETTINGS_FILE))

    def test_defaults(self):
        settings = self.load_settings()
        self.assertTrue(settings["AUTH_LOCAL_ENABLED"])
        self.assertFalse(settings["AUTH_OIDC_ENABLED"])
        self.assertEqual(settings["GROUP_SYNC_SOURCE"], "obs")
        self.assertEqual(settings["AUTHENTICATION_BACKENDS"], ["django.contrib.auth.backends.ModelBackend"])

    def test_oidc_enabled(self):
        settings = self.load_settings(AUTH_OIDC_ENABLED="true", GROUP_SYNC_SOURCE="oidc", **OIDC_SETTINGS)
        self.assertIn("accounts.backends.OIDCBackend", settings["AUTHENTICATION_BACKENDS"])
        self.assertEqual(settings["GROUP_SYNC_SOURCE"], "oidc")

    def test_oidc_enabled_requires_provider_settings(self):
        env = dict(OIDC_SETTINGS)
        del env["OIDC_RP_CLIENT_SECRET"]
        del env["OIDC_OP_DISCOVERY_URL"]
        with self.assertRaisesRegex(ValueError, "OIDC_RP_CLIENT_SECRET, OIDC_OP_DISCOVERY_URL"):
            self.load_settings(AUTH_OIDC_ENABLED="true", **env)

    def test_oidc_group_source_requires_oidc_login(self):
        with self.assertRaisesRegex(ValueError, "requires AUTH_OIDC_ENABLED"):
            self.load_settings(GROUP_SYNC_SOURCE="oidc")

    def test_invalid_group_source(self):
        with self.assertRaisesRegex(ValueError, "must be 'obs' or 'oidc'"):
            self.load_settings(GROUP_SYNC_SOURCE="ldap")
