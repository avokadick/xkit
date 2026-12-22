from __future__ import annotations

from contextlib import aclosing
from pathlib import Path
import tempfile
from typing import Any, Literal

from xkit.account import XAccount
from xkit.errors import AccountSuspended
from xkit.auth import resolve_ct0


def _normalize_tweet(tweet: Any) -> dict[str, Any]:
    user = getattr(tweet, "user", None)
    username = getattr(user, "username", None) or "unknown"
    display_name = getattr(user, "displayname", None) or ""
    followers = int(getattr(user, "followersCount", 0) or 0)
    tweet_id = str(getattr(tweet, "id_str", None) or getattr(tweet, "id", ""))
    date_val = getattr(tweet, "date", None)
    created_iso = date_val.isoformat() if hasattr(date_val, "isoformat") else ""

    urls: list[str] = []
    for link in getattr(tweet, "links", None) or []:
        u = getattr(link, "url", None) or (link.get("url") if isinstance(link, dict) else None)
        if u:
            urls.append(str(u))

    return {
        "tweet_id": tweet_id,
        "author_handle": username,
        "author_name": display_name,
        "author_followers": followers,
        "text": str(getattr(tweet, "rawContent", "") or ""),
        "tweet_url": str(getattr(tweet, "url", None) or f"https://x.com/{username}/status/{tweet_id}"),
        "created_at": created_iso,
        "likes": int(getattr(tweet, "likeCount", 0) or 0),
        "retweets": int(getattr(tweet, "retweetCount", 0) or 0),
        "replies": int(getattr(tweet, "replyCount", 0) or 0),
        "views": int(getattr(tweet, "viewCount", 0) or 0),
        "urls": urls,
    }


async def _prepare_pool(
    accounts: list[XAccount],
    db_path: Path,
) -> Any:
    from twscrape import AccountsPool

    pool = AccountsPool(str(db_path))
    existing = {a.username for a in await pool.get_all()}

    for idx, acc in enumerate(accounts, start=1):
        username = acc.username or f"xkit_acc_{idx}"
        if acc.auth_token and not acc.ct0 and not acc.cookies_json:
            resolved = await resolve_ct0(acc.auth_token, proxy=acc.proxy or None)
            acc.ct0 = resolved["ct0"]
            if resolved.get("screen_name"):
                acc.username = resolved["screen_name"]
                username = acc.username
        cookies_str = acc.cookie_string()
        if username not in existing:
            await pool.add_account(
                username=username,
                password=acc.password or "cookie_auth_placeholder",
                email=acc.email or f"{username}@example.local",
                email_password=acc.email_password or "cookie_auth_placeholder",
                proxy=acc.proxy or None,
                cookies=cookies_str or None,
                mfa_code=acc.mfa_code or None,
            )
            existing.add(username)

    need_login = [a for a in await pool.get_all() if not a.active and a.password != "cookie_auth_placeholder"]
    if need_login:
        await pool.login_all()

    active = [a for a in await pool.get_all() if a.active]
    if not active:
        raise RuntimeError("No active X accounts available in twscrape pool.")
    return pool


async def search_tweets(
    query: str,
    accounts: XAccount | list[XAccount],
    *,
    limit: int = 20,
    product: Literal["Latest", "Top"] = "Latest",
    pool_db_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    """
    Search X using `twscrape` (`SearchTimeline` Latest/Top) or fetch `@username` timeline.
    Detects HTTP 200 `LatestTabSrpDenySuspendedUsers` suspends and fails fast.
    """
    from twscrape import API
    from twscrape.models import parse_tweets

    if not query.strip() or limit < 1 or product not in ("Latest", "Top"):
        raise ValueError("Provide a nonempty query, positive limit and Latest or Top")
    acc_list = [accounts] if isinstance(accounts, XAccount) else list(accounts)
    if not acc_list:
        raise ValueError("Provide at least one XAccount")

    async def _run(db_path: Path) -> list[dict[str, Any]]:
        pool = await _prepare_pool(acc_list, db_path)
        api = API(pool)
        out: list[dict[str, Any]] = []
        stripped = query.strip()

        if stripped.startswith("@") and " " not in stripped:
            user = await api.user_by_login(stripped.lstrip("@"))
            if not user:
                return []
            async for tw in api.user_tweets(user.id, limit=limit):
                out.append(_normalize_tweet(tw))
                if len(out) >= limit:
                    break
            return out

        kv = {"product": "Top" if product == "Top" else "Latest"}
        async with aclosing(api.search_raw(stripped, limit=-1, kv=kv)) as gen:
            async for rep in gen:
                try:
                    body = rep.json()
                except Exception:
                    body = {}
                errs = body.get("errors") or []
                err_text = "; ".join(str(e.get("message", "")) for e in errs if isinstance(e, dict))
                if "LatestTabSrpDenySuspendedUsers" in err_text or "suspended" in err_text.lower():
                    raise AccountSuspended(f"X account suspended during search: {err_text}")
                for tw in parse_tweets(rep, limit=limit - len(out)):
                    out.append(_normalize_tweet(tw))
                    if len(out) >= limit:
                        break
                if len(out) >= limit:
                    break
        return out

    if pool_db_path is not None:
        return await _run(Path(pool_db_path))

    with tempfile.TemporaryDirectory() as tmpdir:
        return await _run(Path(tmpdir) / "search_pool.db")
