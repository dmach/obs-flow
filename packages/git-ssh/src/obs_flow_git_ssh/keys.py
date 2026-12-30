import base64
import hashlib
import re

SUPPORTED_KEY_TYPES = {
    "ssh-ed25519",
    "ssh-rsa",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
}

DEFAULT_SSH_OPTIONS = [
    "no-port-forwarding",
    "no-X11-forwarding",
    "no-agent-forwarding",
    "no-pty",
    "no-user-rc",
]


def validate_ssh_public_key(key_str: str) -> tuple[str, str, str | None]:
    """Validate OpenSSH public key format and prevent newline injection.

    Returns:
        tuple of (key_type, b64_key, comment)

    Raises:
        ValueError: If key is invalid or contains forbidden characters.
    """
    if not key_str or not isinstance(key_str, str) or not key_str.strip():
        raise ValueError("SSH public key cannot be empty.")

    stripped = key_str.strip()
    if any(c in stripped for c in ("\n", "\r", "\x00")):
        raise ValueError("SSH public key must not contain newline or null characters.")

    parts = stripped.split(None, 2)
    if len(parts) < 2:
        raise ValueError(
            "Invalid SSH public key format (expected '<type> <base64-key> [comment]')."
        )

    key_type, b64_key = parts[0], parts[1]
    comment = parts[2] if len(parts) > 2 else None

    if key_type not in SUPPORTED_KEY_TYPES:
        raise ValueError(f"Unsupported SSH key type '{key_type}'.")

    try:
        decoded = base64.b64decode(b64_key, validate=True)
    except Exception as e:
        raise ValueError(f"Invalid base64 encoding in SSH public key: {e}") from e

    if len(decoded) < 16:
        raise ValueError("SSH key payload is too short.")

    # Verify OpenSSH wire format: uint32 length followed by key type string
    wire_type_len = int.from_bytes(decoded[0:4], "big")
    if 4 + wire_type_len <= len(decoded):
        wire_type = decoded[4 : 4 + wire_type_len].decode("ascii", errors="replace")
        if wire_type != key_type:
            raise ValueError(
                f"SSH key payload type mismatch: header declares '{wire_type}', expected '{key_type}'."
            )
    else:
        raise ValueError("SSH key wire format is malformed.")

    return key_type, b64_key, comment


def compute_ssh_fingerprint(key_str: str) -> str:
    """Compute the standard OpenSSH SHA256 fingerprint for a public key.

    Returns:
        Fingerprint string formatted as 'SHA256:<base64-digest>' (without trailing '=').
    """
    _key_type, b64_key, _comment = validate_ssh_public_key(key_str)
    raw_bytes = base64.b64decode(b64_key)
    digest = hashlib.sha256(raw_bytes).digest()
    b64_fp = base64.b64encode(digest).decode("ascii").rstrip("=")
    return f"SHA256:{b64_fp}"


def format_authorized_keys_entry(
    public_key: str,
    command: str,
    options: list[str] | None = None,
) -> str:
    """Format an authorized_keys entry with a forced command wrapper and security options.

    Args:
        public_key: Valid OpenSSH public key line.
        command: The forced command to execute (e.g. wrapper path and arguments).
        options: List of OpenSSH restrictions. Defaults to no-pty and no-forwarding flags.

    Returns:
        Single-line authorized_keys entry.
    """
    validate_ssh_public_key(public_key)

    if not command or not isinstance(command, str):
        raise ValueError("Command cannot be empty.")

    if (
        "\n" in command
        or "\r" in command
        or "\x00" in command
        or '"' in command
        or command.endswith("\\")
    ):
        raise ValueError(
            "Command contains invalid characters (newline, null byte, double quotes, or trailing backslash)."
        )

    opts = options if options is not None else DEFAULT_SSH_OPTIONS
    for opt in opts:
        if not opt or not isinstance(opt, str) or not opt.strip():
            raise ValueError("SSH option cannot be empty.")
        clean_opt = opt.strip()
        if re.search(r"(?:^|[,\s])command[\s=]", clean_opt, re.IGNORECASE):
            raise ValueError("Forced command must not be specified in SSH options.")
        if any(c in clean_opt for c in ("\n", "\r", "\x00")):
            raise ValueError(f"SSH option contains invalid characters: '{opt}'.")
        if clean_opt.count('"') % 2 != 0:
            raise ValueError(f"SSH option contains unbalanced double quotes: '{opt}'.")

    all_opts = [f'command="{command}"', *opts]
    return f"{','.join(all_opts)} {public_key.strip()}"
