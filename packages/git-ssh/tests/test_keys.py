import base64
import hashlib

import pytest
from obs_flow_git_ssh.keys import (
    DEFAULT_SSH_OPTIONS,
    compute_ssh_fingerprint,
    format_authorized_keys_entry,
    validate_ssh_public_key,
)

SAMPLE_ED25519_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIInp3XvO21R+A5Vl6E5F5dKx7+A+eXl8U+0v6yQxY5Z1 test@example.com"
SAMPLE_RSA_KEY = (
    "ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABAQC3r2+z3uQv1w2y3z4A5B6C7D8E9F0G1H2I3J4K5L6M7N8O9P0Q"
    " user@workstation"
)
SAMPLE_ECDSA_KEY = "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBHzVi1c2NO6+Sv+SAZ6WfxonbiGZbEr+qqHhZO/6hB0Di3SwfDa3lDMoAfXuiI3uYunO+el7cDZ095VGIQ+zgr0= ecdsa@example.com"


def test_validate_valid_keys():
    ktype, b64_key, comment = validate_ssh_public_key(SAMPLE_ED25519_KEY)
    assert ktype == "ssh-ed25519"
    assert (
        b64_key
        == "AAAAC3NzaC1lZDI1NTE5AAAAIInp3XvO21R+A5Vl6E5F5dKx7+A+eXl8U+0v6yQxY5Z1"
    )
    assert comment == "test@example.com"

    ktype, b64_key, comment = validate_ssh_public_key(SAMPLE_RSA_KEY)
    assert ktype == "ssh-rsa"
    assert comment == "user@workstation"

    ktype, b64_key, comment = validate_ssh_public_key(SAMPLE_ECDSA_KEY)
    assert ktype == "ecdsa-sha2-nistp256"
    assert comment == "ecdsa@example.com"
    assert compute_ssh_fingerprint(SAMPLE_ECDSA_KEY).startswith("SHA256:")

    # Key without comment
    ktype, b64_key, comment = validate_ssh_public_key(
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIInp3XvO21R+A5Vl6E5F5dKx7+A+eXl8U+0v6yQxY5Z1"
    )
    assert comment is None

    # Key with trailing newline or carriage return (common in .pub files)
    ktype, b64_key, comment = validate_ssh_public_key(f"{SAMPLE_ED25519_KEY}\n")
    assert ktype == "ssh-ed25519"
    ktype, b64_key, comment = validate_ssh_public_key(f"{SAMPLE_ED25519_KEY}\r\n")
    assert ktype == "ssh-ed25519"


def test_compute_ssh_fingerprint():
    fp = compute_ssh_fingerprint(SAMPLE_ED25519_KEY)
    assert fp.startswith("SHA256:")
    # OpenSSH SHA256 digest is 32 bytes = 43 base64 characters (without padding)
    raw_b64 = fp.removeprefix("SHA256:")
    assert len(raw_b64) == 43

    # Verify matching manual SHA-256 calculation
    key_bytes = base64.b64decode(
        "AAAAC3NzaC1lZDI1NTE5AAAAIInp3XvO21R+A5Vl6E5F5dKx7+A+eXl8U+0v6yQxY5Z1"
    )
    expected_digest = (
        base64.b64encode(hashlib.sha256(key_bytes).digest()).decode("ascii").rstrip("=")
    )
    assert fp == f"SHA256:{expected_digest}"


@pytest.mark.parametrize(
    "invalid_key, err_match",
    [
        ("", "cannot be empty"),
        ("   ", "cannot be empty"),
        (f"{SAMPLE_ED25519_KEY}\nrm -rf /", "newline"),
        (f"{SAMPLE_ED25519_KEY}\r\necho injected", "newline"),
        ("ssh-ed25519", "Invalid SSH public key format"),
        ("unsupported-algo AAAA...", "Unsupported SSH key type"),
        ("ssh-ed25519 not-valid-base64!!", "Invalid base64 encoding"),
        ("ssh-ed25519 AAAA", "too short"),
        (
            "ssh-rsa AAAAC3NzaC1lZDI1NTE5AAAAIInp3XvO21R+A5Vl6E5F5dKx7+A+eXl8U+0v6yQxY5Z1",
            "payload type mismatch",
        ),
    ],
)
def test_validate_invalid_keys(invalid_key, err_match):
    with pytest.raises(ValueError, match=err_match):
        validate_ssh_public_key(invalid_key)


def test_format_authorized_keys_entry_default_options():
    cmd = "/usr/bin/obs-flow-shell alice --key-id 1"
    line = format_authorized_keys_entry(SAMPLE_ED25519_KEY, cmd)
    expected_opts = ",".join(DEFAULT_SSH_OPTIONS)
    assert line.startswith(f'command="{cmd}",{expected_opts} ')
    assert line.endswith(SAMPLE_ED25519_KEY.strip())


def test_format_authorized_keys_entry_custom_options():
    cmd = "/usr/bin/obs-flow-shell bob"
    custom_opts = ["no-pty", 'from="192.168.1.0/24"', 'environment="NAME=val"']
    line = format_authorized_keys_entry(SAMPLE_ED25519_KEY, cmd, options=custom_opts)
    assert (
        line
        == f'command="{cmd}",no-pty,from="192.168.1.0/24",environment="NAME=val" {SAMPLE_ED25519_KEY.strip()}'
    )

    # Empty options list must not produce trailing commas (e.g. command="...", <pubkey>)
    empty_opts_line = format_authorized_keys_entry(SAMPLE_ED25519_KEY, cmd, options=[])
    assert empty_opts_line == f'command="{cmd}" {SAMPLE_ED25519_KEY.strip()}'


@pytest.mark.parametrize(
    "bad_cmd, err_match",
    [
        ("", "cannot be empty"),
        ('bad " command', "double quotes"),
        ("bad\ncommand", "newline"),
        ("bad\x00command", "null byte"),
        ("bad_command\\", "trailing backslash"),
    ],
)
def test_format_authorized_keys_entry_invalid_command(bad_cmd, err_match):
    with pytest.raises(ValueError, match=err_match):
        format_authorized_keys_entry(SAMPLE_ED25519_KEY, bad_cmd)


@pytest.mark.parametrize(
    "bad_opt, err_match",
    [
        ("", "cannot be empty"),
        ("   ", "cannot be empty"),
        ('bad"option', "unbalanced double quotes"),
        ('bad"option"more"', "unbalanced double quotes"),
        ("bad\noption", "invalid characters"),
        ("bad\r\noption", "invalid characters"),
        ('command="malicious"', "Forced command must not be specified"),
        ("command malicious", "Forced command must not be specified"),
        ('  command="whitespace_bypass"', "Forced command must not be specified"),
        ('from="10.0.0.1",command="evil"', "Forced command must not be specified"),
    ],
)
def test_format_authorized_keys_entry_invalid_options(bad_opt, err_match):
    with pytest.raises(ValueError, match=err_match):
        format_authorized_keys_entry(
            SAMPLE_ED25519_KEY,
            "/usr/bin/obs-flow-shell",
            options=["no-pty", bad_opt],
        )
