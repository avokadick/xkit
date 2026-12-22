from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import xkit
from xkit import XAccount, XActionClient, XClient, detect_oauth_protocol, extract_tweet_id, extract_user_target
import xkit.oauth as xkit_oauth


class _FakeCookies:
    def __init__(self, initial: dict[str, str] | None = None) -> None:
        self._data: dict[str, str] = dict(initial or {})

    def set(self, name: str, value: str, domain: str | None = None) -> None:
        self._data[name] = value

    def get(self, name: str, default: str | None = None) -> str | None:
        return self._data.get(name, default)


class _FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        *,
        json_data: Any = None,
        text: str = "",
        headers: dict[str, str] | None = None,
        cookies: dict[str, str] | None = None,
        url: str = "",
    ) -> None:
        self.status_code = status_code
        self._json_data = json_data
        self.text = text or (json.dumps(json_data) if json_data is not None else "")
        self.headers = headers or {}
        self.cookies = _FakeCookies(cookies)
        self.url = url

    def json(self) -> Any:
        if self._json_data is None:
            raise ValueError("not json")
        return self._json_data


class _FakeSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.cookies = _FakeCookies()

    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def close(self) -> None:
        return None

    async def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        return self._handler("GET", url, kwargs, self)

    async def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        return self._handler("POST", url, kwargs, self)


class _FakeXClId:
    def calc(self, method: str, path: str) -> str:
        return f"xclid_{method}_{path.rsplit('/', 1)[-1]}"


def test_account_parsers_and_file_loading(tmp_path: Path):
    a1 = XAccount.from_line("user1:pass1:TOTPSECRET:aaaa1111bbbb2222")
    assert a1.username == "user1"
    assert a1.password == "pass1"
    assert a1.mfa_code == "TOTPSECRET"
    assert a1.auth_token == "aaaa1111bbbb2222"

    a2 = XAccount.from_line("Burner #2 | cccc3333dddd4444 | http://u:p@1.2.3.4:8080")
    assert a2.label == "Burner #2"
    assert a2.auth_token == "cccc3333dddd4444"
    assert a2.proxy == "http://u:p@1.2.3.4:8080"

    f = tmp_path / "accs.txt"
    f.write_text("# comment\n\nuser1:pass1:MFA1:tok1\nLabel2 | tok2\n", encoding="utf-8")
    loaded = XAccount.load_file(f, default_proxy="http://default:8080")
    assert len(loaded) == 2
    assert loaded[0].proxy == "http://default:8080"
    assert loaded[1].label == "Label2"


def test_helpers_protocol_and_extractors():
    assert detect_oauth_protocol("https://x.com/i/oauth2/authorize?client_id=c&response_type=code") == "oauth2"
    assert detect_oauth_protocol("https://api.x.com/oauth/authorize?oauth_token=t1") == "oauth1"
    assert extract_tweet_id("https://x.com/inkonchain/status/1234567890?s=20") == "1234567890"
    assert extract_user_target("@inkonchain") == ("screen_name", "inkonchain")
    assert extract_user_target("44196397") == ("id", "44196397")


@pytest.mark.asyncio
async def test_xkit_oauth2_and_oauth1():
    def h_oauth2(method: str, url: str, kwargs: dict[str, Any], sess: _FakeSession) -> _FakeResponse:
        if method == "GET" and url == "https://x.com/i/api/2/oauth2/authorize":
            return _FakeResponse(200, json_data={"auth_code": "AC_42", "app_name": "Portal"})
        if method == "POST" and url == "https://x.com/i/api/2/oauth2/authorize":
            return _FakeResponse(200, json_data={"redirect_uri": "https://portal.xyz/cb?state=s1&code=C_42"})
        raise AssertionError(f"Unexpected {method} {url}")

    r2 = await xkit_oauth.authorize_oauth2(
        "https://x.com/i/oauth2/authorize?response_type=code&client_id=cid&state=s1",
        "tok_abc",
        ct0="ct0_abc",
        session=_FakeSession(h_oauth2),
    )
    assert r2["ok"] is True
    assert r2["code"] == "C_42"

    def h_oauth1(method: str, url: str, kwargs: dict[str, Any], sess: _FakeSession) -> _FakeResponse:
        if method == "GET":
            return _FakeResponse(
                200,
                text='<form id="oauth_form" action="https://api.x.com/oauth/authorize"><input name="authenticity_token" value="AT1"/><input name="oauth_token" value="OT1"/></form>',
            )
        return _FakeResponse(302, headers={"Location": "https://app.xyz/cb?oauth_token=OT1&oauth_verifier=OV1"})

    r1 = await xkit_oauth.authorize_oauth1(
        "https://api.x.com/oauth/authorize?oauth_token=OT1",
        "tok_abc",
        ct0="ct0_abc",
        session=_FakeSession(h_oauth1),
    )
    assert r1["ok"] is True
    assert r1["oauth_verifier"] == "OV1"


@pytest.mark.asyncio
async def test_xclient_actions_facade():
    def handler(method: str, url: str, kwargs: dict[str, Any], sess: _FakeSession) -> _FakeResponse:
        if url.endswith("/FavoriteTweet"):
            return _FakeResponse(200, json_data={"data": {"favorite_tweet": "Done"}})
        if url.endswith("/CreateRetweet"):
            return _FakeResponse(200, json_data={"data": {"create_retweet": {"retweet_results": {"result": {"rest_id": "901"}}}}})
        if url.endswith("/CreateTweet"):
            return _FakeResponse(200, json_data={"data": {"create_tweet": {"tweet_results": {"result": {"rest_id": "902"}}}}})
        if url.endswith("/UserByScreenName"):
            return _FakeResponse(200, json_data={"data": {"user": {"result": {"rest_id": "44196397", "legacy": {"screen_name": "inkonchain"}}}}})
        if url.endswith("/friendships/create.json"):
            return _FakeResponse(200, json_data={"id_str": "44196397", "screen_name": "inkonchain", "following": True})
        raise AssertionError(f"Unexpected {method} {url}")

    async with XClient(auth_token="tok_xyz", ct0="ct0_xyz") as x:
        x._action_client = XActionClient(
            "tok_xyz", ct0="ct0_xyz", session=_FakeSession(handler), xclid=_FakeXClId()
        )
        assert (await x.like("https://x.com/u/status/555"))["ok"] is True
        assert (await x.repost("555"))["retweet_id"] == "901"
        assert (await x.post("gm!"))["tweet_id"] == "902"
        assert (await x.follow("@inkonchain"))["target_user_id"] == "44196397"


def test_top_level_exports():
    for name in ("XClient", "XAccount", "XActionClient", "resolve_ct0", "authorize_oauth", "run_action", "search_tweets"):
        assert hasattr(xkit, name)


@pytest.mark.asyncio
@pytest.mark.parametrize("callback", [
    "https://example.org/cb?code=a",
    "https://example.org/cb?state=wrong&code=a",
    "https://example.org/cb?state=s&state=t&code=a",
    "https://other.example/cb?state=s&code=a",
])
async def test_callback_validation(callback):
    def handler(method, url, kwargs, session):
        assert url == "https://x.com/i/api/2/oauth2/authorize"
        assert not kwargs["allow_redirects"]
        data = {"auth_code": "a"} if method == "GET" else {"redirect_uri": callback}
        return _FakeResponse(200, json_data=data)

    with pytest.raises(xkit_oauth.OAuthError):
        await xkit_oauth.authorize_oauth2(
            "https://x.com/i/oauth2/authorize?client_id=c&state=s&redirect_uri=https://example.org/cb",
            "test", ct0="test", follow_callback=True, session=_FakeSession(handler),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://x.com/", "https://user@x.com/", "https://other.example/"])
async def test_invalid_authorization_origin(url):
    with pytest.raises(xkit_oauth.OAuthError):
        await xkit_oauth.authorize_oauth1(url, "test", ct0="test")


def test_no_partial_token_label():
    assert "sensitive" not in XAccount(auth_token="sensitive").display_name
    assert "sensitiv" not in XAccount(auth_token="sensitive").display_name


@pytest.mark.asyncio
async def test_callback_rejects_downgrade():
    def handler(method, url, kwargs, session):
        assert url == "https://example.org/"
        assert not kwargs.get("headers")
        return _FakeResponse(302, headers={"Location": "http://example.org/"})

    with pytest.raises(xkit_oauth.OAuthError):
        await xkit_oauth._follow_callback_url(_FakeSession(handler), "https://example.org/")
