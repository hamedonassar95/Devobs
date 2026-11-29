"""Fail-closed authorization markers for explicitly controlled sealed-data jobs."""

from __future__ import annotations

from typing import Mapping


class SealedAccessError(ValueError):
    """Stable, content-free partition access denial."""

    def __init__(self, code: str = "sealed_access_approval_required") -> None:
        self.code = code
        super().__init__(code)


def sealed_access_authorized(confirm: bool, environment: Mapping[str, str]) -> bool:
    """Check explicit manual-dispatch markers; this does not replace GitHub review protection."""
    required = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main",
        "KI_HELDOUT_APPROVAL_CONFIRMED": "true",
        "KI_HELDOUT_ENV_REVIEWER_VERIFIED": "true",
    }
    return (
        type(confirm) is bool
        and confirm
        and isinstance(environment, Mapping)
        and all(environment.get(key) == value for key, value in required.items())
    )


def require_sealed_access(confirm: bool, environment: Mapping[str, str]) -> None:
    if not sealed_access_authorized(confirm, environment):
        raise SealedAccessError()
