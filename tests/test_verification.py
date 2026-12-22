from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from xkit import XClient, XAccount
from xkit.errors import AccountSuspended, AuthenticationError, InvalidResponse, RateLimited


def profile(state, uid="42"):
    result = {"rest_id": uid, "core": {"screen_name": "example"},
              "legacy": {"following": 1432},
              "relationship_perspectives": {"following": state}}
    return None, {"data": {"user": {"result": result}}}


@pytest.mark.asyncio
@pytest.mark.parametrize("op,before,after,ok,changed", [
    ("follow", False, True, True, True),
    ("follow", True, True, True, False),
    ("follow", False, None, False, None),
    ("unfollow", True, False, True, True),
    ("unfollow", True, True, False, None),
])
async def test_verify(op, before, after, ok, changed):
    client = XClient("test")
    req = client._actions()._request = AsyncMock(side_effect=[
        profile(before), (None, {"following": False}), profile(after)])
    result = await getattr(client, op)("@example", verify=True)
    assert result["ok"] is result["verified"] is ok
    assert result["following"] is after
    assert result["changed"] is changed
    assert [c.args[0] for c in req.await_args_list] == ["GET", "POST", "GET"]


@pytest.mark.asyncio
@pytest.mark.parametrize("last", [profile(True, "99"), RuntimeError("offline")])
async def test_unconfirmed(last):
    client = XClient("test")
    client._actions()._request = AsyncMock(side_effect=[
        profile(False), (None, {"following": True}), last])
    assert not (await client.follow("@example", verify=True))["ok"]


@pytest.mark.asyncio
@pytest.mark.parametrize("status,data,error", [
    (429, {}, RateLimited), (401, {}, AuthenticationError),
    (200, {"errors": [{"code": 64}]}, AccountSuspended),
    (200, {"data": {}}, InvalidResponse),
])
async def test_errors(status, data, error):
    actions = XClient("test")._actions()
    actions._ensure_ready = AsyncMock()
    actions._headers = Mock(return_value={})
    response = SimpleNamespace(status_code=status, json=lambda: data, headers={"Retry-After": "30"})
    actions._session = SimpleNamespace(post=AsyncMock(return_value=response))
    with pytest.raises(error) as caught:
        await actions.like("123")
    assert isinstance(caught.value, RuntimeError)
    if status == 429:
        assert caught.value.retry_after == 30


def test_session(monkeypatch):
    monkeypatch.setenv("X_AUTH_TOKEN", "private")
    client = XClient.from_env()
    actions = client._actions()
    client._sync_from_res({"ct0": "new"})
    assert actions.ct0 == client.account.ct0 == "new"
    assert client.account.auth_token == "private"
    assert "private" not in repr(client.account)
    assert "private" not in repr(XAccount(password="private"))


@pytest.mark.asyncio
async def test_read_only_and_legacy_mode():
    client = XClient("test")
    request = client._actions()._request = AsyncMock(side_effect=[
        profile(None), profile(False), (None, {"following": True})])
    assert await client.is_following("@example") is None
    result = await client.follow("@example")
    assert result["ok"] and not result["verified"]
    assert request.await_count == 3
