from unittest.mock import MagicMock

from core.binary_manager import TESTED_IMMICH_GO_VERSION
from gui import ImmichGoGUI


def test_keyring_probe_warning(qapp, monkeypatch):
    """Probe failure during init should surface a warning when keyring is selected."""

    warn = MagicMock()
    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.warning", warn)
    monkeypatch.setattr(ImmichGoGUI, "check_binary_version", lambda self: None)
    monkeypatch.setattr(ImmichGoGUI, "load_configuration", lambda self: None)
    monkeypatch.setattr(ImmichGoGUI, "_probe_keyring", lambda self: False)

    gui = ImmichGoGUI()
    gui._conn_test_debounce.stop()
    gui._force_close = True
    gui.close()
    assert warn.called
    assert "keyring" in warn.call_args[0][2].lower()


def test_about_dialog_version_dynamic(gui, monkeypatch):
    captured = {}

    def fake_about(parent, title, text):
        captured["text"] = text

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.about", fake_about)
    monkeypatch.setattr("gui.mixins.menu._gui_version", lambda: "9.9.9-test")
    gui.show_about_dialog()
    assert "9.9.9-test" in captured["text"]
    assert f"v{TESTED_IMMICH_GO_VERSION}" in captured["text"]


def test_diagnostics_toml_redacts_secrets_at_any_level():
    from gui.mixins.diagnostics import _redact_diagnostics_toml

    out = _redact_diagnostics_toml(
        'api_key = "TOPSECRET1"\n'
        "[server]\n"
        'url = "https://user:URLPASS@h.example/?api_key=QUERYSECRET&x=1"\n'
        "[other]\n"
        'admin_api_key = "TOPSECRET2"\n'
        "[secrets]\n"
        'provider = "keyring"\n'
        "[form_state.x]\n"
        'api_key = "FORMSECRET"\n'
    )
    for leaked in ("TOPSECRET1", "URLPASS", "QUERYSECRET", "TOPSECRET2", "FORMSECRET"):
        assert leaked not in out
    assert 'provider = "keyring"' in out
    assert "h.example" in out


def test_diagnostics_log_text_scrubs_secret_assignments():
    from gui.mixins.diagnostics import _redact_diagnostics_text

    out = _redact_diagnostics_text(
        "x-api-key: LOGSECRET1 Authorization: Bearer LOGSECRET2 "
        "GET https://user:URLPASS@h.example/?token=QUERYSECRET ok"
    )
    for leaked in ("LOGSECRET1", "LOGSECRET2", "URLPASS", "QUERYSECRET"):
        assert leaked not in out


def test_diagnostics_toml_redacts_secret_named_table_and_secrets_entries():
    from gui.mixins.diagnostics import _redact_diagnostics_toml

    out = _redact_diagnostics_toml(
        '[api_key]\nvalue = "NESTEDSECRET"\n'
        "[secrets]\n"
        'provider = "keyring"\n'
        'value = "SECRETSENTRY"\n'
    )
    assert "NESTEDSECRET" not in out
    assert "SECRETSENTRY" not in out
    assert 'provider = "keyring"' in out


def test_diagnostics_log_text_scrubs_quoted_secret_values():
    from gui.mixins.diagnostics import _redact_diagnostics_text

    out = _redact_diagnostics_text(
        'x-api-key: "QUOTEDSECRET1" api_key=\'QUOTEDSECRET2\' done'
    )
    assert "QUOTEDSECRET1" not in out
    assert "QUOTEDSECRET2" not in out
