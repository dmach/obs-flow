import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

from .helpers import generate_secure_token, get_authenticated_user
from .models import Group, Token, User, UserGroup
from .workflows import ObsGroupsError, sync_obs_groups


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



def obs_group_xml(title, members=(), email=None, maintainers=()):
    lines = ["<group>", f"  <title>{title}</title>"]
    if email is not None:
        lines.append(f"  <email>{email}</email>")
    lines += [f'  <maintainer userid="{login}"/>' for login in maintainers]
    lines.append("  <person>")
    lines += [f'    <person userid="{login}"/>' for login in members]
    lines += ["  </person>", "</group>"]
    return "\n".join(lines)


class SyncObsGroupsTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def write_download(self, groups, announced=None, fmt="1"):
        """groups: {title: xml}. Writes MANIFEST, groups.xml and one file per group."""
        count = len(groups) if announced is None else announced
        (self.dir / "MANIFEST").write_text(
            f"format={fmt}\nsource=osc\napiurl=https://api.example.com\n"
            f"fetched_at=2026-12-14T00:00:00Z\ngroups={count}\n"
        )
        entries = "".join(f'<entry name="{title}"/>' for title in groups)
        (self.dir / "groups.xml").write_text(f'<directory count="{count}">{entries}</directory>')
        for title, xml in groups.items():
            (self.dir / f"group-{title}.xml").write_text(xml)

    def members(self, name):
        return set(UserGroup.objects.filter(group__name=name).values_list("user__username", flat=True))

    def test_creates_groups_users_and_members(self):
        self.write_download({
            "team-a": obs_group_xml("team-a", ["alice", "Bob"], email="a@example.com"),
            "team-b": obs_group_xml("team-b", ["alice"]),
        })

        result = sync_obs_groups(self.dir)

        self.assertEqual(result.synced, ["team-a", "team-b"])
        self.assertEqual(result.failed, {})
        self.assertEqual(self.members("team-a"), {"alice", "Bob"})
        self.assertEqual(self.members("team-b"), {"alice"})
        self.assertEqual(Group.objects.get(name="team-a").email, "a@example.com")
        bob = User.objects.get(username="Bob")
        self.assertFalse(bob.is_local_account)
        self.assertIsNone(bob.password)

    def test_missing_or_empty_email_is_null(self):
        self.write_download({
            "no-email": obs_group_xml("no-email"),
            "empty-email": obs_group_xml("empty-email", email=""),
        })

        sync_obs_groups(self.dir)

        self.assertIsNone(Group.objects.get(name="no-email").email)
        self.assertIsNone(Group.objects.get(name="empty-email").email)

    def test_groups_may_share_email(self):
        self.write_download({
            "team-a": obs_group_xml("team-a", email="team@example.com"),
            "team-b": obs_group_xml("team-b", email="team@example.com"),
        })

        result = sync_obs_groups(self.dir)

        self.assertEqual(result.failed, {})
        self.assertEqual(Group.objects.filter(email="team@example.com").count(), 2)

    def test_second_run_changes_nothing(self):
        self.write_download({"team-a": obs_group_xml("team-a", ["alice", "bob"])})
        sync_obs_groups(self.dir)
        memberships = set(UserGroup.objects.values_list("id", flat=True))

        result = sync_obs_groups(self.dir)

        self.assertEqual(result.failed, {})
        self.assertEqual(result.disabled, [])
        self.assertEqual(set(UserGroup.objects.values_list("id", flat=True)), memberships)
        self.assertEqual(User.objects.count(), 2)

    def test_members_added_and_removed(self):
        self.write_download({"team-a": obs_group_xml("team-a", ["alice", "bob"])})
        sync_obs_groups(self.dir)
        self.write_download({"team-a": obs_group_xml("team-a", ["bob", "carol"])})

        sync_obs_groups(self.dir)

        self.assertEqual(self.members("team-a"), {"bob", "carol"})
        self.assertTrue(User.objects.filter(username="alice").exists())

    def test_users_matched_case_insensitively(self):
        User.objects.create_user(username="Alice", is_local_account=False)
        Group.objects.create(name="Team-A")
        self.write_download({"team-a": obs_group_xml("team-a", ["alice"])})

        sync_obs_groups(self.dir)

        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Group.objects.count(), 1)
        self.assertEqual(self.members("team-a"), {"Alice"})

    def test_maintainers_are_ignored(self):
        self.write_download({"team-a": obs_group_xml("team-a", ["alice"], maintainers=["boss"])})

        sync_obs_groups(self.dir)

        self.assertEqual(self.members("team-a"), {"alice"})
        self.assertFalse(User.objects.filter(username="boss").exists())

    def test_absent_group_disabled_and_reenabled(self):
        Group.objects.create(name="gone")
        self.write_download({"team-a": obs_group_xml("team-a")})

        result = sync_obs_groups(self.dir)

        self.assertEqual(result.disabled, ["gone"])
        self.assertFalse(Group.objects.get(name="gone").is_active)

        self.write_download({"team-a": obs_group_xml("team-a"), "gone": obs_group_xml("gone")})
        sync_obs_groups(self.dir)

        self.assertTrue(Group.objects.get(name="gone").is_active)

    def test_inconsistent_download_disables_nothing(self):
        Group.objects.create(name="gone")
        self.write_download({"team-a": obs_group_xml("team-a")}, announced=2)

        result = sync_obs_groups(self.dir)

        self.assertIsNotNone(result.disabling_skipped)
        self.assertTrue(Group.objects.get(name="gone").is_active)
        self.assertEqual(result.synced, ["team-a"])

    def test_empty_download_disables_nothing(self):
        Group.objects.create(name="gone")
        self.write_download({})

        result = sync_obs_groups(self.dir)

        self.assertIsNotNone(result.disabling_skipped)
        self.assertTrue(Group.objects.get(name="gone").is_active)

    def test_failed_group_does_not_stop_the_others(self):
        self.write_download({
            "broken": "<group><title>broken",
            "renamed": obs_group_xml("other"),
            "team-a": obs_group_xml("team-a", ["alice"]),
        })

        result = sync_obs_groups(self.dir)

        self.assertEqual(result.synced, ["team-a"])
        self.assertEqual(set(result.failed), {"broken", "renamed"})
        self.assertEqual(self.members("team-a"), {"alice"})
        self.assertFalse(Group.objects.filter(name__in=["broken", "other"]).exists())

    def test_unsafe_title_is_rejected(self):
        self.write_download({"team-a": obs_group_xml("team-a")})
        (self.dir / "groups.xml").write_text(
            '<directory count="2"><entry name="team-a"/><entry name="../x"/></directory>'
        )

        result = sync_obs_groups(self.dir)

        self.assertIn("../x", result.failed)

    def test_unknown_format_rejected(self):
        self.write_download({"team-a": obs_group_xml("team-a")}, fmt="2")

        with self.assertRaises(ObsGroupsError):
            sync_obs_groups(self.dir)
        self.assertFalse(Group.objects.exists())

    def test_missing_manifest_rejected(self):
        with self.assertRaises(ObsGroupsError):
            sync_obs_groups(self.dir)

    def test_command_succeeds(self):
        self.write_download({"team-a": obs_group_xml("team-a", ["alice"])})
        out = StringIO()

        call_command("sync_obs_groups", str(self.dir), stdout=out, stderr=StringIO())

        self.assertIn("Synced 1 group(s), 0 failed, 0 disabled.", out.getvalue())

    def test_command_fails_when_a_group_fails(self):
        self.write_download({"broken": "<group>", "team-a": obs_group_xml("team-a")})
        err = StringIO()

        with self.assertRaises(CommandError):
            call_command("sync_obs_groups", str(self.dir), stdout=StringIO(), stderr=err)
        self.assertIn("Group broken not synced", err.getvalue())
        self.assertTrue(Group.objects.filter(name="team-a").exists())
