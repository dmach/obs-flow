from django.core.management.base import BaseCommand, CommandError

from accounts.workflows import ObsGroupsError, sync_obs_groups


class Command(BaseCommand):
    help = "Sync groups and their members from a download made by scripts/fetch_obs_groups.sh"

    def add_arguments(self, parser):
        parser.add_argument(
            "directory",
            help="Directory written by scripts/fetch_obs_groups.sh (e.g. scripts/obs_groups_cache)",
        )

    def handle(self, *args, **options):
        try:
            result = sync_obs_groups(options["directory"])
        except ObsGroupsError as e:
            raise CommandError(str(e))

        for title, error in result.failed.items():
            self.stderr.write(f"Group {title} not synced: {error}")
        for name in result.disabled:
            self.stdout.write(f"Disabled group {name}: absent from the download")
        if result.disabling_skipped:
            self.stderr.write(f"No group disabled: {result.disabling_skipped}")

        self.stdout.write(
            f"Synced {len(result.synced)} group(s), {len(result.failed)} failed, "
            f"{len(result.disabled)} disabled."
        )
        if result.failed or result.disabling_skipped:
            raise CommandError("OBS group sync incomplete")
