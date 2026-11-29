"""Operator access check.

``GET /auth/session`` tells the frontend whether writes are protected and whether the token
it holds (``Authorization: Bearer …``) is accepted. It is a read, so it is public; a wrong token
counts as a failed sign-in for the per-client failure limit, exactly as a refused write does.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel

from app.api.deps import get_app_settings
from app.core.config import Settings
from app.core.errors import DomainError
from app.core.security import AccessGuard, bearer_token, client_ip, token_matches

router = APIRouter(prefix="/auth", tags=["auth"])


class InvalidAdminTokenError(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    code = "admin_token_invalid"


class TooManyAuthFailuresError(DomainError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    code = "too_many_auth_failures"


class AuthSession(BaseModel):
    write_protection: bool
    authenticated: bool
    #: this deployment's resource limits (None = no extra limit), so the UI can show them
    max_solver_time_s: float | None = None
    max_training_episodes: int | None = None


def _session(settings: Settings, *, authenticated: bool) -> AuthSession:
    return AuthSession(
        write_protection=settings.protect_writes,
        authenticated=authenticated,
        max_solver_time_s=settings.solver_time_cap_s,
        max_training_episodes=settings.training_episodes_cap,
    )


@router.get(
    "/session", response_model=AuthSession, summary="Is the presented operator token valid?"
)
def session(
    request: Request, settings: Annotated[Settings, Depends(get_app_settings)]
) -> AuthSession:
    guard: AccessGuard = request.app.state.access_guard
    token = bearer_token(request)
    if not settings.protect_writes or token is None:
        return _session(settings, authenticated=False)
    if guard.auth_failures_exceeded(client_ip(request, settings.trusted_proxy_hops)):
        raise TooManyAuthFailuresError(
            "Too many failed operator sign-ins from this client. Wait a minute."
        )
    if not token_matches(settings, token):
        guard.record_auth_failure(request, "invalid_token")
        raise InvalidAdminTokenError("The operator token is not valid.")
    return _session(settings, authenticated=True)
