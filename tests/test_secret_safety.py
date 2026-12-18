"""Security guardrails: secrets must never leak into argv, display previews,
or anywhere a shell/process could expose them.

API keys are delivered exclusively via ``IMMICH_GO_*`` environment variables
(see ``build_environment``). These tests lock that invariant in so an AI agent
cannot regress it by accidentally emitting ``--api-key=<value>``.
"""

import tomllib

import pytest

from core.command_builder import build_plan_from_state
from core.flag_registry import REGISTRY

SECRET_API_KEY = "super-secret-api-key-12345"
SECRET_ADMIN_KEY = "admin-secret-key-67890"
SECRET_FROM_KEY = "from-source-secret-key-abcde"
ALL_SECRETS = (SECRET_API_KEY, SECRET_ADMIN_KEY, SECRET_FROM_KEY)

IMMICH_SOURCE_TABS = ("upload-immich", "archive-immich")


def _config_state():
    """
    Build representative server configuration containing API credentials and client settings.

    Returns:
        dict: Configuration values for the server URL, API keys, SSL verification, and client timeout.
    """
    return {
        "server": "http://localhost:2283",
        "api_key": SECRET_API_KEY,
        "admin_api_key": SECRET_ADMIN_KEY,
        "skip-ssl": False,
        "client_timeout_minutes": 60,
    }


def _tab_state(tab_key, tmp_path):
    """
    Build representative tab state for security-related command plan tests.

    Parameters:
        tab_key: The tab identifier whose state should be constructed.
        tmp_path: Temporary directory used to create input and output paths.

    Returns:
        dict: Tab state containing applicable paths and Immich source server credentials.
    """
    path = str(tmp_path / "src")
    out = str(tmp_path / "out")
    state: dict = {}
    if tab_key in (
        "archive-folder",
        "archive-gp",
        "archive-icloud",
        "archive-picasa",
        "archive-immich",
    ):
        state["write-to"] = out
    if tab_key != "archive-immich":
        state["path"] = path
    if tab_key in IMMICH_SOURCE_TABS:
        state["from-server"] = "http://source:2283"
        state["from-api-key"] = SECRET_FROM_KEY
        state["from-admin-api-key"] = SECRET_ADMIN_KEY
    return state


@pytest.mark.parametrize("tab_key", sorted(REGISTRY.server_required_tabs))
def test_secrets_never_in_argv(tab_key, tmp_path):
    """No secret value may appear in the executable argv list."""
    plan = build_plan_from_state(
        tab_key=tab_key,
        config_state=_config_state(),
        tab_state=_tab_state(tab_key, tmp_path),
        binary_path="./immich-go",
        base_env={},
    )
    assert not plan.errors, plan.errors
    joined = " ".join(plan.argv)
    for secret in ALL_SECRETS:
        assert secret not in joined, (
            f"Secret leaked into argv for {tab_key}: {secret!r}\nargv={plan.argv}"
        )


@pytest.mark.parametrize("tab_key", sorted(REGISTRY.server_required_tabs))
def test_secrets_never_in_display_argv(tab_key, tmp_path):
    """No secret value may appear in the display/preview argv list."""
    plan = build_plan_from_state(
        tab_key=tab_key,
        config_state=_config_state(),
        tab_state=_tab_state(tab_key, tmp_path),
        binary_path="./immich-go",
        base_env={},
    )
    assert not plan.errors, plan.errors
    joined = " ".join(plan.display_argv)
    for secret in ALL_SECRETS:
        assert secret not in joined, (
            f"Secret leaked into display_argv for {tab_key}: {secret!r}\n"
            f"display_argv={plan.display_argv}"
        )


@pytest.mark.parametrize("tab_key", sorted(REGISTRY.server_required_tabs))
def test_secrets_delivered_via_env(tab_key, tmp_path):
    """Secrets must be present in the env dict (delivered to the process)."""
    plan = build_plan_from_state(
        tab_key=tab_key,
        config_state=_config_state(),
        tab_state=_tab_state(tab_key, tmp_path),
        binary_path="./immich-go",
        base_env={},
    )
    assert not plan.errors, plan.errors
    env_values = set(plan.env.values())
    assert any(s in env_values for s in ALL_SECRETS), (
        f"No secret delivered via env for {tab_key}: {plan.env}"
    )


@pytest.mark.parametrize("tab_key", sorted(REGISTRY.serverless_tabs))
def test_serverless_tabs_never_receive_api_key_env(tab_key, tmp_path):
    """Verify that serverless tabs exclude API keys from the process environment."""
    plan = build_plan_from_state(
        tab_key=tab_key,
        config_state=_config_state(),
        tab_state={"path": str(tmp_path / "src"), "write-to": str(tmp_path / "out")},
        binary_path="./immich-go",
        base_env={},
    )
    assert not plan.errors, plan.errors
    for secret in ALL_SECRETS:
        assert secret not in plan.env.values(), (
            f"Serverless tab {tab_key} received a secret in env: {plan.env}"
        )


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_load_secrets_tightens_world_readable_file(tmp_path):
    import os
    import stat

    from core.config_manager import load_secrets

    path = tmp_path / "secrets.toml"
    path.write_text('api_key = "x"\n', encoding="utf-8")
    os.chmod(path, 0o644)
    assert load_secrets(path)["api_key"] == "x"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_save_config_is_owner_only(tmp_path):
    import stat

    from core.config_manager import save_config
    from core.models import AppConfig

    path = tmp_path / "config.toml"
    cfg = AppConfig()
    cfg.server_url = "https://user:pass@h.example"
    save_config(cfg, path=path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_save_server_url_drops_legacy_secret_values(tmp_path):
    from core.config_manager import save_server_url

    path = tmp_path / "config.toml"
    path.write_text(
        '[form_state.x]\napi_key = "LEGACYSECRET"\n'
        '[general]\ntheme = "dark"\n'
        '[secrets]\nprovider = "keyring"\n',
        encoding="utf-8",
    )
    save_server_url("https://h.example", path=path)
    text = path.read_text(encoding="utf-8")
    assert "LEGACYSECRET" not in text
    assert 'theme = "dark"' in text
    assert 'provider = "keyring"' in text
    assert tomllib.loads(text)["server"]["url"] == "https://h.example"


def test_inherited_secret_env_never_reaches_child():
    from core.command_builder import build_environment

    base = {
        "PATH": "/bin",
        "IMMICH_GO_UPLOAD_API_KEY": "INHERITEDSECRET",
        "IMMICH_GO_GUI_API_KEY": "GUISECRET",
    }
    serverless = build_environment("archive-folder", "", "", base_env=base)
    assert "INHERITEDSECRET" not in serverless.values()
    assert "GUISECRET" not in serverless.values()
    assert serverless["PATH"] == "/bin"
    upload = build_environment(
        "upload-folder", "http://localhost:2283", "REALKEY", base_env=base
    )
    assert upload["IMMICH_GO_UPLOAD_API_KEY"] == "REALKEY"


def test_server_url_with_credentials_is_rejected():
    from core.validation import validate_server_url

    ok, err = validate_server_url("https://user:URLPASS@h.example")
    assert ok is False
    assert "URLPASS" not in (err or "")
    assert validate_server_url("https://h.example/?api_key=x")[0] is False
    assert validate_server_url("https://h.example:2283")[0] is True


def test_display_masking_scrubs_url_userinfo():
    from core.command_builder import mask_command_for_display

    masked = mask_command_for_display(
        ["immich-go", "upload", "--server=https://user:URLPASS@h.example"]
    )
    assert not any("URLPASS" in part for part in masked)


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_app_log_file_and_dir_are_owner_only(tmp_path, monkeypatch):
    import logging
    import stat

    from core.logging_config import setup_logging

    monkeypatch.setattr("core.logging_config.default_config_dir", lambda: tmp_path)
    logger = logging.getLogger("immich_go_gui")
    saved = logger.handlers[:]
    logger.handlers.clear()
    try:
        log = setup_logging()
        log.info("probe")
        for handler in log.handlers:
            handler.flush()
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers[:] = saved
    assert stat.S_IMODE((tmp_path / "logs").stat().st_mode) == 0o700
    assert (
        stat.S_IMODE((tmp_path / "logs" / "immich-go-gui.log").stat().st_mode)
        == 0o600
    )


def test_save_server_url_strips_list_secrets_and_keeps_innocent_keys(tmp_path):
    from core.config_manager import save_server_url

    path = tmp_path / "config.toml"
    path.write_text(
        'capital = "keepme"\n'
        "[[creds]]\n"
        'api_key = "LISTSECRET"\n'
        "[secrets]\n"
        'provider = "keyring"\n'
        'value = "SECRETSENTRY"\n',
        encoding="utf-8",
    )
    save_server_url("https://h.example", path=path)
    text = path.read_text(encoding="utf-8")
    assert "LISTSECRET" not in text
    assert "SECRETSENTRY" not in text
    assert 'capital = "keepme"' in text
    assert 'provider = "keyring"' in text


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_app_log_stays_owner_only_after_rollover(tmp_path, monkeypatch):
    import logging
    import os
    import stat

    from core.logging_config import setup_logging

    logs = tmp_path / "logs"
    logs.mkdir()
    old_backup = logs / "immich-go-gui.log.1"
    old_backup.write_text("old\n", encoding="utf-8")
    os.chmod(old_backup, 0o644)

    monkeypatch.setattr("core.logging_config.default_config_dir", lambda: tmp_path)
    logger = logging.getLogger("immich_go_gui")
    saved = logger.handlers[:]
    logger.handlers.clear()
    try:
        log = setup_logging()
        log.info("probe")
        for handler in log.handlers:
            handler.flush()
            handler.doRollover()
        log.info("after rollover")
        for handler in log.handlers:
            handler.flush()
    finally:
        for handler in logger.handlers:
            handler.close()
        logger.handlers[:] = saved
    for name in ("immich-go-gui.log", "immich-go-gui.log.1", "immich-go-gui.log.2"):
        path = logs / name
        if path.exists():
            assert stat.S_IMODE(path.stat().st_mode) == 0o600, name


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_folder_upload_log_private_without_chmodding_existing_dir(
    tmp_path, monkeypatch
):
    import os
    import stat
    from datetime import UTC, datetime, timedelta
    from pathlib import Path

    from core.folder_runner import RunnerState, run_folder_upload
    from core.monitor_config import MonitorConfig

    monkeypatch.setattr("core.binary_manager.get_binary_path", lambda *a, **k: "")
    existing = tmp_path / "my-logs"
    existing.mkdir()
    os.chmod(existing, 0o755)
    state = RunnerState()
    state.reset()
    result = run_folder_upload(
        folder=str(tmp_path),
        config=MonitorConfig(),
        server_url="http://localhost:2283",
        api_key="k",
        since_utc=datetime.now(UTC) - timedelta(days=1),
        log_dir=str(existing),
        state=state,
    )
    assert stat.S_IMODE(Path(result.log_file).stat().st_mode) == 0o600
    # A pre-existing user-chosen log directory keeps its permissions.
    assert stat.S_IMODE(existing.stat().st_mode) == 0o755

    created = tmp_path / "new-logs"
    state.reset()
    run_folder_upload(
        folder=str(tmp_path),
        config=MonitorConfig(),
        server_url="http://localhost:2283",
        api_key="k",
        since_utc=datetime.now(UTC) - timedelta(days=1),
        log_dir=str(created),
        state=state,
    )
    assert stat.S_IMODE(created.stat().st_mode) == 0o700


@pytest.mark.skipif(__import__("os").name != "posix", reason="POSIX modes")
def test_profile_copy_tightens_copied_config_and_secrets(tmp_path, monkeypatch):
    import os
    import stat

    from core.profile_manager import (
        create_profile,
        profile_config_path,
        profile_secrets_path,
    )

    monkeypatch.setenv("IMMICH_GO_GUI_CONFIG", str(tmp_path / "config.toml"))
    create_profile("source")
    for path in (profile_config_path("source"), profile_secrets_path("source")):
        path.write_text('api_key = "x"\n', encoding="utf-8")
        os.chmod(path, 0o644)
    create_profile("copied", copy_from="source")
    for path in (profile_config_path("copied"), profile_secrets_path("copied")):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path


def test_album_and_connection_errors_never_echo_url_credentials():
    from unittest.mock import patch

    import requests

    from core.album_choice import AlbumFetchError, fetch_album_names
    from core.network import test_immich_connection

    url = "https://user:URLPASS@h.example"
    with patch(
        "requests.get", side_effect=requests.exceptions.ConnectionError("boom")
    ):
        with pytest.raises(AlbumFetchError) as excinfo:
            fetch_album_names(url, "k")
    assert "URLPASS" not in str(excinfo.value)

    with patch("requests.get", side_effect=RuntimeError(f"failed for {url}")):
        res = test_immich_connection(url, "k")
    assert res.ok is False
    assert "URLPASS" not in res.message
