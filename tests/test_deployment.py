"""Deployment-mode guardrail tests (offline, no provider calls)."""

from __future__ import annotations

import pytest

from support_agent.platform.deployment import (
    DeploymentConfigurationError,
    deployment_environment,
    is_non_local_environment,
    validate_auth_configuration,
    validate_persistence_configuration,
)


def test_environment_defaults_to_development() -> None:
    assert deployment_environment({}) == "development"
    assert is_non_local_environment({}) is False
    assert deployment_environment({"NEXUS_ENV": " Production "}) == "production"
    assert is_non_local_environment({"NEXUS_ENV": "staging"}) is True
    # A typo or unknown value must fail closed, not disable the guardrails.
    assert is_non_local_environment({"NEXUS_ENV": "prodution"}) is True


def test_development_allows_local_identity_and_memory_stores() -> None:
    validate_auth_configuration(
        environment="development",
        oidc_configured=False,
        local_dev_explicit=True,
    )
    validate_persistence_configuration(
        environment="development",
        durable_execution=False,
        durable_sessions=False,
    )


@pytest.mark.parametrize("environment", ["staging", "production", "prodution"])
def test_non_local_requires_oidc(environment: str) -> None:
    with pytest.raises(DeploymentConfigurationError, match="OIDC"):
        validate_auth_configuration(
            environment=environment,
            oidc_configured=False,
            local_dev_explicit=False,
        )


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_non_local_rejects_local_development_identity(environment: str) -> None:
    with pytest.raises(DeploymentConfigurationError, match="NEXUS_LOCAL_DEV"):
        validate_auth_configuration(
            environment=environment,
            oidc_configured=True,
            local_dev_explicit=True,
        )


def test_non_local_rejects_insecure_cookies_and_http_issuer() -> None:
    with pytest.raises(DeploymentConfigurationError, match="Secure"):
        validate_auth_configuration(
            environment="production",
            oidc_configured=True,
            local_dev_explicit=False,
            cookie_secure=False,
        )
    with pytest.raises(DeploymentConfigurationError, match="HTTPS"):
        validate_auth_configuration(
            environment="production",
            oidc_configured=True,
            local_dev_explicit=False,
            allow_http_issuer=True,
        )


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_non_local_requires_durable_execution_and_sessions(environment: str) -> None:
    with pytest.raises(DeploymentConfigurationError, match="Durable execution"):
        validate_persistence_configuration(
            environment=environment,
            durable_execution=False,
            durable_sessions=True,
        )
    with pytest.raises(DeploymentConfigurationError, match="Durable sessions"):
        validate_persistence_configuration(
            environment=environment,
            durable_execution=True,
            durable_sessions=False,
        )
    validate_persistence_configuration(
        environment=environment,
        durable_execution=True,
        durable_sessions=True,
    )
