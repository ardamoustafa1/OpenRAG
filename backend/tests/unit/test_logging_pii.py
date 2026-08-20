from app.core.logging import redact_pii_processor


def test_redacts_pii_in_event_message():
    event = {"event": "User submitted a form", "email_field": "user@example.com"}
    result = redact_pii_processor(None, "info", dict(event))
    assert "user@example.com" not in result["email_field"]
    assert "REDACTED_EMAIL" in result["email_field"]


def test_exempt_keys_are_never_scanned():
    event = {"event": "some event", "level": "info", "timestamp": "2026-01-01"}
    result = redact_pii_processor(None, "info", dict(event))
    assert result == event


def test_already_masked_values_are_skipped():
    event = {"password": "***MASKED***"}
    result = redact_pii_processor(None, "info", dict(event))
    assert result["password"] == "***MASKED***"


def test_non_string_values_pass_through():
    event = {"count": 42, "active": True, "data": None}
    result = redact_pii_processor(None, "info", dict(event))
    assert result == event


def test_clean_string_values_unchanged():
    event = {"message": "Document processed successfully"}
    result = redact_pii_processor(None, "info", dict(event))
    assert result["message"] == "Document processed successfully"
