"""Exercises the OIDC login/callback routes end-to-end (through TestClient,
not just unit-testing helpers in isolation) — these previously referenced
`Tenant`, `oidc_service`, and `logger` without importing any of them.
Nothing caught that because no test actually invoked the route bodies (the
missing names only fail at call time, not at import time). These tests are
the regression guard for exactly that class of bug.
"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.responses import RedirectResponse
from fastapi.testclient import TestClient

from app.core.db import get_db_session
from app.main import app

# The route reads/writes request.session (Authlib's OAuth state), which
# requires SessionMiddleware — already installed by app.main, but TestClient
# needs cookies enabled to carry it across the two calls in the real flow.
client = TestClient(app)


def _tenant_with_oidc_config():
    from app.models.tenant import Tenant

    return Tenant(
        id=uuid.uuid4(),
        name="Test Tenant",
        slug="test",
        is_active=True,
        settings={
            "oidc_config": {
                "azure": {
                    "client_id": "abc",
                    "client_secret": "secret",
                    "server_metadata_url": "https://idp.example.com/.well-known/openid-configuration",
                }
            }
        },
    )


def _db_session_returning(obj):
    session = AsyncMock()
    mock_scalars = MagicMock()
    mock_scalars.first.return_value = obj
    mock_result = MagicMock()
    mock_result.scalars.return_value = mock_scalars
    session.execute.return_value = mock_result
    return session


def test_oidc_login_redirects_without_nameerror():
    tenant = _tenant_with_oidc_config()
    app.dependency_overrides[get_db_session] = lambda: _db_session_returning(tenant)

    fake_client = object()
    with (
        patch("app.api.v1.auth.oidc_service.get_client", return_value=fake_client),
        patch(
            "app.api.v1.auth.oidc_service.generate_login_url",
            new=AsyncMock(return_value=RedirectResponse(url="https://idp.example.com/authorize")),
        ),
    ):
        try:
            response = client.get(
                "/api/v1/auth/oidc/azure/login",
                params={"tenant": "test"},
                follow_redirects=False,
            )
        finally:
            app.dependency_overrides.clear()

    # A NameError inside the route surfaces as a 500 (or TestClient raising
    # the exception, depending on raise_server_exceptions) — either way this
    # is not a redirect. Assert the happy path actually completed.
    assert response.status_code in (302, 307)


def test_oidc_login_404_when_tenant_has_no_oidc_config():
    from app.models.tenant import Tenant

    tenant = Tenant(
        id=uuid.uuid4(), name="Test", slug="test", is_active=True, settings={}
    )
    app.dependency_overrides[get_db_session] = lambda: _db_session_returning(tenant)
    try:
        response = client.get(
            "/api/v1/auth/oidc/azure/login", params={"tenant": "test"}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


def test_oidc_login_404_when_tenant_not_found():
    app.dependency_overrides[get_db_session] = lambda: _db_session_returning(None)
    try:
        response = client.get(
            "/api/v1/auth/oidc/azure/login", params={"tenant": "unknown"}
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 404


def test_oidc_callback_without_session_state_is_rejected():
    """No `oidc_tenant_slug` in the session (i.e. no login was started) must
    be rejected, not raise — this also exercises the `logger`/`oidc_service`
    names in the callback branch that previously weren't imported."""
    tenant = _tenant_with_oidc_config()
    app.dependency_overrides[get_db_session] = lambda: _db_session_returning(tenant)
    # A fresh, cookie-less client — the module-level `client` may carry a
    # session cookie set by test_oidc_login_redirects_without_nameerror.
    fresh_client = TestClient(app)
    try:
        response = fresh_client.get("/api/v1/auth/oidc/azure/callback")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 400
