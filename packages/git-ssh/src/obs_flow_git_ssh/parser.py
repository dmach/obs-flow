import re
import shlex

ALLOWED_COMMANDS = {
    "git-upload-pack",
    "git-receive-pack",
    "git-lfs-authenticate",
}

# Strict whitelist matching OBS project and package naming conventions:
# Must begin with an alphanumeric character or underscore, followed by alphanumeric, _, -, ., :, or +
OBS_NAME_REGEX = re.compile(r"^[a-zA-Z0-9_][a-zA-Z0-9_\-.:+]*$")


def parse_ssh_command(
    command_str: str,
) -> tuple[str, str, str, str | None]:
    """Parse SSH_ORIGINAL_COMMAND into (git_service, project_param, package_param, operation).

    Supports strictly 2-component Git repository URLs:
      - git-upload-pack 'project/package.git'
      - git-receive-pack 'project/package.git'
      - git-upload-pack 'project/_project.git' (project metadata)
      - git-upload-pack '/project/package'
      - git-lfs-authenticate 'project/package.git' download
      - git-lfs-authenticate 'project/package.git' upload

    Raises:
        ValueError: If command is empty, not allowed, malformed, invalid format,
                    contains directory traversal, or uses invalid repository naming.
    """
    if not command_str or not isinstance(command_str, str):
        raise ValueError("Empty SSH command.")

    if "\n" in command_str or "\r" in command_str or "\x00" in command_str:
        raise ValueError("SSH command must not contain newline or null characters.")

    try:
        args = shlex.split(command_str)
    except ValueError as e:
        raise ValueError(f"Malformed SSH command: {e}") from e

    if not args:
        raise ValueError("Empty SSH command.")

    cmd = args[0]
    if cmd not in ALLOWED_COMMANDS:
        raise ValueError(
            f"Command '{cmd}' not permitted. Only git-upload-pack, git-receive-pack, and git-lfs-authenticate are allowed."
        )

    if cmd == "git-lfs-authenticate":
        if len(args) != 3:
            raise ValueError(
                f"Invalid command format: expected 'git-lfs-authenticate <path> <upload|download>', got {len(args)} arguments."
            )
        operation = args[2].strip()
        if operation not in ("upload", "download"):
            raise ValueError(
                f"Invalid Git LFS operation '{operation}'. Only 'upload' and 'download' are allowed."
            )
    else:
        if len(args) != 2:
            raise ValueError(
                f"Invalid command format: expected '<service> <path>', got {len(args)} arguments."
            )
        operation = None

    raw_path = args[1].strip().lstrip("/")

    # Security: check for path traversal or dangerous characters
    path_components = [p.strip() for p in raw_path.split("/") if p.strip()]
    if not path_components or any(p in ("..", ".") for p in path_components):
        raise ValueError("Directory traversal is not allowed in repository path.")

    # Strictly enforce 2-component Git URLs: <project>/<package>.git (or <project>/_project.git)
    if len(path_components) != 2:
        raise ValueError(
            f"Invalid repository path: '{raw_path}'. Expected '<project>/<package>.git'."
        )

    project_param = path_components[0].removesuffix(".git").strip()
    package_param = path_components[1].removesuffix(".git").strip()

    if not project_param:
        raise ValueError("Project name cannot be empty.")
    if not package_param:
        raise ValueError("Package name cannot be empty.")

    # Disallow invalid characters via strict whitelist
    for name in (project_param, package_param):
        if not OBS_NAME_REGEX.match(name):
            raise ValueError(f"Invalid characters in repository name: '{name}'.")

    return cmd, project_param, package_param, operation
