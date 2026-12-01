"""Process start-up: logging + settings validation. Called by the API, workers and CLIs."""

from __future__ import annotations

import logging

from app.core.logging import configure_logging
from app.core.model_access import validate_model_access
from app.core.production import enforce_production
from app.core.settings import Settings, get_settings

logger = logging.getLogger(__name__)


def bootstrap(settings: Settings | None = None) -> Settings:
    """Configure logging and validate configuration. Fails fast on unsafe settings.

    Returns:
        The validated settings.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_json)
    enforce_production(settings)
    remote = validate_model_access(settings)
    logger.info(
        "startup",
        extra={
            "app_env": settings.app_env,
            "llm_provider": settings.llm.provider.value,
            "llm_model": settings.llm.model,
            "embedding_provider": settings.embedding.provider.value,
            "remote_endpoints": remote,
        },
    )
    return settings
