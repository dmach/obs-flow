# Authentication

obs-flow logs users in to the web interface with a local account, through an OpenID Connect
(OIDC) provider, or both. The command-line client authenticates with personal access tokens,
whatever the login methods.

## Settings

All settings are environment variables.

| Variable | Default | Meaning |
|---|---|---|
| `AUTH_LOCAL_ENABLED` | `true` | Log in with a username and password stored in obs-flow. |
| `AUTH_OIDC_ENABLED` | `false` | Log in through an OIDC provider ("Login with SSO"). |
| `GROUP_SYNC_SOURCE` | `obs` | Where group membership comes from: `obs` or `oidc` (see below). |

At least one login method must be enabled. With `AUTH_OIDC_ENABLED=true`, the provider is
configured with:

| Variable | Meaning |
|---|---|
| `OIDC_RP_CLIENT_ID` | Client ID of obs-flow at the provider. |
| `OIDC_RP_CLIENT_SECRET` | Client secret of obs-flow at the provider. |
| `OIDC_OP_DISCOVERY_URL` | Provider's discovery document, ending in `/.well-known/openid-configuration`. |

obs-flow refuses to start when a required variable is missing or a value is invalid. The
provider's endpoints and signing keys are read from its discovery document on the first login.

The provider must allow the redirect URI `<obs-flow URL>/oidc/callback/`, the
`authorization_code` grant type, and the scopes `openid`, `email` and `profile`. obs-flow
validates the ID token and reads the user's claims from the userinfo endpoint.

## How OIDC users are matched

A user is identified by the provider's `sub` claim, stored in obs-flow. On the first login of a
`sub`, obs-flow looks for a user named as the `preferred_username` claim (case-insensitive):

- none: a user is created with that username, without a password;
- an external account (not local) that is not linked yet: it is linked to the `sub`, and the
  login continues as that user. This is how users synchronized from OBS log in;
- a local account: the login is rejected. A local account is never linked, so nobody can take it
  over by having the same username at the provider;
- an account linked to another `sub`: the login is rejected.

Later logins find the user by `sub` alone: a username changed at the provider does not rename
the user in obs-flow.

On every login, the full name is copied from the `name` claim, and the email from the `email`
claim when no other user has it. The email is never used to match users.

Logging out ends the obs-flow session only; the session at the provider stays open.

## Group membership

`GROUP_SYNC_SOURCE` chooses the single source of group membership:

- `obs`: membership comes from OBS. OIDC logins ignore the provider's groups.
- `oidc`: on each OIDC login, the user's memberships are replaced by the `groups` claim, a list
  of group names. Missing groups are created. Requires `AUTH_OIDC_ENABLED=true`; a login whose
  claims carry no `groups` is rejected.

Limits of `oidc`:

- Membership is refreshed only when the user logs in. A user who does not log in keeps their
  previous memberships.
- Groups removed at the provider are not deleted in obs-flow; they only lose their members as
  those log in.

Changing the value does not migrate existing memberships: reset the data when switching.
