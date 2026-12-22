from __future__ import annotations

import asyncio
from contextlib import aclosing
from pathlib import Path
import tempfile
from typing import Any

from xkit.account import XAccount
from xkit.errors import AccountSuspended, AuthenticationError

# Use the same public web client identifier as the transport dependency.
from twscrape.account import TOKEN as X_WEB_BEARER


async def resolve_ct0(
    auth_token: str,
    *,
    proxy: str | None = None,
    timeout: float = 18.0,
) -> dict[str, str]:
    """
    Fetch a fresh `ct0` CSRF cookie (and optional `@screen_name`) from X using ONLY `auth_token`.
    Uses `curl_cffi` with Chrome TLS fingerprint impersonation.
    """
    from curl_cffi.requests import AsyncSession

    token = (auth_token or "").strip()
    if not token:
        raise ValueError("auth_token is empty")

    proxies = {"http": proxy, "https": proxy} if proxy else None
    ct0 = ""
    screen_name = ""

    async with AsyncSession(impersonate="chrome", proxies=proxies, timeout=timeout) as session:
        session.cookies.set("auth_token", token, domain=".x.com")
        session.cookies.set("auth_token", token, domain=".twitter.com")

        # Attempt 1: settings API (fast & sets ct0 in Set-Cookie)
        try:
            r1 = await session.get(
                "https://api.x.com/1.1/account/settings.json",
                headers={
                    "authorization": X_WEB_BEARER,
                    "x-twitter-auth-type": "OAuth2Session",
                    "x-twitter-active-user": "yes",
                },
            )
            ct0 = session.cookies.get("ct0") or r1.cookies.get("ct0") or ""
            if r1.status_code == 200:
                try:
                    screen_name = r1.json().get("screen_name", "") or ""
                except Exception:
                    pass
        except Exception:
            pass

        # Attempt 2: x.com/home fallback
        if not ct0:
            r2 = await session.get("https://x.com/home", allow_redirects=True)
            ct0 = session.cookies.get("ct0") or r2.cookies.get("ct0") or ""

        if not ct0:
            raise RuntimeError(
                "Failed to resolve ct0 from auth_token (token expired, account locked, or proxy needed)."
            )

        # Attempt 3: fetch @screen_name with freshly resolved ct0
        if not screen_name:
            try:
                r3 = await session.get(
                    "https://api.x.com/1.1/account/settings.json",
                    headers={
                        "authorization": X_WEB_BEARER,
                        "x-csrf-token": ct0,
                        "x-twitter-auth-type": "OAuth2Session",
                        "x-twitter-active-user": "yes",
                    },
                )
                if r3.status_code == 200:
                    screen_name = r3.json().get("screen_name", "") or ""
                elif r3.status_code in (401, 403):
                    raise AuthenticationError(f"auth_token rejected by X (HTTP {r3.status_code})")
            except RuntimeError:
                raise
            except Exception:
                pass

    return {"ct0": ct0, "screen_name": screen_name}


async def login_with_credentials(
    username: str,
    password: str,
    *,
    email: str = "",
    email_password: str = "",
    mfa_code: str = "",
    proxy: str | None = None,
    pool_db_path: str | Path | None = None,
) -> XAccount:
    """
    Login to X via `twscrape` using username + password (+ optional email & Base32 TOTP 2FA secret),
    returning an `XAccount` populated with `auth_token` and `ct0`.
    """
    from twscrape import AccountsPool

    async def _do_login(db_path: Path) -> XAccount:
        pool = AccountsPool(str(db_path))
        await pool.add_account(
            username=username,
            password=password,
            email=email or f"{username}@example.local",
            email_password=email_password or "placeholder",
            proxy=proxy or None,
            mfa_code=mfa_code or None,
        )
        await pool.login_all()
        accs = await pool.get_all()
        acc = next((a for a in accs if a.username.lower() == username.lower()), None)
        if not acc or not acc.active:
            err = getattr(acc, "error_msg", None) or "login failed / account inactive"
            raise AuthenticationError(f"X credential login failed for @{username}: {err}")
        cookies = getattr(acc, "cookies", {}) or {}
        return XAccount(
            auth_token=str(cookies.get("auth_token") or ""),
            ct0=str(cookies.get("ct0") or ""),
            username=acc.username,
            password=password,
            email=email,
            email_password=email_password,
            mfa_code=mfa_code,
            proxy=proxy or "",
            label=acc.username,
        )

    if pool_db_path is not None:
        return await _do_login(Path(pool_db_path))

    with tempfile.TemporaryDirectory() as tmpdir:
        return await _do_login(Path(tmpdir) / "login_pool.db")


async def verify_account(
    account: XAccount | str,
    *,
    ct0: str = "",
    proxy: str | None = None,
    probe_query: str = "NFT",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """
    Verify an X account (or bare `auth_token`) in an isolated temp `twscrape` pool.
    Detects expired tokens, `LatestTabSrpDenySuspendedUsers` suspends, and silent 0-tweet shadowbans.
    """
    from twscrape import API, AccountsPool
    from twscrape.models import parse_tweets

    if isinstance(account, str):
        acc = XAccount(auth_token=account, ct0=ct0, proxy=proxy or "", username="xkit_verify")
    else:
        acc = XAccount(**{**account.__dict__})
        if ct0 and not acc.ct0:
            acc.ct0 = ct0
        if proxy and not acc.proxy:
            acc.proxy = proxy

    resolved_info: dict[str, str] = {}
    if acc.auth_token and not acc.ct0 and not acc.cookies_json:
        resolved_info = await resolve_ct0(acc.auth_token, proxy=acc.proxy or None)
        acc.ct0 = resolved_info["ct0"]
        if resolved_info.get("screen_name"):
            acc.username = resolved_info["screen_name"]

    username = acc.username or "xkit_verify"
    cookies_str = acc.cookie_string()

    with tempfile.TemporaryDirectory() as tmpdir:
        pool = AccountsPool(str(Path(tmpdir) / "verify.db"))
        await pool.add_account(
            username=username,
            password=acc.password or "cookie_auth_placeholder",
            email=acc.email or f"{username}@example.local",
            email_password=acc.email_password or "cookie_auth_placeholder",
            proxy=acc.proxy or None,
            cookies=cookies_str or None,
            mfa_code=acc.mfa_code or None,
        )
        if not cookies_str:
            await pool.login_all()

        api = API(pool)
        found = 0
        err_text = ""

        async def _probe() -> None:
            nonlocal found, err_text
            async with aclosing(api.search_raw(probe_query, limit=2, kv={"product": "Latest"})) as gen:
                async for rep in gen:
                    try:
                        body = rep.json()
                    except Exception:
                        body = {}
                    errs = body.get("errors") or []
                    err_text = "; ".join(str(e.get("message", "")) for e in errs if isinstance(e, dict))
                    if "LatestTabSrpDenySuspendedUsers" in err_text or "suspended" in err_text.lower():
                        raise AccountSuspended(f"Account suspended on X: {err_text}")
                    found = len(list(parse_tweets(rep, limit=2)))
                    break

        try:
            await asyncio.wait_for(_probe(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise RuntimeError(f"Verification timed out after {timeout}s (likely rate-limited).") from exc

        if found == 0:
            raise RuntimeError(
                f"Search probe returned no results. Account status is inconclusive. {err_text}".strip()
            )

        return {
            "ok": True,
            "username": resolved_info.get("screen_name") or username,
            "ct0": acc.ct0,
            "ct0_resolved": bool(resolved_info.get("ct0")),
            "sample_tweets": found,
        }
