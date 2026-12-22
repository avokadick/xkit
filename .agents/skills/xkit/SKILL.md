---
name: xkit
description: Use the xkit Python library or JSON CLI to search X (Twitter) posts, read user timelines, check follow status, diagnose account sessions, or integrate authorized X OAuth and account actions.
---

# xkit integration

Read the repository [quickstart](../../../README.md) and [security guidance](../../../SECURITY.md). Install the checkout with `python -m pip install .`. Import XClient from xkit and use `async with XClient.from_env() as x`. The caller supplies X_AUTH_TOKEN privately. Never request a session cookie in chat.

- Read recent posts with `await x.search(query, limit=10)`. Use a standalone @handle for a timeline. Read tweet_url, text, author_handle and tweet_id from each dictionary.
- Check relationships with `await x.is_following(handle)`. Preserve None as unknown.
- Require explicit user intent for account changes and app permissions. Confirm the selected account and target. For authorized follow or unfollow requests, pass verify=True and report verified separately from changed.
- Keep all OAuth results private. A callback HTTP status cannot prove application login. Avoid repeating writes after an ambiguous response.
- For library changes, follow [AGENTS.md](../../../AGENTS.md) and run the offline tests.
