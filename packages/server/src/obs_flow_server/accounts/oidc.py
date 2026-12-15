"""The OIDC client (Authlib), configured from the settings."""

from functools import cache

import requests
from authlib.common.errors import AuthlibBaseError
from authlib.integrations.django_client import OAuth
from django.conf import settings
from joserfc.errors import JoseError

OIDC_SCOPES = "openid email profile"

# Raised by the client when the provider cannot be reached, answers an error, or sends a
# token that does not validate.
OIDC_CLIENT_ERRORS = (AuthlibBaseError, JoseError, requests.RequestException, RuntimeError)


def oidc_client():
    """
    Returns the client of the configured provider.
    Its endpoints and signing keys come from the provider's discovery document, fetched once.
    """
    return _client(settings.OIDC_RP_CLIENT_ID, settings.OIDC_RP_CLIENT_SECRET, settings.OIDC_OP_DISCOVERY_URL)


@cache
def _client(client_id, client_secret, discovery_url):
    return OAuth().register(
        name="oidc",
        client_id=client_id,
        client_secret=client_secret,
        server_metadata_url=discovery_url,
        client_kwargs={"scope": OIDC_SCOPES},
    )
