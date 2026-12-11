# Development environment on openSUSE Tumbleweed

## OIDC identity provider (authentik)

obs-flow can log users in through an OpenID Connect provider. For development, run
[authentik](https://goauthentik.io/) locally with rootless Podman, from `dev/authentik/`.

Verified with Podman 6.2.0, Docker Compose 5.8.1 and authentik 2026.11.0.

### Install Podman and Compose

```
sudo zypper install podman docker-compose
```

`podman compose` uses `docker-compose` as its compose provider and says so on every run.

Start the Podman user socket, which authentik's worker uses in place of the Docker socket:

```
systemctl --user start podman.socket
```

This does not survive a reboot: run it again after one.

### Prepare `dev/authentik/`

All commands below run in `dev/authentik/`.

Download authentik's compose file. It is not tracked: it pins the authentik version, and
upgrading authentik means downloading it again.

```
curl -sSL -o compose.yml https://docs.goauthentik.io/compose.yml
```

Create `.env` from the template and generate its secrets. `.env` is not tracked.

```
cp .env.example .env
sed -i \
  -e "s|^PG_PASS=$|PG_PASS=$(openssl rand -hex 32)|" \
  -e "s|^AUTHENTIK_SECRET_KEY=$|AUTHENTIK_SECRET_KEY=$(openssl rand -hex 50)|" \
  -e "s|^AUTHENTIK_BOOTSTRAP_PASSWORD=$|AUTHENTIK_BOOTSTRAP_PASSWORD=$(openssl rand -hex 12)|" \
  -e "s|^OIDC_RP_CLIENT_SECRET=$|OIDC_RP_CLIENT_SECRET=$(openssl rand -hex 32)|" \
  -e "s|^OBS_FLOW_TEST_PASSWORD=$|OBS_FLOW_TEST_PASSWORD=$(openssl rand -hex 8)|" \
  .env
```

Create the directories the containers mount:

```
mkdir -p data certs custom-templates
```

The tracked files next to them:

- `compose.override.yml`: adjustments for rootless Podman. It mounts the Podman user socket in
  place of `/var/run/docker.sock`, which rootless Podman does not have, and relabels the bind
  mounts for SELinux (enabled by default on Tumbleweed). It uses `:z` (shared label), not `:Z`
  (private label): `data` and `custom-templates` are mounted by both the server and the worker,
  and with `:Z` the server fails with `PermissionError` on `/templates`.
- `blueprints/obs-flow.yaml`: applied by authentik on start. It creates:
  - the OAuth2/OpenID provider `obs-flow`: confidential client, grant types
    `authorization_code` and `refresh_token`, redirect URI `http://127.0.0.1:8000/oidc/callback/`,
    RS256 signing, scopes `openid`, `email` and `profile`;
  - the application `obs-flow`;
  - groups `group1` and `group2`;
  - test users `alice` (in `group1` and `group2`) and `bob` (in `group2`), with the password
    `OBS_FLOW_TEST_PASSWORD` from `.env`.

  The grant types must be listed explicitly: a provider created by a blueprint or the API
  allows none by default (only the admin interface preselects them), and the login then fails
  with `invalid_request`. The `profile` scope carries the user's groups in the `groups` claim,
  as a list of group names.

  The blueprint reads its secrets with `!Env`, from the environment the worker received at
  start. After adding or renaming a variable in `.env`, recreate the containers
  (`podman compose down`, then `up`).

### Start authentik

```
podman compose up
```

This keeps the logs in the foreground; add `-d` to run in the background. From another
terminal:

```
podman compose ps
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:9000/-/health/ready/
curl -s http://localhost:9000/application/o/obs-flow/.well-known/openid-configuration
```

The three services (`postgresql`, `server`, `worker`) are up, the health check answers `200`
(`503` while authentik is still starting; retry after a few seconds) and the last command
prints the provider's discovery document, the one `OIDC_OP_DISCOVERY_URL` in `.env` points to. The web interface is at
`http://localhost:9000`; log in as `akadmin` with `AUTHENTIK_BOOTSTRAP_PASSWORD` from `.env`.

To stop authentik, press `Ctrl+C` in the terminal running it, or run `podman compose down`.
The database survives in a Podman volume; `podman compose down -v` deletes it too. The
containers own `data/` and `certs/` through user namespaces, so remove those directories with
`podman unshare rm -rf data certs`.

### Check the login

`make check-oidc` runs `scripts/check_oidc_login.py`, which plays obs-flow during one login and
checks the user data the provider returns. It reads the `OIDC_*` settings from the
environment, or from the file given with `--env-file`. It listens on port 8000, so stop the
development server first. From the repository root:

```
make check-oidc ARGS="--env-file dev/authentik/.env --expect-user alice --expect-groups group1,group2"
```

Open the printed URL in a private browser window and log in as `alice`. The browser shows
"userinfo captured", the terminal prints the user data and ends with `RESULT: PASSED - ...`,
and the command exits with 0. Any mismatch prints one `FAIL:` line per problem and
`RESULT: FAILED - ...`. `--save <file>` keeps the user data as JSON.

### Log in to obs-flow

obs-flow reads the same `OIDC_*` settings from its environment ([Authentication](authentication.md)).
From the repository root, with the database prepared by `make reset-db` and nothing else on
port 8000:

```
UV_ENV_FILE=dev/authentik/.env AUTH_OIDC_ENABLED=true make run
```

`UV_ENV_FILE` makes `uv run` load the variables of `.env`. Open `http://127.0.0.1:8000/` in a
private browser window; use `127.0.0.1`, not `localhost`, because that is the host of the redirect
URI allowed by the blueprint. Choose "Log In", then "Login with SSO", and log in to authentik as
`alice`. Back in obs-flow, `alice` is logged in: a user created on this first login.

Add `GROUP_SYNC_SOURCE=oidc` to the command to take `alice`'s groups (`group1` and `group2`)
from authentik on each login.
