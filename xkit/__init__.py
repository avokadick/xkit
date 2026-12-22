"""
xkit — Reusable async X (Twitter) automation library.

Modules:
  - xkit.account: XAccount dataclass & account file/line parsers
  - xkit.auth:    resolve_ct0, login_with_credentials, verify_account
  - xkit.oauth:   authorize_oauth (OAuth 2.0, OAuth 1.0a, dApp start redirects), authorize_oauth_batch
  - xkit.actions: XActionClient, run_action, run_action_batch (like, repost, post, reply, quote, follow)
  - xkit.search:  search_tweets (Latest/Top search & @user timeline with suspend detection)
  - xkit.client:  XClient unified facade
"""

from xkit.account import XAccount
from xkit.actions import (
    XActionClient,
    extract_tweet_id,
    extract_user_target,
    run_action,
    run_action_batch,
)
from xkit.auth import X_WEB_BEARER, login_with_credentials, resolve_ct0, verify_account
from xkit.client import XClient
from xkit.oauth import (
    authorize_oauth,
    authorize_oauth1,
    authorize_oauth2,
    authorize_oauth_batch,
    detect_oauth_protocol,
)
from xkit.search import search_tweets

__all__ = [
    "X_WEB_BEARER",
    "XAccount",
    "XActionClient",
    "XClient",
    "authorize_oauth",
    "authorize_oauth1",
    "authorize_oauth2",
    "authorize_oauth_batch",
    "detect_oauth_protocol",
    "extract_tweet_id",
    "extract_user_target",
    "login_with_credentials",
    "resolve_ct0",
    "run_action",
    "run_action_batch",
    "search_tweets",
    "verify_account",
]
