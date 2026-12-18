"""Rotating file logger for the GUI. Qt-free."""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler

from .config_manager import default_config_dir


class _PrivateRotatingFileHandler(RotatingFileHandler):
    """Rotating handler whose files are owner-only, rollovers included.

    The stock handler creates the post-rollover file with default
    permissions, which would quietly undo the 0600 on the first rotation.
    """

    def _open(self):
        if os.name != "posix":
            return super()._open()
        fd = os.open(self.baseFilename, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
        try:
            os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return os.fdopen(fd, self.mode, encoding=self.encoding, errors=self.errors)


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    log_dir = default_config_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "immich-go-gui.log"
    if os.name == "posix":
        # Logs carry server URLs, file paths and command previews.
        # Tighten rotated backups left by older versions too.
        paths = [(log_dir, 0o700), (log_file, 0o600)] + [
            (log_dir / f"immich-go-gui.log.{i}", 0o600) for i in (1, 2, 3)
        ]
        for path, mode in paths:
            try:
                if path.exists():
                    os.chmod(path, mode)
            except OSError:
                pass

    logger = logging.getLogger("immich_go_gui")
    logger.setLevel(level)
    if not logger.handlers:
        handler = _PrivateRotatingFileHandler(
            log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
        )
        logger.addHandler(handler)
    return logger
