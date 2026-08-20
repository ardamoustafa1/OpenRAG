from types import SimpleNamespace

from app.compliance.data_retention import _message_retention_days
from app.core.config import settings


def test_uses_global_default_when_no_tenant_override():
    tenant = SimpleNamespace(settings={})
    assert _message_retention_days(tenant) == settings.DATA_RETENTION_MESSAGE_DAYS


def test_uses_tenant_override_when_valid():
    tenant = SimpleNamespace(settings={"data_retention": {"message_retention_days": 90}})
    assert _message_retention_days(tenant) == 90


def test_falls_back_on_invalid_override_type():
    tenant = SimpleNamespace(
        settings={"data_retention": {"message_retention_days": "not a number"}}
    )
    assert _message_retention_days(tenant) == settings.DATA_RETENTION_MESSAGE_DAYS


def test_falls_back_on_non_positive_override():
    tenant = SimpleNamespace(settings={"data_retention": {"message_retention_days": 0}})
    assert _message_retention_days(tenant) == settings.DATA_RETENTION_MESSAGE_DAYS


def test_falls_back_when_settings_is_none():
    tenant = SimpleNamespace(settings=None)
    assert _message_retention_days(tenant) == settings.DATA_RETENTION_MESSAGE_DAYS
