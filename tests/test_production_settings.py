import os
import subprocess
import sys
from pathlib import Path


def _run_production_settings_check(
    code: str, overrides: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "fund_raising.production",
            "SECRET_KEY": "test-only-production-settings-key",
        }
    )
    env.update(overrides)
    project_root = Path(__file__).resolve().parents[1]
    return subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        cwd=project_root,
        env=env,
        text=True,
    )


def test_production_settings_read_email_and_csrf_values_from_environment() -> (
    None
):
    check_settings = (
        "from django.conf import settings; "
        "assert settings.DEBUG is False; "
        "assert settings.EMAIL_USE_TLS is False; "
        "assert settings.EMAIL_USE_SSL is True; "
        "assert settings.CSRF_TRUSTED_ORIGINS == "
        "['https://api.example.com', 'https://admin.example.com']"
    )
    result = _run_production_settings_check(
        check_settings,
        {
            "EMAIL_USE_TLS": "false",
            "EMAIL_USE_SSL": "true",
            "CSRF_TRUSTED_ORIGINS": (
                "https://api.example.com, https://admin.example.com"
            ),
        },
    )

    assert result.returncode == 0, result.stderr


def test_production_settings_reject_conflicting_smtp_tls_modes() -> None:
    result = _run_production_settings_check(
        "from django.conf import settings; print(settings.EMAIL_USE_TLS)",
        {"EMAIL_USE_TLS": "true", "EMAIL_USE_SSL": "true"},
    )

    assert result.returncode != 0
    assert (
        "EMAIL_USE_TLS and EMAIL_USE_SSL cannot both be enabled"
        in result.stderr
    )
