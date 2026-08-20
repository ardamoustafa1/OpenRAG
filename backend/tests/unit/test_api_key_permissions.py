"""ApiKey.permissions is stored but was never enforced anywhere — these tests
lock in the ApiKeyPermissionChecker behavior added in dependencies.py.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.dependencies import ApiKeyPermissionChecker


def _user() -> SimpleNamespace:
    return SimpleNamespace(id=uuid.uuid4(), role="viewer")


def _request(api_key_permissions):
    return SimpleNamespace(state=SimpleNamespace(api_key_permissions=api_key_permissions))


def test_jwt_auth_bypasses_scope_check():
    """request.state.api_key_permissions is None for JWT sessions — unscoped."""
    checker = ApiKeyPermissionChecker("documents:write")
    user = _user()
    assert checker(_request(None), user) is user


def test_api_key_with_empty_permissions_is_unrestricted():
    """Empty list = key predates scoping, or was deliberately left open."""
    checker = ApiKeyPermissionChecker("documents:write")
    user = _user()
    assert checker(_request([]), user) is user


def test_api_key_with_matching_permission_passes():
    checker = ApiKeyPermissionChecker("documents:write")
    user = _user()
    assert checker(_request(["documents:write", "documents:read"]), user) is user


def test_api_key_missing_permission_is_rejected():
    checker = ApiKeyPermissionChecker("documents:write")
    user = _user()
    with pytest.raises(HTTPException) as exc_info:
        checker(_request(["documents:read"]), user)
    assert exc_info.value.status_code == 403
