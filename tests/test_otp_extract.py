from strex_bot.services.otp import extract_otp


def test_extract_simple_4_digit() -> None:
    assert extract_otp("Your WhatsApp code is 1234") == "1234"


def test_extract_6_digit_prefers_longest() -> None:
    assert extract_otp("Code: 123456 (msg id 99)") == "123456"


def test_extract_grouped() -> None:
    assert extract_otp("Use code 123-456 to verify") == "123456"


def test_extract_no_digits() -> None:
    assert extract_otp("Hello there") is None


def test_extract_empty() -> None:
    assert extract_otp("") is None


def test_extract_facebook_style() -> None:
    msg = "FB-12345 is your Facebook confirmation code"
    assert extract_otp(msg) == "12345"


def test_extract_too_short() -> None:
    # 3 digits is not an OTP per our rule.
    assert extract_otp("Pin: 123 — please call") is None
