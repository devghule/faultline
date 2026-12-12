import pytest

from faultline_api.settings import Settings


def test_crlf_env_values_are_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "Ov23abc\r")
    monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", " s3cret\r\n")
    s = Settings(_env_file=None)
    assert s.github_oauth_client_id == "Ov23abc"
    assert s.github_oauth_client_secret.get_secret_value() == "s3cret"


def test_production_placeholders_are_reported() -> None:
    s = Settings(_env_file=None)
    assert "ALERT_WEBHOOK_TOKEN" in s.insecure_defaults()
    assert "SESSION_SECRET" in s.insecure_defaults()
    ok = Settings(
        _env_file=None,
        alert_webhook_token="w" * 32,
        session_secret="s" * 32,
    )
    assert ok.insecure_defaults() == []
    demo = Settings(
        _env_file=None, alert_webhook_token="w" * 32, session_secret="s" * 32, demo_enabled=True
    )
    assert demo.insecure_defaults() == ["DEMO_IP_SALT", "DEMO_CHAOS_TOKEN"]
    short = Settings(
        _env_file=None,
        alert_webhook_token="w" * 32,
        session_secret="s" * 32,
        automation_token="abc",
    )
    assert short.insecure_defaults() == ["AUTOMATION_TOKEN (shorter than 32 characters)"]


def test_db_volume_accepts_kubernetes_quantities() -> None:
    assert Settings(_env_file=None, db_volume_bytes="2Gi").db_volume_bytes == 2 * 1024**3
    assert Settings(_env_file=None, db_volume_bytes="512Mi").db_volume_bytes == 512 * 1024**2


def test_production_refuses_to_start_with_placeholders() -> None:
    from faultline_api.main import check_production_settings

    with pytest.raises(RuntimeError, match="ALERT_WEBHOOK_TOKEN"):
        check_production_settings(
            Settings(_env_file=None, app_env="production", session_secret="s" * 32)
        )
    check_production_settings(
        Settings(_env_file=None, app_env="production", allow_insecure_defaults=True)
    )
    check_production_settings(Settings(_env_file=None))  # development: never blocks
