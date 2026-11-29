"""Guard for model endpoints: enforces the ``ALLOW_REMOTE_MODELS`` data-protection switch.

Rules (docs/DECISIONS.md, D-002):

* ``provider=remote`` is refused unless ``ALLOW_REMOTE_MODELS=true``.
* ``provider=local`` with an HTTP ``base_url`` must point at a private host (loopback,
  private IP range, a single-label Docker service name, or a host listed in
  ``LOCAL_MODEL_HOSTS``). A "local" provider pointing at a public host is treated as
  remote, so mis-configuration cannot leak data.
* The check runs once at startup (:func:`validate_model_access`) and again before every
  outbound call (:func:`assert_endpoint_allowed`), as defence in depth.
"""

from __future__ import annotations

import ipaddress
import logging
from urllib.parse import urlparse

from app.core.settings import ModelProvider, Settings

logger = logging.getLogger(__name__)


class RemoteModelsDisabledError(RuntimeError):
    """Raised when a remote model call is attempted while remote models are disabled."""


def is_private_host(host: str, extra_local_hosts: list[str] | None = None) -> bool:
    """Return True if ``host`` is on the local machine or private network.

    Args:
        host: Hostname or IP address (no scheme, no port).
        extra_local_hosts: Additional hostnames the operator declares as on-premise.
    """
    host = host.strip().lower().rstrip(".")
    if not host:
        return False
    if extra_local_hosts and host in {h.strip().lower() for h in extra_local_hosts}:
        return True
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        # Single-label names (e.g. "vllm", "qdrant") resolve only inside Docker/LAN.
        return "." not in host
    return ip.is_private or ip.is_loopback or ip.is_link_local


def endpoint_is_remote(provider: ModelProvider, base_url: str, settings: Settings) -> bool:
    """Decide whether an endpoint must be treated as remote."""
    if provider is ModelProvider.REMOTE:
        return True
    if not base_url:
        return False  # in-process local model
    host = urlparse(base_url).hostname or ""
    return not is_private_host(host, settings.local_model_hosts)


def assert_endpoint_allowed(
    name: str, provider: ModelProvider, base_url: str, settings: Settings
) -> None:
    """Raise :class:`RemoteModelsDisabledError` if this endpoint may not be called.

    Args:
        name: Endpoint group name for the error message (e.g. ``"llm"``).
        provider: Configured provider.
        base_url: Configured base URL (may be empty for in-process models).
        settings: Current settings.
    """
    if endpoint_is_remote(provider, base_url, settings) and not settings.allow_remote_models:
        host = urlparse(base_url).hostname or "<none>"
        raise RemoteModelsDisabledError(
            f"Model endpoint '{name}' (provider={provider.value}, host={host}) is remote, "
            "but ALLOW_REMOTE_MODELS is false. Remote models may only be used with "
            "synthetic or public data."
        )


def validate_model_access(settings: Settings) -> list[str]:
    """Validate all model endpoints at startup.

    Logs a WARNING when remote models are enabled, listing which endpoints are remote.

    Returns:
        Names of endpoints that are remote.

    Raises:
        RemoteModelsDisabledError: if any endpoint is remote while remote models are off.
    """
    remote = [
        name
        for name, ep in settings.model_endpoints().items()
        if endpoint_is_remote(ep.provider, ep.base_url, settings)
    ]
    if settings.allow_remote_models:
        logger.warning(
            "ALLOW_REMOTE_MODELS is ON: data may be sent to hosted model APIs. "
            "Use ONLY with synthetic or public data. Never enable in production.",
            extra={"remote_endpoints": remote, "app_env": settings.app_env},
        )
        if settings.app_env == "production":
            logger.error("ALLOW_REMOTE_MODELS is ON in a production environment.")
    for name in remote:
        ep = settings.model_endpoints()[name]
        assert_endpoint_allowed(name, ep.provider, ep.base_url, settings)
    return remote
