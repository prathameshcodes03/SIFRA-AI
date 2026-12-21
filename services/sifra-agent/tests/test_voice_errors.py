from app.voice.errors import classify_provider_error


class FakeAPIError(Exception):
    def __init__(self, status_code=None, body=None, headers=None, message="provider failed"):
        super().__init__(message)
        self.status_code = status_code
        self.body = body
        self.headers = headers or {}


def test_invalid_key_is_actionable_and_not_retryable():
    info = classify_provider_error(FakeAPIError(401))
    assert info.code == "invalid_api_key"
    assert info.retryable is False
    assert "VAAYA_API_KEY" in info.message


def test_credits_exhausted_never_falls_back_to_paid():
    for exc in (
        FakeAPIError(402),
        FakeAPIError(400, body={"code": "credits_required"}),
        FakeAPIError(message="insufficient_quota"),
    ):
        info = classify_provider_error(exc)
        assert info.code == "credits_exhausted"
        assert info.retryable is False
        assert "No paid fallback" in info.message


def test_rate_limit_reads_retry_after():
    info = classify_provider_error(
        FakeAPIError(429, headers={"retry-after": "30"}, body={"retry_after_seconds": 30})
    )
    assert info.code == "rate_limited"
    assert info.retryable is True
    assert info.retry_after_s == 30.0


def test_timeout_is_retryable():
    class APITimeoutError(Exception):
        pass

    info = classify_provider_error(APITimeoutError("request timed out"))
    assert info.code == "timeout"
    assert info.retryable is True


def test_server_error_is_provider_unavailable():
    info = classify_provider_error(FakeAPIError(503))
    assert info.code == "provider_unavailable"
    assert info.retryable is True


def test_unknown_error_is_generic():
    info = classify_provider_error(ValueError("weird"))
    assert info.code == "provider_error"
    assert info.retryable is False


def test_classification_never_echoes_secrets():
    info = classify_provider_error(FakeAPIError(401, message="bad key sk-super-secret"))
    assert "sk-super-secret" not in info.message
