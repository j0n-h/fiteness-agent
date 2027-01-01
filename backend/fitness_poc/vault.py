"""加密保存金鑰。主金鑰是獨立的檔案，和資料庫放在不同資料夾，只拿到資料庫的人解不開。"""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class Vault:
    def __init__(self, folder: Path):
        self.path = folder / "master.key"

    def lock(self, secret: str) -> str:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
                handle.write(Fernet.generate_key())
        return Fernet(self.path.read_bytes()).encrypt(secret.encode()).decode()

    def unlock(self, token: str) -> str | None:
        """主金鑰遺失或換過時回傳 None，由使用者重新輸入。"""
        try:
            return Fernet(self.path.read_bytes()).decrypt(token.encode()).decode()
        except (OSError, ValueError, InvalidToken):
            return None
