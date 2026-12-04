import pytest

from faultline_api.settings import Settings


def test_crlf_env_values_are_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "Ov23abc\r")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", " s3cret\r\n")
    s = Settings(_env_file=None)
    assert s.github_oauth_client_id == "Ov23abc"
    assert s.github_oauth_client_secret.get_secret_value() == "s3cret"
