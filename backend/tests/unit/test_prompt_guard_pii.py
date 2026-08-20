from app.security.prompt_guard import PromptGuard


def test_sanitize_output_redacts_pii_by_default():
    text = "Sure, contact support at admin@company.com for help."
    sanitized = PromptGuard.sanitize_output(text)
    assert "admin@company.com" not in sanitized
    assert "REDACTED_EMAIL" in sanitized


def test_sanitize_output_can_disable_pii_redaction():
    text = "Contact admin@company.com for help."
    sanitized = PromptGuard.sanitize_output(text, redact_pii=False)
    assert "admin@company.com" in sanitized


def test_sanitize_output_still_masks_internal_secrets():
    text = "Key: sk-" + "a" * 48
    sanitized = PromptGuard.sanitize_output(text)
    assert "sk-" + "a" * 48 not in sanitized
    assert "***MASKED***" in sanitized


def test_sanitize_output_empty_string():
    assert PromptGuard.sanitize_output("") == ""


def test_sanitize_output_clean_text_unchanged():
    text = "The quarterly report is ready for review."
    assert PromptGuard.sanitize_output(text) == text
