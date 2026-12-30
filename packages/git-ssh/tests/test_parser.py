import pytest
from obs_flow_git_ssh.parser import parse_ssh_command


@pytest.mark.parametrize(
    "cmd_str, expected_service, expected_proj, expected_pkg, expected_op",
    [
        (
            "git-upload-pack 'myproject/mypackage.git'",
            "git-upload-pack",
            "myproject",
            "mypackage",
            None,
        ),
        (
            "git-receive-pack 'myproject/mypackage.git'",
            "git-receive-pack",
            "myproject",
            "mypackage",
            None,
        ),
        (
            "git-upload-pack '/myproject/mypackage'",
            "git-upload-pack",
            "myproject",
            "mypackage",
            None,
        ),
        (
            "git-upload-pack 'openSUSE:Factory/osc.git'",
            "git-upload-pack",
            "openSUSE:Factory",
            "osc",
            None,
        ),
        (
            "git-upload-pack 'home:alice:branches/my-pkg.git'",
            "git-upload-pack",
            "home:alice:branches",
            "my-pkg",
            None,
        ),
        (
            "git-upload-pack 'openSUSE:Factory/gcc-c++.git'",
            "git-upload-pack",
            "openSUSE:Factory",
            "gcc-c++",
            None,
        ),
        (
            "git-upload-pack 'openSUSE:Factory/gtkmm24+.git'",
            "git-upload-pack",
            "openSUSE:Factory",
            "gtkmm24+",
            None,
        ),
        (
            "git-upload-pack 'openSUSE:Factory/_project.git'",
            "git-upload-pack",
            "openSUSE:Factory",
            "_project",
            None,
        ),
        (
            "git-upload-pack 'openSUSE:Factory/_product.git'",
            "git-upload-pack",
            "openSUSE:Factory",
            "_product",
            None,
        ),
        (
            "git-upload-pack 'openSUSE:Factory/_service.git'",
            "git-upload-pack",
            "openSUSE:Factory",
            "_service",
            None,
        ),
        (
            "git-upload-pack 'projects/myproject.git'",
            "git-upload-pack",
            "projects",
            "myproject",
            None,
        ),
        (
            "git-upload-pack 'packages/mypackage.git'",
            "git-upload-pack",
            "packages",
            "mypackage",
            None,
        ),
        (
            "git-lfs-authenticate 'myproject/mypackage.git' download",
            "git-lfs-authenticate",
            "myproject",
            "mypackage",
            "download",
        ),
        (
            "git-lfs-authenticate 'myproject/mypackage.git' upload",
            "git-lfs-authenticate",
            "myproject",
            "mypackage",
            "upload",
        ),
        (
            "git-lfs-authenticate '/openSUSE:Factory/_project.git' download",
            "git-lfs-authenticate",
            "openSUSE:Factory",
            "_project",
            "download",
        ),
        (
            "git-lfs-authenticate 'openSUSE:Factory/_project.git' upload",
            "git-lfs-authenticate",
            "openSUSE:Factory",
            "_project",
            "upload",
        ),
    ],
)
def test_parse_valid_commands(
    cmd_str, expected_service, expected_proj, expected_pkg, expected_op
):
    service, proj, pkg, op = parse_ssh_command(cmd_str)
    assert service == expected_service
    assert proj == expected_proj
    assert pkg == expected_pkg
    assert op == expected_op


@pytest.mark.parametrize(
    "bad_cmd, err_match",
    [
        ("", "Empty SSH command"),
        ("   ", "Empty SSH command"),
        ("git-upload-archive 'myproject/mypackage.git'", "not permitted"),
        ("bash -i", "not permitted"),
        ("rm -rf /", "not permitted"),
        ("git-upload-pack", "expected '<service> <path>', got 1 arguments"),
        (
            "git-upload-pack --option 'path'",
            "expected '<service> <path>', got 3 arguments",
        ),
        (
            "git-upload-pack 'p1' 'p2'",
            "expected '<service> <path>', got 3 arguments",
        ),
        (
            "git-lfs-authenticate",
            "expected 'git-lfs-authenticate <path> <upload|download>', got 1 arguments",
        ),
        (
            "git-lfs-authenticate 'proj/pkg.git'",
            "expected 'git-lfs-authenticate <path> <upload|download>', got 2 arguments",
        ),
        (
            "git-lfs-authenticate 'proj/pkg.git' 'download' 'extra'",
            "expected 'git-lfs-authenticate <path> <upload|download>', got 4 arguments",
        ),
        (
            "git-lfs-authenticate 'proj/pkg.git' 'delete'",
            "Invalid Git LFS operation",
        ),
        ("git-upload-pack '..'", "Directory traversal is not allowed"),
        ("git-upload-pack '../etc/passwd'", "Directory traversal is not allowed"),
        ("git-upload-pack 'foo/../../bar'", "Directory traversal is not allowed"),
        ("git-upload-pack 'a/b/c/d'", "Invalid repository path"),
        ("git-upload-pack 'myproject'", "Invalid repository path"),
        ("git-upload-pack 'myproject.git'", "Invalid repository path"),
        ("git-upload-pack 'projects.git'", "Invalid repository path"),
        ("git-upload-pack 'packages.git'", "Invalid repository path"),
        (
            "git-upload-pack 'packages/proj/pkg.git'",
            "Invalid repository path",
        ),
        (
            "git-upload-pack 'packages/proj/pkg/extra/path'",
            "Invalid repository path",
        ),
        (
            "git-upload-pack 'projects/proj/extra'",
            "Invalid repository path",
        ),
        (
            "git-upload-pack 'myproject/.git'",
            "Package name cannot be empty",
        ),
        (
            "git-upload-pack 'myproject/   .git'",
            "Package name cannot be empty",
        ),
        (
            "git-upload-pack '--help/pkg.git'",
            "Invalid characters in repository name",
        ),
        (
            "git-upload-pack '-v/pkg.git'",
            "Invalid characters in repository name",
        ),
        (
            "git-upload-pack '.hidden/pkg.git'",
            "Invalid characters in repository name",
        ),
        (
            "git-upload-pack 'project/pkg;rm -rf /'",
            "Invalid characters in repository name",
        ),
        ("git-upload-pack 'project/pkg\n'", "newline or null characters"),
        ("git-upload-pack 'project/pkg|id'", "Invalid characters in repository name"),
        ("git-upload-pack '\"unterminated", "Malformed SSH command"),
    ],
)
def test_parse_invalid_commands(bad_cmd, err_match):
    with pytest.raises(ValueError, match=err_match):
        parse_ssh_command(bad_cmd)
