from __future__ import annotations

import asyncio
import json
import random
import re
from typing import Any, Literal
from urllib.parse import urlparse

from xkit.errors import (
    AccountSuspended, ActionRejected, AuthenticationError, InvalidResponse,
    RateLimited,
)
from xkit.account import XAccount
from xkit.auth import X_WEB_BEARER, resolve_ct0

XActionType = Literal[
    "like",
    "unlike",
    "repost",
    "unrepost",
    "post",
    "delete_post",
    "follow",
    "unfollow",
]

GQL_OPS: dict[str, tuple[str, str]] = {
    "FavoriteTweet": ("lI07N6Otwv1PhnEgXILM7A", "FavoriteTweet"),
    "UnfavoriteTweet": ("ZYKSe-w7KEslx3JhSIk5LA", "UnfavoriteTweet"),
    "CreateRetweet": ("mbRO74GrOvSfRcJnlMapnQ", "CreateRetweet"),
    "DeleteRetweet": ("ZyZigVsNiFO6v1dEks1eWg", "DeleteRetweet"),
    "CreateTweet": ("wUgPBh9hEKhMMGlg8uDuFw", "CreateTweet"),
    "DeleteTweet": ("nxpZCY2K-I6QoFHAHeojFQ", "DeleteTweet"),
    "UserByScreenName": ("AMIBMjtxEEATh4z8V9GtRg", "UserByScreenName"),
}

TWEET_FEATURES: dict[str, bool] = {
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "c9s_tweet_anatomy_moderator_badge_enabled": True,
    "tweetypie_unmention_optimization_enabled": True,
    "responsive_web_edit_tweet_api_enabled": True,
    "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
    "view_counts_everywhere_api_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    "responsive_web_twitter_article_tweet_consumption_enabled": True,
    "tweet_awards_web_tipping_enabled": False,
    "longform_notetweets_rich_text_read_enabled": True,
    "longform_notetweets_inline_media_enabled": True,
    "rweb_video_timestamps_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "freedom_of_speech_not_reach_fetch_enabled": True,
    "standardized_nudges_misinfo": True,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "responsive_web_media_download_video_enabled": False,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_enhance_cards_enabled": False,
    "profile_label_improvements_pcf_label_in_post_enabled": True,
}

USER_FEATURES: dict[str, bool] = {
    "hidden_profile_subscriptions_enabled": True,
    "rweb_tipjar_consumption_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "subscriptions_verification_info_is_identity_verified_enabled": True,
    "subscriptions_verification_info_verified_since_enabled": True,
    "highlights_tweets_tab_enabled": True,
    "responsive_web_twitter_article_notes_tab_enabled": True,
    "subscriptions_feature_can_gift_premium": True,
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
}

_FRIENDSHIP_BASE_DATA: dict[str, int] = {
    "include_profile_interstitial_type": 1,
    "include_blocking": 1,
    "include_blocked_by": 1,
    "include_followed_by": 1,
    "include_want_retweets": 1,
    "include_mute_edge": 1,
    "include_can_dm": 1,
    "include_can_media_tag": 1,
    "include_ext_is_blue_verified": 1,
    "include_ext_verified_type": 1,
    "include_ext_profile_image_shape": 1,
    "skip_status": 1,
}


def extract_tweet_id(tweet_ref: str) -> str:
    raw = (tweet_ref or "").strip()
    if not raw:
        raise ValueError("Provide a tweet URL or numeric tweet_id")
    if raw.isdigit():
        return raw
    m = re.search(r"/status(?:es)?/(\d+)", raw)
    if m:
        return m.group(1)
    raise ValueError(f"Could not extract tweet_id from: {raw}")


def extract_user_target(user_ref: str) -> tuple[str, str]:
    raw = (user_ref or "").strip()
    if not raw:
        raise ValueError("Provide @username, profile URL, or numeric user_id")
    if raw.isdigit():
        return "id", raw
    if raw.startswith(("http://", "https://")):
        segments = [seg for seg in (urlparse(raw).path or "").split("/") if seg]
        if not segments:
            raise ValueError(f"Could not extract @username from URL: {raw}")
        handle = segments[0].lstrip("@").strip()
    else:
        handle = raw.lstrip("@").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", handle):
        raise ValueError(f"Invalid X username: {raw}")
    return "screen_name", handle


def _format_api_error(resp: Any, payload: Any = None) -> str:
    data = payload
    if data is None:
        try:
            data = resp.json()
        except Exception:
            data = None
    if isinstance(data, dict):
        errs = data.get("errors")
        if isinstance(errs, list) and errs:
            parts = []
            for e in errs:
                if isinstance(e, dict):
                    code = e.get("code")
                    msg = e.get("message") or e.get("name") or str(e)
                    parts.append(f"[{code}] {msg}" if code is not None else str(msg))
                else:
                    parts.append(str(e))
            return "; ".join(parts)
        if data.get("error"):
            return str(data["error"])
    text = (getattr(resp, "text", "") or "").strip()
    return f"HTTP {resp.status_code}: {text[:220]}" if text else f"HTTP {resp.status_code}"


class XActionClient:
    """Async client for X write mutations (like, repost, post/reply/quote, follow) via curl_cffi + XClIdGen."""

    def __init__(
        self,
        auth_token: str,
        *,
        ct0: str = "",
        proxy: str | None = None,
        session: Any | None = None,
        xclid: Any | None = None,
    ) -> None:
        self.auth_token = (auth_token or "").strip()
        if not self.auth_token:
            raise ValueError("auth_token is empty")
        self.ct0 = (ct0 or "").strip()
        self.proxy = (proxy or "").strip() or None
        self.screen_name = ""
        self._session = session
        self._own_session = session is None
        self._xclid = xclid

    async def __aenter__(self) -> XActionClient:
        await self._ensure_ready()
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def close(self) -> None:
        if self._own_session and self._session is not None:
            await self._session.close()
            self._session = None

    async def _ensure_ready(self) -> None:
        if not self.ct0:
            resolved = await resolve_ct0(self.auth_token, proxy=self.proxy)
            self.ct0 = resolved["ct0"]
            self.screen_name = resolved.get("screen_name", "")

        if self._session is None:
            from curl_cffi.requests import AsyncSession

            proxies = {"http": self.proxy, "https": self.proxy} if self.proxy else None
            self._session = AsyncSession(impersonate="chrome", proxies=proxies, timeout=25)

        self._apply_cookies()

        if self._xclid is None:
            try:
                from twscrape.xclid import XClIdGen

                self._xclid = await XClIdGen.create(
                    proxy=self.proxy,
                    cookies={"auth_token": self.auth_token, "ct0": self.ct0},
                )
            except Exception:
                self._xclid = None

    def _apply_cookies(self) -> None:
        assert self._session is not None
        for domain in (".x.com", ".twitter.com"):
            self._session.cookies.set("auth_token", self.auth_token, domain=domain)
            if self.ct0:
                self._session.cookies.set("ct0", self.ct0, domain=domain)

    def _headers(self, method: str, path: str, *, content_type: str = "application/json") -> dict[str, str]:
        hdrs = {
            "authorization": X_WEB_BEARER,
            "x-csrf-token": self.ct0,
            "x-twitter-auth-type": "OAuth2Session",
            "x-twitter-active-user": "yes",
            "origin": "https://x.com",
            "referer": "https://x.com/home",
        }
        if content_type:
            hdrs["content-type"] = content_type
        if self._xclid is not None:
            try:
                hdrs["x-client-transaction-id"] = self._xclid.calc(method, path)
            except Exception:
                pass
        return hdrs

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        form_data: dict[str, Any] | None = None,
    ) -> tuple[Any, dict[str, Any]]:
        await self._ensure_ready()
        assert self._session is not None

        url = f"https://x.com{path}"
        content_type = "application/x-www-form-urlencoded" if form_data is not None else "application/json"

        for attempt in range(2):
            headers = self._headers(method, path, content_type=content_type)
            if method.upper() == "GET":
                resp = await self._session.get(url, params=params, headers=headers)
            elif form_data is not None:
                resp = await self._session.post(url, data=form_data, headers=headers)
            else:
                resp = await self._session.post(url, json=json_body, headers=headers)

            if resp.status_code == 403 and attempt == 0:
                new_ct0 = self._session.cookies.get("ct0") or resp.cookies.get("ct0") or ""
                if new_ct0 and new_ct0 != self.ct0:
                    self.ct0 = new_ct0
                    self._apply_cookies()
                    continue
            break

        try:
            data = resp.json()
        except Exception:
            data = {}

        errors = data.get("errors") if isinstance(data, dict) else None
        if resp.status_code >= 400 or errors or (isinstance(data, dict) and data.get("error")):
            codes = {str(e.get("code")) for e in errors if isinstance(e, dict)} if isinstance(errors, list) else set()
            message = f"X API error ({_format_api_error(resp, data)})"
            if resp.status_code == 429 or "88" in codes:
                delay = getattr(resp, "headers", {}).get("Retry-After")
                raise RateLimited(message, int(delay) if str(delay).isdecimal() else None)
            if "64" in codes:
                raise AccountSuspended(message)
            if resp.status_code == 401 or "89" in codes:
                raise AuthenticationError(message)
            raise ActionRejected(message)
        if not isinstance(data, dict) or not data:
            raise InvalidResponse("Empty or invalid X response")
        return resp, data

    async def resolve_user(self, target: str) -> dict[str, Any]:
        kind, val = extract_user_target(target)
        if kind == "id":
            return {"user_id": val, "screen_name": "", "name": "", "followers_count": 0}

        qid, op_name = GQL_OPS["UserByScreenName"]
        path = f"/i/api/graphql/{qid}/{op_name}"
        _, data = await self._request(
            "GET",
            path,
            params={
                "variables": json.dumps({"screen_name": val, "withSafetyModeUserFields": True}),
                "features": json.dumps(USER_FEATURES),
            },
        )
        result = (((data.get("data") or {}).get("user") or {}).get("result")) or {}
        rest_id = str(result.get("rest_id") or "").strip()
        if not rest_id:
            raise RuntimeError(f"User @{val} not found on X")
        legacy = result.get("legacy") or {}
        following = None
        for key in ("relationship_perspectives", "legacy"):
            value = (result.get(key) or {}).get("following")
            if isinstance(value, bool):
                following = value
                break
        core = result.get("core") or {}
        return {
            "user_id": rest_id,
            "following": following,
            "screen_name": str(core.get("screen_name") or legacy.get("screen_name") or val),
            "name": str(core.get("name") or legacy.get("name") or ""),
            "followers_count": int(legacy.get("followers_count") or 0),
        }

    async def like(self, tweet_ref: str) -> dict[str, Any]:
        tweet_id = extract_tweet_id(tweet_ref)
        qid, op_name = GQL_OPS["FavoriteTweet"]
        _, data = await self._request(
            "POST",
            f"/i/api/graphql/{qid}/{op_name}",
            json_body={"variables": {"tweet_id": tweet_id}, "queryId": qid},
        )
        result = (data.get("data") or {}).get("favorite_tweet")
        if not result:
            raise InvalidResponse("Missing favorite_tweet confirmation")
        return {
            "ok": True,
            "action": "like",
            "tweet_id": tweet_id,
            "result": str(result),
            "ct0": self.ct0,
            "screen_name": self.screen_name,
        }

    async def unlike(self, tweet_ref: str) -> dict[str, Any]:
        tweet_id = extract_tweet_id(tweet_ref)
        qid, op_name = GQL_OPS["UnfavoriteTweet"]
        _, data = await self._request(
            "POST",
            f"/i/api/graphql/{qid}/{op_name}",
            json_body={"variables": {"tweet_id": tweet_id}, "queryId": qid},
        )
        result = (data.get("data") or {}).get("unfavorite_tweet")
        if not result:
            raise InvalidResponse("Missing unfavorite_tweet confirmation")
        return {
            "ok": True,
            "action": "unlike",
            "tweet_id": tweet_id,
            "result": str(result),
            "ct0": self.ct0,
            "screen_name": self.screen_name,
        }

    async def repost(self, tweet_ref: str) -> dict[str, Any]:
        tweet_id = extract_tweet_id(tweet_ref)
        qid, op_name = GQL_OPS["CreateRetweet"]
        _, data = await self._request(
            "POST",
            f"/i/api/graphql/{qid}/{op_name}",
            json_body={"variables": {"tweet_id": tweet_id, "dark_request": False}, "queryId": qid},
        )
        rt_id = str(
            ((((data.get("data") or {}).get("create_retweet") or {}).get("retweet_results") or {}).get("result") or {}).get("rest_id")
            or ""
        )
        if not rt_id:
            raise InvalidResponse("Missing retweet ID")
        return {
            "ok": True,
            "action": "repost",
            "tweet_id": tweet_id,
            "retweet_id": rt_id,
            "ct0": self.ct0,
            "screen_name": self.screen_name,
        }

    async def unrepost(self, tweet_ref: str) -> dict[str, Any]:
        tweet_id = extract_tweet_id(tweet_ref)
        qid, op_name = GQL_OPS["DeleteRetweet"]
        await self._request(
            "POST",
            f"/i/api/graphql/{qid}/{op_name}",
            json_body={"variables": {"source_tweet_id": tweet_id, "dark_request": False}, "queryId": qid},
        )
        return {
            "ok": True,
            "action": "unrepost",
            "tweet_id": tweet_id,
            "ct0": self.ct0,
            "screen_name": self.screen_name,
        }

    async def post(self, text: str, *, reply_to: str = "", quote_url: str = "") -> dict[str, Any]:
        body_text = (text or "").strip()
        if not body_text:
            raise ValueError("Tweet text cannot be empty")
        variables: dict[str, Any] = {
            "tweet_text": body_text,
            "dark_request": False,
            "media": {"media_entities": [], "possibly_sensitive": False},
            "semantic_annotation_ids": [],
        }
        reply_id = ""
        if (reply_to or "").strip():
            reply_id = extract_tweet_id(reply_to)
            variables["reply"] = {"in_reply_to_tweet_id": reply_id, "exclude_reply_user_ids": []}
        if (quote_url or "").strip():
            variables["attachment_url"] = quote_url.strip()

        qid, op_name = GQL_OPS["CreateTweet"]
        _, data = await self._request(
            "POST",
            f"/i/api/graphql/{qid}/{op_name}",
            json_body={"variables": variables, "features": TWEET_FEATURES, "queryId": qid},
        )
        result = ((((data.get("data") or {}).get("create_tweet") or {}).get("tweet_results") or {}).get("result")) or {}
        new_id = str(result.get("rest_id") or "")
        author_sn = (
            ((((result.get("core") or {}).get("user_results") or {}).get("result") or {}).get("legacy") or {}).get("screen_name")
            or self.screen_name
            or "i"
        )
        return {
            "ok": True,
            "action": "post",
            "tweet_id": new_id,
            "tweet_url": f"https://x.com/{author_sn}/status/{new_id}" if new_id else "",
            "text": body_text,
            "reply_to": reply_id,
            "quote_url": (quote_url or "").strip(),
            "ct0": self.ct0,
            "screen_name": author_sn if author_sn != "i" else self.screen_name,
        }

    async def delete_post(self, tweet_ref: str) -> dict[str, Any]:
        tweet_id = extract_tweet_id(tweet_ref)
        qid, op_name = GQL_OPS["DeleteTweet"]
        await self._request(
            "POST",
            f"/i/api/graphql/{qid}/{op_name}",
            json_body={"variables": {"tweet_id": tweet_id, "dark_request": False}, "queryId": qid},
        )
        return {
            "ok": True,
            "action": "delete_post",
            "tweet_id": tweet_id,
            "ct0": self.ct0,
            "screen_name": self.screen_name,
        }

    async def is_following(self, target: str) -> bool | None:
        return (await self.resolve_user(target)).get("following")

    async def follow(self, target: str, *, verify: bool = False) -> dict[str, Any]:
        return await self._friendship(target, True, verify)

    async def unfollow(self, target: str, *, verify: bool = False) -> dict[str, Any]:
        return await self._friendship(target, False, verify)

    async def _friendship(self, target: str, desired: bool, verify: bool) -> dict[str, Any]:
        user = await self.resolve_user(target)
        before = user.get("following")
        operation = "create" if desired else "destroy"
        _, data = await self._request(
            "POST",
            f"/i/api/1.1/friendships/{operation}.json",
            form_data={**_FRIENDSHIP_BASE_DATA, "user_id": user["user_id"]},
        )
        name = str(data.get("screen_name") or user["screen_name"])
        reported = data.get("following")
        following = reported if isinstance(reported, bool) else None
        verified = False
        reason = None
        if verify:
            following = None
            reason = "unknown"
            if name:
                try:
                    current = await self.resolve_user("@" + name)
                except (RuntimeError, ValueError, OSError):
                    reason = "lookup_failed"
                else:
                    if current["user_id"] != user["user_id"]:
                        reason = "identity_mismatch"
                    else:
                        following = current.get("following")
                        verified = following is desired
                        if following is not None:
                            reason = None if verified else "state_mismatch"
        return {
            "ok": verified if verify else True,
            "action": "follow" if desired else "unfollow",
            "target_user_id": user["user_id"],
            "target_screen_name": name,
            "following": following,
            "verified": verified,
            "verification_error": reason,
            "changed": before != following if verified and before is not None else None,
            "ct0": self.ct0,
            "screen_name": self.screen_name,
        }


async def run_action(
    action: XActionType,
    *,
    auth_token: str,
    ct0: str = "",
    proxy: str | None = None,
    target: str = "",
    text: str = "",
    reply_to: str = "",
    quote_url: str = "",
    verify: bool = False,
) -> dict[str, Any]:
    if verify and action not in ("follow", "unfollow"):
        raise ValueError("verify requires follow or unfollow")
    async with XActionClient(auth_token, ct0=ct0, proxy=proxy) as client:
        if action == "like":
            return await client.like(target)
        if action == "unlike":
            return await client.unlike(target)
        if action == "repost":
            return await client.repost(target)
        if action == "unrepost":
            return await client.unrepost(target)
        if action == "post":
            return await client.post(text, reply_to=reply_to, quote_url=quote_url)
        if action == "delete_post":
            return await client.delete_post(target)
        if action == "follow":
            return await client.follow(target, verify=verify)
        if action == "unfollow":
            return await client.unfollow(target, verify=verify)
        raise ValueError(f"Unknown action: {action}")


async def run_action_batch(
    action: XActionType,
    accounts: list[XAccount | dict[str, Any]],
    *,
    target: str = "",
    text: str = "",
    reply_to: str = "",
    quote_url: str = "",
    concurrency: int = 2,
    delay_range: tuple[float, float] = (1.5, 4.0),
) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(idx: int, acc_obj: XAccount | dict[str, Any]) -> dict[str, Any]:
        acc = acc_obj.to_dict() if isinstance(acc_obj, XAccount) else acc_obj
        label = acc.get("label") or acc.get("username") or f"acc-{idx + 1}"
        async with sem:
            if idx > 0 and delay_range[1] > 0:
                await asyncio.sleep(random.uniform(delay_range[0], delay_range[1]))
            try:
                res = await run_action(
                    action,
                    auth_token=acc.get("auth_token") or "",
                    ct0=acc.get("ct0") or "",
                    proxy=acc.get("proxy") or None,
                    target=target,
                    text=text,
                    reply_to=reply_to,
                    quote_url=quote_url,
                )
                return {"label": label, "username": res.get("screen_name") or acc.get("username") or "", **res}
            except Exception as exc:
                return {"ok": False, "action": action, "label": label, "username": acc.get("username") or "", "error": str(exc)}

    return list(await asyncio.gather(*(_one(i, a) for i, a in enumerate(accounts))))
