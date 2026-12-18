import re
import tomllib
import zipfile
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox

from core import (
    METADATA_PATH,
    TESTED_IMMICH_GO_VERSION,
    default_config_dir,
    default_config_path,
    get_config_load_warning,
)
from core.profile_manager import profile_dir
from core.version import get_app_version as _gui_version


_SECRET_KEY_PARTS = ("api", "secret", "password", "token", "authorization")
_URL_USERINFO_RE = re.compile(r"(://)[^/@\s]+@")
_URL_SECRET_QUERY_RE = re.compile(
    r"([?&](?:api[_-]?key|access[_-]?token|token|password|secret)=)[^&\s\"']+",
    re.IGNORECASE,
)
_LOG_SECRET_RE = re.compile(
    r"((?:x-api-key|authorization|api[_-]?key|access[_-]?token|password|secret)"
    r"\s*[:=]\s*[\"']?)(?:Bearer\s+)?[^\s,;\"']+",
    re.IGNORECASE,
)


def _scrub_url_secrets(value: str) -> str:
    """Remove URL userinfo and secret query values from a string."""
    value = _URL_USERINFO_RE.sub(r"\1***REDACTED***@", value)
    return _URL_SECRET_QUERY_RE.sub(r"\1***REDACTED***", value)


def _redact_diagnostics_text(text: str) -> str:
    """Scrub secret-looking assignments and URL credentials from log text."""
    return _scrub_url_secrets(_LOG_SECRET_RE.sub(r"\1***REDACTED***", text))


def _redact_diagnostics_toml(text: str) -> str:
    """Return TOML text with secret-like values redacted for diagnostics export.

    Redaction covers the whole document, not only legacy ``form_state``:
    a hand-edited or legacy config can carry a key at any level, and the
    server URL itself can embed userinfo or a secret query parameter.
    """
    try:
        data = tomllib.loads(text)
    except Exception:
        return "# [unparseable config omitted]\n"

    def _redact_value(key: str, value, in_secrets: bool = False):
        key_l = str(key).lower()
        # [secrets] provider = "keyring" names the store, not a secret.
        if key_l == "provider":
            return value
        if in_secrets:
            # Everything else under [secrets] is treated as a secret,
            # whatever the entry is called.
            return "***REDACTED***"
        if key_l == "secrets" and isinstance(value, dict):
            return {k: _redact_value(k, v, in_secrets=True) for k, v in value.items()}
        if any(part in key_l for part in _SECRET_KEY_PARTS):
            # Redact the whole value: a table like [api_key] value = "..."
            # must not leak through its innocuously named entries.
            return "***REDACTED***"
        if isinstance(value, dict):
            return {k: _redact_value(k, v) for k, v in value.items()}
        if isinstance(value, list):
            return [_redact_value(key, v) for v in value]
        if isinstance(value, str):
            return _scrub_url_secrets(value)
        return value

    data = {k: _redact_value(k, v) for k, v in data.items()}

    try:
        import tomli_w

        return tomli_w.dumps(data)
    except Exception:
        return "# [config redaction failed]\n"


class DiagnosticsMixin:
    def open_config_folder(self):
        from core.profile_manager import active_profile_name

        cfg_dir = profile_dir(active_profile_name())
        cfg_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(cfg_dir)))

    def open_log_folder(self):
        log_dir = default_config_dir() / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(log_dir)))

    def export_diagnostics(self):
        from core.profile_manager import global_profiles_path

        default_name = f"immich-go-diagnostics-{_gui_version()}.zip"
        dest, _ = QFileDialog.getSaveFileName(
            self,
            "Export Diagnostics",
            default_name,
            "Zip Archives (*.zip)",
        )
        if not dest:
            return
        if not dest.endswith(".zip"):
            dest += ".zip"

        cfg_dir = default_config_dir()
        log_dir = cfg_dir / "logs"
        meta_path = Path(METADATA_PATH)

        try:
            with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                summary = [
                    f"gui_version={_gui_version()}",
                    f"cli_target_version={TESTED_IMMICH_GO_VERSION}",
                ]
                warning = get_config_load_warning()
                if warning:
                    summary.append(f"config_load_warning={warning}")
                zf.writestr("summary.txt", "\n".join(summary) + "\n")

                cfg_path = default_config_path()
                if cfg_path.is_file():
                    zf.writestr(
                        "config.toml",
                        _redact_diagnostics_toml(cfg_path.read_text(encoding="utf-8")),
                    )

                profiles_path = global_profiles_path()
                if profiles_path.is_file():
                    zf.write(profiles_path, arcname="profiles.toml")

                if meta_path.is_file():
                    zf.write(meta_path, arcname="binary_metadata.json")

                if log_dir.is_dir():
                    logs = sorted(
                        log_dir.glob("*.log"),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    if logs:
                        tail = logs[0].read_text(encoding="utf-8", errors="replace")
                        if len(tail) > 200_000:
                            tail = tail[-200_000:]
                        zf.writestr("log_tail.txt", _redact_diagnostics_text(tail))

            QMessageBox.information(
                self,
                "Diagnostics Exported",
                f"Diagnostics package saved to:\n{dest}",
            )
        except OSError as exc:
            QMessageBox.critical(
                self,
                "Export Failed",
                f"Could not write diagnostics package:\n{exc}",
            )
