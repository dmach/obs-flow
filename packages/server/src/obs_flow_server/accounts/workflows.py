"""Accounts: building blocks first, multi-entity procedures last."""

from django.db import transaction

from accounts.models import Group, User, UserGroup


class OIDCLoginRejected(Exception):
    """An OIDC login that must not proceed. The message is shown to the user."""


# =====================================================================
# Building blocks (entity-level, no external I/O)
# =====================================================================


def oidc_username(claims: dict) -> str:
    """
    Returns the username for a user created or linked by an OIDC login.
    Raises OIDCLoginRejected if the provider sent no preferred_username.
    """
    username = (claims.get("preferred_username") or "").strip()
    if not username:
        raise OIDCLoginRejected("The identity provider sent no username (preferred_username claim).")
    return username


def oidc_update_profile(user: User, claims: dict) -> None:
    """
    Copies the name and email claims to the user and saves it.
    The email is stored only when no other user has it; it is never used to match users,
    because providers do not always verify it.
    """
    name = (claims.get("name") or "").strip()
    if name:
        user.full_name = name
    email = (claims.get("email") or "").strip()
    if email and not User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
        user.email = email
    user.save()


def reconcile_user_groups(user: User, group_names: list[str]) -> None:
    """
    Makes the user's group memberships exactly `group_names`, creating missing groups.
    Group names are matched case-insensitively.
    """
    wanted = {}
    for name in group_names:
        name = name.strip()
        if name:
            wanted.setdefault(name.lower(), name)

    groups = []
    for name_lower, name in wanted.items():
        group = Group.objects.filter(name_lower=name_lower).first()
        if group is None:
            group = Group.objects.create(name=name)
        groups.append(group)

    UserGroup.objects.filter(user=user).exclude(group__in=groups).delete()
    for group in groups:
        UserGroup.objects.get_or_create(user=user, group=group)


# =====================================================================
# Procedures (multi-entity / external-system I/O)
# =====================================================================


@transaction.atomic
def oidc_login(claims: dict, sync_groups: bool) -> User:
    """
    Returns the user of an OIDC login, given the provider's userinfo claims.

    The user is found by `sub`. On the first login of a `sub`, the user named
    `preferred_username` is linked if it is an external account without a `sub`, or
    created if there is none. A local account with that name is never linked: anyone
    named the same in the provider could take it over.

    With `sync_groups`, the user's group memberships are replaced by the groups claim.
    Raises OIDCLoginRejected when the login must not proceed.
    """
    sub = claims.get("sub")
    if not sub:
        raise OIDCLoginRejected("The identity provider sent no subject (sub claim).")

    group_names = None
    if sync_groups:
        group_names = claims.get("groups")
        if not isinstance(group_names, list):
            raise OIDCLoginRejected(
                "The identity provider sent no groups claim, which is required to synchronize group membership."
            )

    user = User.objects.filter(oidc_sub=sub).first()
    if user is None:
        username = oidc_username(claims)
        user = User.objects.filter(username_lower=username.lower()).first()
        if user is None:
            user = User(username=username, oidc_sub=sub, is_local_account=False, password=None)
        elif user.is_local_account:
            raise OIDCLoginRejected(f"The local account '{username}' cannot be used through single sign-on.")
        elif user.oidc_sub:
            raise OIDCLoginRejected(f"The account '{username}' is linked to another identity.")
        else:
            user.oidc_sub = sub

    oidc_update_profile(user, claims)
    if sync_groups:
        reconcile_user_groups(user, group_names)
    return user
