from app.security.pii_detector import PIIType, pii_detector


def test_detects_email():
    matches = pii_detector.scan("Reach me at jane.smith@corp.com please.")
    assert any(m.type == PIIType.EMAIL for m in matches)


def test_detects_valid_credit_card_via_luhn():
    matches = pii_detector.scan("Card number: 4111 1111 1111 1111 expires soon.")
    assert any(m.type == PIIType.CREDIT_CARD for m in matches)


def test_rejects_invalid_credit_card_checksum():
    # 16 digits, right shape, but fails Luhn
    matches = pii_detector.scan("Random digits: 1234 5678 9012 3456 not a card.")
    assert not any(m.type == PIIType.CREDIT_CARD for m in matches)


def test_detects_valid_iban():
    matches = pii_detector.scan("IBAN: TR330006100519786457841326 for the transfer.")
    assert any(m.type == PIIType.IBAN for m in matches)


def test_rejects_invalid_iban_checksum():
    matches = pii_detector.scan(
        "IBAN: TR330006100519786457841327 is wrong by one digit."
    )
    assert not any(m.type == PIIType.IBAN for m in matches)


def test_detects_valid_tc_kimlik():
    matches = pii_detector.scan("TC Kimlik No: 10000000146 kayıtlıdır.")
    assert any(m.type == PIIType.TC_KIMLIK for m in matches)


def test_rejects_invalid_tc_kimlik_checksum():
    matches = pii_detector.scan("Numara: 12345678901 gecerli degil.")
    assert not any(m.type == PIIType.TC_KIMLIK for m in matches)


def test_detects_us_ssn():
    matches = pii_detector.scan("SSN on file: 123-45-6789.")
    assert any(m.type == PIIType.SSN for m in matches)


def test_detects_api_key():
    matches = pii_detector.scan(
        "Leaked secret: sk-abcdefghijklmnopqrstuvwxyz1234567890ABCD in the logs."
    )
    assert any(m.type == PIIType.API_KEY for m in matches)


def test_detects_phone_number():
    matches = pii_detector.scan("Call me at +90 532 123 4567 anytime.")
    assert any(m.type == PIIType.PHONE for m in matches)


def test_scan_empty_string():
    assert pii_detector.scan("") == []


def test_scan_clean_text_returns_no_matches():
    matches = pii_detector.scan("The quarterly report shows strong growth.")
    assert matches == []


def test_redact_mask_mode_replaces_with_type_label():
    redacted, matches = pii_detector.redact("Email me at a@b.com", mode="mask")
    assert "a@b.com" not in redacted
    assert "[REDACTED_EMAIL]" in redacted
    assert len(matches) == 1


def test_redact_hash_mode_is_deterministic_and_irreversible():
    text = "Email me at a@b.com"
    redacted1, _ = pii_detector.redact(text, mode="hash")
    redacted2, _ = pii_detector.redact(text, mode="hash")
    assert redacted1 == redacted2  # same input -> same fingerprint
    assert "a@b.com" not in redacted1
    assert "REDACTED_EMAIL_" in redacted1


def test_redact_no_pii_returns_original_text_unchanged():
    text = "Nothing sensitive here."
    redacted, matches = pii_detector.redact(text)
    assert redacted == text
    assert matches == []


def test_overlap_resolution_keeps_longest_match():
    # A valid IBAN contains many digits that could also look like a phone
    # number fragment — the IBAN (longer, checksum-validated) must win.
    text = "IBAN: TR330006100519786457841326"
    matches = pii_detector.scan(text)
    ibans = [m for m in matches if m.type == PIIType.IBAN]
    assert len(ibans) == 1
    # No other match should overlap the IBAN's span
    iban = ibans[0]
    for m in matches:
        if m is iban:
            continue
        assert m.end <= iban.start or m.start >= iban.end
