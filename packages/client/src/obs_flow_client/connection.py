"""Connection management for the OBS Flow client.

This module provides the Connection class, which handles HTTP communication
with the OBS Flow server using connection pooling via requests.Session.
"""

from types import TracebackType
from typing import TYPE_CHECKING, Self

import requests

if TYPE_CHECKING:
    from obs_flow_client.config import ConnectionConfig


class Connection:
    """Manages the HTTP connection to the OBS Flow server.

    This class encapsulates a requests.Session to perform connection pooling
    and keep-alive, and provides helper methods to perform requests.
    """

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 10.0,
        token: str | None = None,
        config: "ConnectionConfig | None" = None,
    ) -> None:
        """Initializes the connection.

        Args:
            base_url: The base URL of the OBS Flow server.
            timeout: Default timeout in seconds for all requests.
            token: Optional personal access token for authentication.
            config: Optional ConnectionConfig instance.
        """
        from obs_flow_client.config import ConnectionConfig

        if config is None:
            if base_url is None:
                from obs_flow_client.config import load_connection_config

                config = load_connection_config()
            else:
                config = ConnectionConfig(url=base_url, token=token)

        self.config = config

        if not config.url:
            raise ValueError("OBS Flow server URL is not configured.")

        self.base_url = config.url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Content-Type": "application/json",
                "Accept": "application/json",
            }
        )
        if config.token:
            self.session.headers["Authorization"] = f"Bearer {config.token}"

    def post(self, path: str, data: bytes) -> bytes:
        """Sends a POST request with raw bytes and returns raw bytes response.

        Args:
            path: The API endpoint path (e.g., '/api/v1/pr/sync').
            data: The raw request body bytes.

        Returns:
            The raw response body bytes.

        Raises:
            requests.HTTPError: If the HTTP request returned an unsuccessful status code.
            requests.RequestException: For other connection or request errors.
        """
        url = f"{self.base_url}/{path.lstrip('/')}"
        response = self.session.post(url, data=data, timeout=self.timeout)
        response.raise_for_status()
        return response.content

    def close(self) -> None:
        """Closes the underlying requests session."""
        self.session.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()


def create_connection(
    base_url: str | None = None,
    timeout: float = 10.0,
    token: str | None = None,
    config: "ConnectionConfig | None" = None,
) -> Connection:
    """Initializes and returns a Connection instance.

    Args:
        base_url: The base URL of the OBS Flow server.
        timeout: Default timeout in seconds for all requests.
        token: Optional personal access token for authentication.
        config: Optional ConnectionConfig instance.

    Returns:
        An initialized Connection instance.
    """
    return Connection(base_url=base_url, timeout=timeout, token=token, config=config)
