from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import twscrape
import twscrape.models

from xkit import XAccount, search_tweets


@pytest.mark.asyncio
@pytest.mark.parametrize("query,limit", [(" ", 1), ("python", 0), ("python", -1)])
async def test_invalid_search(query, limit):
    with pytest.raises(ValueError):
        await search_tweets(query, XAccount(), limit=limit)


@pytest.mark.asyncio
@pytest.mark.parametrize("query", ["@example", "release"])
async def test_search_contract(monkeypatch, query):
    tweet = SimpleNamespace(id=42, user=SimpleNamespace(username="example"), rawContent="release")

    class API:
        def __init__(self, pool):
            pass

        async def user_by_login(self, login):
            assert login == "example"
            return SimpleNamespace(id=7)

        async def user_tweets(self, uid, limit):
            assert uid == 7
            yield tweet
            yield tweet

        async def search_raw(self, text, limit, kv):
            assert text == "release" and kv["product"] == "Top"
            yield SimpleNamespace(json=lambda: {})

    monkeypatch.setattr("xkit.search._prepare_pool", AsyncMock())
    monkeypatch.setattr(twscrape, "API", API)
    monkeypatch.setattr(twscrape.models, "parse_tweets", lambda response, limit: [tweet])
    rows = await search_tweets(query, XAccount(), product="Top", limit=1)
    assert len(rows) == 1
    assert rows[0]["tweet_id"] == "42"
    assert rows[0]["tweet_url"] == "https://x.com/example/status/42"
