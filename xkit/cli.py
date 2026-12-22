from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from xkit.account import XAccount
from xkit.actions import run_action
from xkit.auth import resolve_ct0, verify_account
from xkit.oauth import authorize_oauth
from xkit.search import search_tweets


def _print_json(data: object) -> None:
    if isinstance(data, dict) and "ct0" in data:
        safe = {k: v for k, v in data.items() if k != "ct0"}
        safe["ct0_len"] = len(str(data.get("ct0") or ""))
        data = safe
    print(json.dumps(data, ensure_ascii=False, indent=2))


async def _run(args: argparse.Namespace) -> int:
    try:
        if args.command == "ct0":
            res = await resolve_ct0(args.auth_token, proxy=args.proxy or None)
            _print_json(res)
            return 0

        if args.command == "verify":
            res = await verify_account(
                args.auth_token,
                ct0=args.ct0 or "",
                proxy=args.proxy or None,
                probe_query=args.query,
            )
            _print_json(res)
            return 0

        if args.command == "oauth":
            res = await authorize_oauth(
                args.url,
                args.auth_token,
                ct0=args.ct0 or "",
                proxy=args.proxy or None,
                follow_callback=bool(args.follow_callback),
            )
            public = ("ok", "protocol", "app_name", "scopes", "callback_followed", "callback_status")
            _print_json({key: res[key] for key in public if key in res})
            return 0

        if args.command == "action":
            res = await run_action(
                args.action,
                auth_token=args.auth_token,
                ct0=args.ct0 or "",
                proxy=args.proxy or None,
                target=args.target or "",
                text=args.text or "",
                reply_to=args.reply_to or "",
                quote_url=args.quote_url or "",
                verify=args.verify,
            )
            _print_json(res)
            return 0 if res.get("ok") else 1

        if args.command == "search":
            acc = XAccount(auth_token=args.auth_token, ct0=args.ct0 or "", proxy=args.proxy or "")
            tweets = await search_tweets(args.query, acc, limit=args.limit, product=args.product)
            _print_json({"count": len(tweets), "tweets": tweets})
            return 0

        return 1
    except Exception as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__}, ensure_ascii=False, indent=2))
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="xkit", description="xkit — reusable X (Twitter) automation toolkit")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ct0 = sub.add_parser("ct0", help="Resolve fresh ct0 and @screen_name from auth_token")
    p_ct0.add_argument("--auth-token", help="Defaults to X_AUTH_TOKEN")
    p_ct0.add_argument("--proxy", default="")

    p_ver = sub.add_parser("verify", help="Verify auth_token health (suspend & shadowban check)")
    p_ver.add_argument("--auth-token", help="Defaults to X_AUTH_TOKEN")
    p_ver.add_argument("--ct0", default="")
    p_ver.add_argument("--proxy", default="")
    p_ver.add_argument("--query", default="NFT")

    p_oa = sub.add_parser("oauth", help="Authorize X account into an OAuth 2.0 or 1.0a app")
    p_oa.add_argument("--url", required=True)
    p_oa.add_argument("--auth-token", help="Defaults to X_AUTH_TOKEN")
    p_oa.add_argument("--ct0", default="")
    p_oa.add_argument("--proxy", default="")
    p_oa.add_argument("--follow-callback", action="store_true")

    p_act = sub.add_parser("action", help="Run X write action (like, repost, post, follow, ...)")
    p_act.add_argument(
        "action",
        choices=["like", "unlike", "repost", "unrepost", "post", "delete_post", "follow", "unfollow"],
    )
    p_act.add_argument("--auth-token", help="Defaults to X_AUTH_TOKEN")
    p_act.add_argument("--ct0", default="")
    p_act.add_argument("--proxy", default="")
    p_act.add_argument("--target", default="")
    p_act.add_argument("--verify", action="store_true", help="Check follow/unfollow via a fresh profile read")
    p_act.add_argument("--text", default="")
    p_act.add_argument("--reply-to", default="")
    p_act.add_argument("--quote-url", default="")

    p_srch = sub.add_parser("search", help="Search X tweets or @username timeline")
    p_srch.add_argument("--query", required=True)
    p_srch.add_argument("--auth-token", help="Defaults to X_AUTH_TOKEN")
    p_srch.add_argument("--ct0", default="")
    p_srch.add_argument("--proxy", default="")
    p_srch.add_argument("--limit", type=int, default=20)
    p_srch.add_argument("--product", choices=["Latest", "Top"], default="Latest")

    args = parser.parse_args()
    if args.auth_token is None:
        args.auth_token = os.getenv("X_AUTH_TOKEN", "")
    if not args.auth_token.strip():
        parser.error("Provide --auth-token or set X_AUTH_TOKEN")
    return asyncio.run(_run(args))


if __name__ == "__main__":
    sys.exit(main())
