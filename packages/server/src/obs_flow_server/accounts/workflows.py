"""Accounts: building blocks first, I/O procedures last."""

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction

from accounts.models import Group, User, UserGroup


# Version of the directory layout written by scripts/fetch_obs_groups.sh.
OBS_GROUPS_FORMAT = "1"

# OBS group titles (group.rb); anything else is unsafe as a file name.
OBS_GROUP_TITLE_RE = re.compile(r"[A-Za-z0-9_.-]+")


class ObsGroupsError(Exception):
    pass


@dataclass(frozen=True)
class ObsGroup:
    title: str
    email: str | None
    members: tuple[str, ...]


@dataclass
class ObsGroupsSyncResult:
    synced: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    disabled: list[str] = field(default_factory=list)
    disabling_skipped: str | None = None


# =====================================================================
# Building blocks (entity-level, no external I/O)
# =====================================================================


def parse_obs_groups_manifest(text: str) -> dict[str, str]:
    manifest = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            manifest[key.strip()] = value.strip()
    if manifest.get("format") != OBS_GROUPS_FORMAT:
        raise ObsGroupsError(f"Unknown MANIFEST format: {manifest.get('format')!r}")
    if not manifest.get("groups", "").isdigit():
        raise ObsGroupsError(f"Invalid group count in MANIFEST: {manifest.get('groups')!r}")
    return manifest


def parse_obs_group_list(text: str) -> list[str]:
    root = ET.fromstring(text)
    if root.tag != "directory":
        raise ObsGroupsError(f"Expected <directory>, got <{root.tag}>")
    return [entry.get("name", "") for entry in root.findall("entry")]


def parse_obs_group(text: str) -> ObsGroup:
    """Parse the response of OBS GET /group/<title>. Group maintainers are ignored."""
    root = ET.fromstring(text)
    if root.tag != "group":
        raise ObsGroupsError(f"Expected <group>, got <{root.tag}>")
    title = (root.findtext("title") or "").strip()
    if not title:
        raise ObsGroupsError("Group without <title>")
    email = (root.findtext("email") or "").strip() or None
    members = tuple(
        person.get("userid", "").strip()
        for person in root.findall("person/person")
        if person.get("userid", "").strip()
    )
    return ObsGroup(title=title, email=email, members=members)


def apply_obs_group(obs_group: ObsGroup) -> Group:
    """
    Make the local group match obs_group: name, email, active state and members.
    Users are matched by username_lower; missing users are created as external accounts.
    """
    with transaction.atomic():
        group = Group.objects.filter(name_lower=obs_group.title.lower()).first() or Group()
        group.name = obs_group.title
        group.email = obs_group.email
        group.is_active = True
        group.save()

        logins = {}
        for login in obs_group.members:
            logins.setdefault(login.lower(), login)
        users = {u.username_lower: u for u in User.objects.filter(username_lower__in=logins)}
        for login_lower, login in logins.items():
            if login_lower not in users:
                users[login_lower] = User.objects.create_user(username=login, is_local_account=False)

        wanted = {u.id for u in users.values()}
        current = set(UserGroup.objects.filter(group=group).values_list("user_id", flat=True))
        UserGroup.objects.filter(group=group, user_id__in=current - wanted).delete()
        UserGroup.objects.bulk_create(UserGroup(group=group, user_id=user_id) for user_id in wanted - current)
    return group


# =====================================================================
# Procedures (multi-entity / external-system I/O)
# =====================================================================


def sync_obs_groups(directory: Path) -> ObsGroupsSyncResult:
    """
    Reconcile local groups with a download made by scripts/fetch_obs_groups.sh.

    Each group is synced in its own transaction; a failed group is reported and the
    others go on. Active groups absent from the download are disabled, unless the
    download is empty or inconsistent with its MANIFEST.
    """
    directory = Path(directory)
    manifest_path = directory / "MANIFEST"
    if not manifest_path.is_file():
        raise ObsGroupsError(f"{directory} is not an OBS groups download: no MANIFEST")
    try:
        manifest = parse_obs_groups_manifest(manifest_path.read_text())
        titles = parse_obs_group_list((directory / "groups.xml").read_text())
    except (OSError, ET.ParseError) as e:
        raise ObsGroupsError(str(e))

    result = ObsGroupsSyncResult()
    for title in titles:
        try:
            if not OBS_GROUP_TITLE_RE.fullmatch(title) or title in (".", ".."):
                raise ObsGroupsError(f"Unexpected group title: {title!r}")
            obs_group = parse_obs_group((directory / f"group-{title}.xml").read_text())
            if obs_group.title != title:
                raise ObsGroupsError(f"File lists group {obs_group.title!r}")
            apply_obs_group(obs_group)
        except Exception as e:
            result.failed[title] = str(e)
        else:
            result.synced.append(title)

    file_titles = {path.name[len("group-"):-len(".xml")] for path in directory.glob("group-*.xml")}
    expected = int(manifest["groups"])
    if not titles:
        result.disabling_skipped = "the download lists no groups"
    elif not (len(titles) == expected == len(file_titles) and set(titles) == file_titles):
        result.disabling_skipped = (
            f"MANIFEST announces {expected} groups, groups.xml lists {len(titles)}, "
            f"{len(file_titles)} group files found"
        )
    else:
        with transaction.atomic():
            absent = Group.objects.filter(is_active=True).exclude(name_lower__in={t.lower() for t in titles})
            result.disabled = sorted(absent.values_list("name", flat=True))
            absent.update(is_active=False)
    return result
