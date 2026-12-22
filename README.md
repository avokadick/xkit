<div align="center">

# xkit · Async Python toolkit for X (Twitter)

**Search posts, read timelines and verify account actions from Python or the terminal.**

![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![AsyncIO](https://img.shields.io/badge/API-asyncio-087E8B)
![CLI](https://img.shields.io/badge/CLI-JSON-292D3E)
![Unofficial](https://img.shields.io/badge/X-unofficial-555555)

[Quickstart](#quickstart) · [Examples](#recipes) · [CLI](#command-line) · [API](#api-map) · [Agents](AGENTS.md) · [Security](SECURITY.md)

</div>

`xkit` wraps X web sessions, [twscrape](https://github.com/vladkens/twscrape) and curl-cffi in one asynchronous Python client. It returns plain dictionaries that work with JSON, scripts and data pipelines. You can start with one account, run a search and close the session in a single async context.

```python
async with XClient.from_env() as x:
    posts = await x.search("python asyncio -filter:retweets", limit=5)
    for post in posts:
        print(post["author_handle"], post["tweet_url"])
```

> [!IMPORTANT]
> This independent project uses unofficial web endpoints. X can change or restrict them at any time. Use accounts you control, respect platform rules and rate limits, and review [credential handling](SECURITY.md) before connecting an account. No X developer key is required for the session-based examples.

## Quickstart

From the root of a local clone, create a Python 3.10+ environment. The shell examples use Bash.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install .
xkit --help
```

Supply your own X session token privately. Treat it like a password. The prompt below keeps its value out of your shell history.

```bash
read -rs -p 'X session token: ' X_AUTH_TOKEN && export X_AUTH_TOKEN
echo
xkit search --query 'python asyncio' --limit 3
```

Save the following as `search_example.py` and run `python search_example.py` in the same shell.

```python
import asyncio
from xkit import XClient
from xkit.errors import RateLimited

async def main():
    async with XClient.from_env() as x:
        try:
            posts = await x.search("python asyncio", product="Latest", limit=5)
        except RateLimited as exc:
            print("Rate limited. Retry delay in seconds:", exc.retry_after)
            return
        for post in posts:
            print(post["created_at"], post["tweet_url"])

if __name__ == "__main__":
    asyncio.run(main())
```

Run `unset X_AUTH_TOKEN` when done. Python's `from_env()` also reads optional `X_PROXY`. The CLI accepts `--proxy` separately. The client resolves the CSRF cookie (`ct0`) when needed.

## Recipes

These snippets run inside the async context above.

### Search recent or popular tweets

```python
recent = await x.search('"release notes" -filter:retweets', limit=10)
popular = await x.search("asyncio", product="Top", limit=5)
timeline = await x.search("@python", limit=10)
```

A standalone handle selects a user timeline. A longer query uses X web search. The default product is `Latest`. Search results are lists of dictionaries. The CLI wraps them in `{"count": 1, "tweets": [...]}`.

<details>
<summary>Example result with synthetic data</summary>

```json
{
  "tweet_id": "123",
  "author_handle": "example",
  "author_name": "Example",
  "author_followers": 42,
  "text": "Release notes are out",
  "tweet_url": "https://x.com/example/status/123",
  "created_at": "2026-01-15T10:00:00+00:00",
  "likes": 12,
  "retweets": 2,
  "replies": 1,
  "views": 200,
  "urls": []
}
```

IDs are strings. Missing counters default to zero. Missing dates become empty strings.

</details>

### Check whether you follow someone

```python
state = await x.is_following("@python")
print({True: "following", False: "not following", None: "unknown"}[state])
```

Use a handle or profile URL for this check. A numeric ID alone provides no relationship data. A missing field yields `None` so you can distinguish it from a confirmed negative.

### Verify a follow or unfollow

> [!WARNING]
> The next example changes your account. Replace the handle only after deciding to follow that account.

```python
result = await x.follow("@example", verify=True)
if result["verified"]:
    print("Confirmed. State changed:", result["changed"])
else:
    print("Check the profile before retrying:", result["verification_error"])
```

With `verify=True`, xkit reads the profile again and compares the user ID and relationship. The write may have succeeded even when verification fails.

| Field | Meaning |
| --- | --- |
| `ok` | Request accepted by default. With verification enabled, the requested state was observed |
| `verified` | A fresh lookup confirmed the requested state for the same ID |
| `following` | Boolean relationship, or `None` if unavailable |
| `changed` | Whether the observed state changed, or `None` if comparison was impossible |
| `verification_error` | `unknown`, `lookup_failed`, `identity_mismatch`, `state_mismatch` or `None` |

### Connect an application with X OAuth

`await x.oauth(url, follow_callback=False)` can **grant access** even with callback navigation disabled. First verify the application's identity, requested permissions and destination. Use a fresh authorization URL for your own session.

- OAuth 2.0 and OAuth 1.0a are supported. A trusted app start URL may redirect to X over HTTPS.
- The CLI shows a summary. Python returns sensitive data including authorization codes and callback URLs. Keep the result private.
- A successful HTTP callback does not establish that the app logged you in. Browser JavaScript, PKCE verifier storage and application sessions remain the app's responsibility.

## Command line

```bash
xkit --help
xkit ct0
xkit verify --query python
xkit search --query '@python' --limit 5
xkit search --query 'asyncio' --product Top --limit 10
xkit action --help
xkit oauth --help
```

`ct0` reports the cookie length. `verify` runs a search probe. Empty results are inconclusive. Commands return JSON on stdout. Exit status 1 signals a handled failure or unconfirmed verified action. Argument errors use 2.

| Write command | Arguments |
| --- | --- |
| `xkit action like`, `unlike`, `repost`, `unrepost`, `delete_post` | `--target` with a tweet URL or numeric ID |
| `xkit action follow`, `unfollow` | `--target @handle`, optional `--verify` |
| `xkit action post` | `--text` and optional `--reply-to` or `--quote-url` |
| `xkit oauth` | `--url` and optional `--follow-callback`. URLs can appear in the process list |

## API map

| Module | Entry points |
| --- | --- |
| [Client](xkit/client.py) | `XClient.from_env()`, `from_account()`, `from_line()`, `close()` |
| [Accounts](xkit/account.py) | `XAccount`, `from_line()`, `load_file()` |
| [Authentication](xkit/auth.py) | `resolve_ct0`, `login_with_credentials`, `verify_account` |
| [Search](xkit/search.py) | `search_tweets` with temporary or persistent SQLite storage |
| [Actions](xkit/actions.py) | `XActionClient`, `run_action`, `run_action_batch`, `extract_tweet_id`, `extract_user_target` |
| [OAuth](xkit/oauth.py) | `detect_oauth_protocol`, `authorize_oauth`, `authorize_oauth1`, `authorize_oauth2`, `authorize_oauth_batch` |
| [Errors](xkit/errors.py) | `XKitError`, `AuthenticationError`, `AccountSuspended`, `RateLimited`, `ActionRejected`, `InvalidResponse`, `OAuthError` |

### Troubleshooting

| Symptom | First check |
| --- | --- |
| Authentication rejected | Confirm the session is still valid. Keep tokens out of diagnostics |
| Empty search | Try a broader query. An empty list alone cannot diagnose an account restriction |
| Rate limit | Pause requests. The actions client exposes `RateLimited.retry_after` when an integer delay is available |
| Missing write confirmation | Inspect the account before retrying. Blind retries can duplicate actions |
| OAuth state mismatch | Restart from the trusted app in the original browser session |
| HTTP 404 on an operation | Check whether X changed its web interface. Share a sanitized reproduction |

Classified errors inherit from `RuntimeError`. Transport and search dependencies can also raise their own exceptions.

## Development

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python -m pip install build
python -m build
```

Tests use synthetic data and mocked network responses. New behavior should include an offline regression test. Read [AGENTS.md](AGENTS.md) for conventions, [the agent skill](.agents/skills/xkit/SKILL.md) for task guidance and [llms.txt](llms.txt) for a compact source map.

If xkit helped you ship something, a star or a reproducible bug report helps others find the project.
