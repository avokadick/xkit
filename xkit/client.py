from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from xkit.account import XAccount
from xkit.actions import XActionClient
from xkit.auth import resolve_ct0, verify_account
from xkit.oauth import authorize_oauth
from xkit.search import search_tweets


class XClient:
    """
    Unified high-level async client for a single X (Twitter) account.

    Example:
        async with XClient(auth_token="...", proxy="http://...") as x:
            await x.verify()
            oauth_res = await x.oauth("https://x.com/i/oauth2/authorize?...")
            await x.like("https://x.com/user/status/1234567890")
            await x.repost("https://x.com/user/status/1234567890")
            await x.follow("@inkonchain")
            await x.post("gm!")
            tweets = await x.search("(\"free mint\") -filter:retweets", limit=20)
    """

    def __init__(
        self,
        auth_token: str = "",
        *,
        ct0: str = "",
        proxy: str = "",
        username: str = "",
        account: XAccount | None = None,
    ) -> None:
        if account is not None:
            self.account = XAccount(**{**account.__dict__})
            if auth_token:
                self.account.auth_token = auth_token
            if ct0:
                self.account.ct0 = ct0
            if proxy:
                self.account.proxy = proxy
            if username:
                self.account.username = username
        else:
            self.account = XAccount(
                auth_token=auth_token.strip(),
                ct0=ct0.strip(),
                proxy=proxy.strip(),
                username=username.strip(),
            )
        self._action_client: XActionClient | None = None

    @classmethod
    def from_env(cls) -> XClient:
        token = os.getenv("X_AUTH_TOKEN", "").strip()
        if not token:
            raise ValueError("Set X_AUTH_TOKEN")
        return cls(auth_token=token, proxy=os.getenv("X_PROXY", ""))

    @classmethod
    def from_account(cls, account: XAccount) -> XClient:
        return cls(account=account)

    @classmethod
    def from_line(cls, line: str, *, default_proxy: str = "") -> XClient:
        return cls(account=XAccount.from_line(line, default_proxy=default_proxy))

    async def __aenter__(self) -> XClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def close(self) -> None:
        if self._action_client is not None:
            await self._action_client.close()
            self._action_client = None

    async def ensure_ct0(self) -> str:
        if not self.account.ct0:
            res = await resolve_ct0(self.account.auth_token, proxy=self.account.proxy or None)
            self._update_ct0(res["ct0"])
            if res.get("screen_name") and not self.account.username:
                self.account.username = res["screen_name"]
        return self.account.ct0

    def _actions(self) -> XActionClient:
        if self._action_client is None:
            self._action_client = XActionClient(
                self.account.auth_token,
                ct0=self.account.ct0,
                proxy=self.account.proxy or None,
            )
        return self._action_client

    def _update_ct0(self, value: str) -> None:
        self.account.ct0 = value
        if self._action_client is not None:
            self._action_client.ct0 = value

    def _sync_from_res(self, res: dict[str, Any]) -> dict[str, Any]:
        if res.get("ct0"):
            self._update_ct0(str(res["ct0"]))
        if res.get("screen_name") and not self.account.username:
            self.account.username = str(res["screen_name"])
        return res

    # ---- Auth & health ----

    async def verify(self, *, probe_query: str = "NFT", timeout: float = 15.0) -> dict[str, Any]:
        res = await verify_account(self.account, probe_query=probe_query, timeout=timeout)
        if res.get("ct0"):
            self._update_ct0(str(res["ct0"]))
        if res.get("username") and res["username"] != "xkit_verify":
            self.account.username = str(res["username"])
        return res

    # ---- OAuth 2.0 & 1.0a ----

    async def oauth(
        self,
        oauth_url: str,
        *,
        follow_callback: bool = False,
        extra_cookies: dict[str, str] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        res = await authorize_oauth(
            oauth_url,
            self.account.auth_token,
            ct0=self.account.ct0,
            proxy=self.account.proxy or None,
            follow_callback=follow_callback,
            extra_cookies=extra_cookies,
            extra_headers=extra_headers,
        )
        return self._sync_from_res(res)

    # ---- Write actions ----

    async def resolve_user(self, target: str) -> dict[str, Any]:
        actions = self._actions()
        try:
            return await actions.resolve_user(target)
        finally:
            if actions.ct0:
                self._update_ct0(actions.ct0)

    async def like(self, tweet_ref: str) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().like(tweet_ref))

    async def unlike(self, tweet_ref: str) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().unlike(tweet_ref))

    async def repost(self, tweet_ref: str) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().repost(tweet_ref))

    async def unrepost(self, tweet_ref: str) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().unrepost(tweet_ref))

    async def post(self, text: str, *, reply_to: str = "", quote_url: str = "") -> dict[str, Any]:
        return self._sync_from_res(await self._actions().post(text, reply_to=reply_to, quote_url=quote_url))

    async def delete_post(self, tweet_ref: str) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().delete_post(tweet_ref))

    async def is_following(self, target: str) -> bool | None:
        return (await self.resolve_user(target)).get("following")

    async def follow(self, target: str, *, verify: bool = False) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().follow(target, verify=verify))

    async def unfollow(self, target: str, *, verify: bool = False) -> dict[str, Any]:
        return self._sync_from_res(await self._actions().unfollow(target, verify=verify))

    # ---- Search & timeline ----

    async def search(
        self,
        query: str,
        *,
        limit: int = 20,
        product: Literal["Latest", "Top"] = "Latest",
        pool_db_path: str | Path | None = None,
    ) -> list[dict[str, Any]]:
        return await search_tweets(
            query,
            self.account,
            limit=limit,
            product=product,
            pool_db_path=pool_db_path,
        )
