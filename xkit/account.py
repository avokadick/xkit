from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class XAccount:
    """Normalized X (Twitter) account container usable across auth, oauth, actions, and search."""

    auth_token: str = field(default="", repr=False)
    ct0: str = field(default="", repr=False)
    username: str = ""
    password: str = field(default="", repr=False)
    email: str = ""
    email_password: str = field(default="", repr=False)
    mfa_code: str = field(default="", repr=False)
    proxy: str = field(default="", repr=False)
    label: str = ""
    cookies_json: str = field(default="", repr=False)
    extra: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def display_name(self) -> str:
        return self.label or self.username or "unnamed"

    def cookie_string(self) -> str:
        if self.cookies_json.strip():
            return self.cookies_json.strip()
        parts: list[str] = []
        if self.auth_token.strip():
            parts.append(f"auth_token={self.auth_token.strip()}")
        if self.ct0.strip():
            parts.append(f"ct0={self.ct0.strip()}")
        return "; ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label or self.username,
            "username": self.username,
            "password": self.password,
            "email": self.email,
            "email_password": self.email_password,
            "mfa_code": self.mfa_code,
            "auth_token": self.auth_token,
            "ct0": self.ct0,
            "cookies_json": self.cookies_json,
            "proxy": self.proxy,
        }

    @classmethod
    def from_line(cls, line: str, *, default_proxy: str = "", index: int = 1) -> XAccount:
        """
        Parse common single-line account formats:
          - `<auth_token>`
          - `<label> | <auth_token>`
          - `<label> | <auth_token> | <proxy>`
          - `<username>:<password>:<2fa_totp>:<auth_token>`
          - `<username>:<password>:<email>:<email_pass>:<2fa_totp>:<auth_token>`
          - `<label>:<auth_token>`
        """
        raw = line.strip()
        if not raw:
            raise ValueError("Empty account line")

        username = password = email = email_password = mfa_code = token = label = ""
        proxy = default_proxy.strip()

        if "|" in raw:
            parts = [p.strip() for p in raw.split("|")]
            label = parts[0] or f"Acc #{index}"
            token = parts[1] if len(parts) > 1 else ""
            if len(parts) > 2 and parts[2]:
                proxy = parts[2]
        elif ":" in raw and "://" not in raw:
            cparts = [p.strip() for p in raw.split(":")]
            if len(cparts) == 4:
                username, password, mfa_code, token = cparts
                label = username or f"Acc #{index}"
            elif len(cparts) == 6:
                username, password, email, email_password, mfa_code, token = cparts
                label = username or f"Acc #{index}"
            elif len(cparts) == 2:
                label, token = cparts
                username = label
            else:
                label = f"Acc #{index}"
                token = cparts[-1]
        else:
            label = f"Acc #{index}"
            token = raw

        return cls(
            auth_token=token,
            username=username,
            password=password,
            email=email,
            email_password=email_password,
            mfa_code=mfa_code,
            proxy=proxy,
            label=label,
        )

    @classmethod
    def load_file(cls, path: str | Path, *, default_proxy: str = "") -> list[XAccount]:
        """Load newline-separated accounts from a text file (skips blank lines & # comments)."""
        p = Path(path)
        accounts: list[XAccount] = []
        for idx, line in enumerate(p.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            accounts.append(cls.from_line(stripped, default_proxy=default_proxy, index=idx))
        return accounts
