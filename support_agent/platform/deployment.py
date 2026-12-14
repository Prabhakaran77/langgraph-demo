"""Deployment-mode guardrails for NEXUS.

NEXUS defaults to a local development mode.  Setting ``NEXUS_ENV`` to a
non-local value (``staging`` or ``production``) activates stricter startup
checks: OIDC authentication is mandatory, the loopback/local identity cannot be
enabled, and durable execution cannot be disabled.

The helpers are deliberately pure so they can be tested without importing the
full web entry point or contacting an identity provider.
"""

from __future__ import annotations

import os
from typing import Mapping, Optional

LOCAL_ENVIRONMENTS = frozenset(
    {"", "dev", "development", "local", "test", "testing"}
)


class DeploymentConfigurationError(RuntimeError):
    """Raised when a deployment environment is configured unsafely."""

    code = "deployment_configuration_invalid"


def deployment_environment(
    environ: Optional[Mapping[str, str]] = None,
) -> str:
    """Return the normalized deployment environment name."""

    source = environ if environ is not None else os.environ
    value = str(source.get("NEXUS_ENV") or "development").strip().lower()
    return value or "development"


def is_non_local_environment(
    environ: Optional[Mapping[str, str]] = None,
) -> bool:
    """Return whether the configured environment is staging or production.

    Any unrecognized value is treated as non-local so a typo cannot silently
    disable the production guardrails.
    """

    return deployment_environment(environ) not in LOCAL_ENVIRONMENTS


def validate_auth_configuration(
    *,
    environment: str,
    oidc_configured: bool,
    local_dev_explicit: bool,
    cookie_secure: bool = True,
    allow_http_issuer: bool = False,
) -> None:
    """Fail closed when a non-local environment has unsafe authentication.

    Local development is unchanged: the caller only invokes the strict checks
    after selecting the deployment mode.
    """

    env = str(environment or "").strip().lower()
    if env in LOCAL_ENVIRONMENTS:
        return
    if local_dev_explicit:
        raise DeploymentConfigurationError(
            "NEXUS_LOCAL_DEV must be disabled in staging/production; a loopback "
            "or local development identity is not allowed."
        )
    if not oidc_configured:
        raise DeploymentConfigurationError(
            "OIDC authentication is required in staging/production. Configure "
            "NEXUS_OIDC_ISSUER, NEXUS_OIDC_CLIENT_ID, NEXUS_OIDC_REDIRECT_URI, "
            "and NEXUS_SESSION_SECRET."
        )
    if not cookie_secure:
        raise DeploymentConfigurationError(
            "OIDC session cookies must be Secure in staging/production."
        )
    if allow_http_issuer:
        raise DeploymentConfigurationError(
            "OIDC issuer and redirect URI must use HTTPS in staging/production."
        )


def validate_persistence_configuration(
    *,
    environment: str,
    durable_execution: bool,
    durable_sessions: bool,
) -> None:
    """Fail closed when a non-local environment would lose durable state."""

    env = str(environment or "").strip().lower()
    if env in LOCAL_ENVIRONMENTS:
        return
    if not durable_execution:
        raise DeploymentConfigurationError(
            "Durable execution must be enabled in staging/production so sessions, "
            "approvals, and checkpoints survive a restart."
        )
    if not durable_sessions:
        raise DeploymentConfigurationError(
            "Durable sessions must be enabled in staging/production. Mount "
            "persistent storage or configure the documented durable backend."
        )
