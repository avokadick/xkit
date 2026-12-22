from __future__ import annotations

import asyncio
import html
import re
from typing import Any, Literal
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

from xkit.account import XAccount
from xkit.errors import OAuthError
from xkit.auth import X_WEB_BEARER, resolve_ct0

OAuthProtocol = Literal["oauth2", "oauth1", "unknown"]

_X_HOSTS = {
    "x.com",
    "www.x.com",
    "api.x.com",
    "twitter.com",
    "www.twitter.com",
    "api.twitter.com",
    "mobile.twitter.com",
    "mobile.x.com",
}


def is_x_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in _X_HOSTS


def _https_host(url: str) -> str:
    parsed = urlparse(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.port not in (443, None) or chr(92) in url
            or any(ord(c) <= 32 for c in url)):
        raise OAuthError("Expected HTTPS on port 443 without embedded credentials")
    return parsed.hostname


def _require_x(url: str) -> None:
    if _https_host(url) not in _X_HOSTS:
        raise OAuthError("Expected an X authorization endpoint")


def detect_oauth_protocol(url: str) -> OAuthProtocol:
    parsed = urlparse(url)
    path = (parsed.path or "").lower()
    qs = parse_qs(parsed.query)

    if "/oauth2/authorize" in path or ("client_id" in qs and "response_type" in qs):
        return "oauth2"
    if "/oauth/authorize" in path or "/oauth/authenticate" in path or "oauth_token" in qs:
        return "oauth1"
    return "unknown"


def _set_x_cookies(session: Any, auth_token: str, ct0: str) -> None:
    for domain in (".x.com", ".twitter.com"):
        session.cookies.set("auth_token", auth_token, domain=domain)
        if ct0:
            session.cookies.set("ct0", ct0, domain=domain)


def _extract_query_first(url: str, key: str) -> str:
    vals = parse_qs(urlparse(url).query).get(key)
    return vals[0] if vals else ""


def _parse_oauth2_params(oauth_url: str) -> dict[str, str]:
    qs = parse_qs(urlparse(oauth_url).query, keep_blank_values=True)
    return {k: v[0] for k, v in qs.items() if v}


def _extract_oauth1_callback_from_html(body: str) -> tuple[str, str]:
    redirect_uri = ""
    pin = ""

    m_meta = re.search(
        r'<meta[^>]+http-equiv=["\']refresh["\'][^>]+content=["\'][^"\']*url=([^"\'>\s]+)',
        body,
        flags=re.IGNORECASE,
    )
    if m_meta:
        candidate = html.unescape(m_meta.group(1).strip().strip("'\""))
        if candidate and not is_x_host(candidate):
            redirect_uri = candidate

    if not redirect_uri:
        soup = BeautifulSoup(body, "html.parser")
        link = soup.find("a", class_="maintain-context")
        if link and link.get("href"):
            href = html.unescape(str(link["href"]).strip())
            if href and ("oauth_verifier=" in href or not is_x_host(href)):
                redirect_uri = href

        if not redirect_uri:
            for a in soup.find_all("a", href=True):
                href = html.unescape(str(a["href"]).strip())
                if "oauth_verifier=" in href:
                    redirect_uri = href
                    break

        pin_div = soup.find(id="oauth_pin")
        if pin_div:
            code_tag = pin_div.find("code")
            if code_tag and code_tag.get_text(strip=True):
                pin = code_tag.get_text(strip=True)

    if not redirect_uri:
        m_js = re.search(
            r'(?:window\.location(?:\.href)?\s*=\s*|location\.replace\()\s*["\'](https?://[^"\']+oauth_verifier=[^"\']+)["\']',
            body,
            flags=re.IGNORECASE,
        )
        if m_js:
            redirect_uri = html.unescape(m_js.group(1))

    return redirect_uri, pin


def _extract_oauth1_form(body: str, base_url: str) -> dict[str, str]:
    soup = BeautifulSoup(body, "html.parser")
    form = soup.find("form", id="oauth_form") or soup.find("form")
    if not form:
        return {}

    action_raw = str(form.get("action") or "").strip()
    action_url = urljoin(base_url, action_raw) if action_raw else base_url

    fields: dict[str, str] = {"_action": action_url}
    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name:
            continue
        if (inp.get("type") or "").lower() in ("submit", "button", "image", "reset"):
            continue
        fields[str(name)] = str(inp.get("value") or "")

    app_name_el = soup.find(class_="app-name") or soup.find("strong", class_="fn")
    if app_name_el:
        fields["_app_name"] = app_name_el.get_text(strip=True)
    return fields


def _extract_x_error(resp: Any) -> str:
    try:
        data = resp.json()
    except Exception:
        data = None
    if isinstance(data, dict):
        if data.get("error_description"):
            return f"{data.get('error', 'error')}: {data['error_description']}"
        if data.get("error"):
            return str(data["error"])
        errs = data.get("errors")
        if isinstance(errs, list) and errs:
            parts = [str(e.get("message") or e.get("code") or e) for e in errs if isinstance(e, dict)]
            if parts:
                return "; ".join(parts)
    text = (getattr(resp, "text", "") or "").strip()
    if text:
        if "<html" in text.lower() or "<!doctype" in text.lower():
            soup = BeautifulSoup(text, "html.parser")
            err_p = soup.find(class_="error") or soup.find("h2") or soup.find("p")
            if err_p and err_p.get_text(strip=True):
                return f"HTTP {resp.status_code}: {err_p.get_text(' ', strip=True)[:220]}"
        return f"HTTP {resp.status_code}: {text[:220]}"
    return f"HTTP {resp.status_code}"


async def _follow_callback_url(
    session: Any,
    redirect_uri: str,
) -> tuple[int | None, str]:
    if not redirect_uri:
        return None, ""
    url = redirect_uri
    for _ in range(6):
        _https_host(url)
        response = await session.get(url, allow_redirects=False)
        location = response.headers.get("location") or response.headers.get("Location")
        if response.status_code not in (301, 302, 303, 307, 308) or not location:
            return int(response.status_code), url
        url = urljoin(url, location)
    raise OAuthError("Too many callback redirects")


async def authorize_oauth2(
    oauth_url: str,
    auth_token: str,
    *,
    ct0: str = "",
    proxy: str | None = None,
    follow_callback: bool = False,
    extra_headers: dict[str, str] | None = None,
    session: Any | None = None,
) -> dict[str, Any]:
    """Authorize a third-party X OAuth 2.0 app using `auth_token` (+ auto `ct0`)."""
    from curl_cffi.requests import AsyncSession

    _require_x(oauth_url)
    token = (auth_token or "").strip()
    if not token:
        raise ValueError("auth_token is empty")

    screen_name = ""
    csrf = (ct0 or "").strip()
    if not csrf:
        resolved = await resolve_ct0(token, proxy=proxy)
        csrf = resolved["ct0"]
        screen_name = resolved.get("screen_name", "")

    params = _parse_oauth2_params(oauth_url)
    if not params.get("client_id"):
        raise ValueError("OAuth 2.0 URL is missing client_id parameter")

    parsed = urlparse(oauth_url)
    api_host = "twitter.com" if (parsed.hostname or "").endswith("twitter.com") else "x.com"
    api_endpoint = f"https://{api_host}/i/api/2/oauth2/authorize"

    own_session = session is None
    proxies = {"http": proxy, "https": proxy} if proxy else None
    if own_session:
        session = AsyncSession(impersonate="chrome", proxies=proxies, timeout=25)

    try:
        _set_x_cookies(session, token, csrf)

        def _make_headers(current_ct0: str) -> dict[str, str]:
            return {
                "authorization": X_WEB_BEARER,
                "x-csrf-token": current_ct0,
                "x-twitter-auth-type": "OAuth2Session",
                "x-twitter-active-user": "yes",
                "origin": f"https://{api_host}",
                "referer": oauth_url,
            }

        r_get = await session.get(api_endpoint, params=params, headers=_make_headers(csrf), allow_redirects=False)
        if r_get.status_code == 403:
            new_ct0 = session.cookies.get("ct0") or r_get.cookies.get("ct0") or ""
            if new_ct0 and new_ct0 != csrf:
                csrf = new_ct0
                _set_x_cookies(session, token, csrf)
                r_get = await session.get(api_endpoint, params=params, headers=_make_headers(csrf), allow_redirects=False)

        if r_get.status_code != 200:
            raise OAuthError(f"X OAuth2 step 1 failed ({_extract_x_error(r_get)})")

        try:
            get_data = r_get.json()
        except Exception as exc:
            raise OAuthError(f"X OAuth2 step 1 returned non-JSON: {r_get.text[:200]}") from exc

        auth_code = str(get_data.get("auth_code") or "").strip()
        if not auth_code:
            raise OAuthError(f"X OAuth2 returned no auth_code: {str(get_data)[:240]}")

        app_name = str(
            get_data.get("app_name") or get_data.get("client_name") or get_data.get("name") or ""
        )
        raw_scopes = get_data.get("scopes") or []
        scopes = [str(s) for s in raw_scopes] if isinstance(raw_scopes, list) else []

        rotated = session.cookies.get("ct0") or r_get.cookies.get("ct0")
        if rotated and rotated != csrf:
            csrf = rotated
            _set_x_cookies(session, token, csrf)

        r_post = await session.post(
            api_endpoint,
            allow_redirects=False,
            data={"approval": "true", "code": auth_code},
            headers={**_make_headers(csrf), "content-type": "application/x-www-form-urlencoded"},
        )
        if r_post.status_code != 200:
            raise OAuthError(f"X OAuth2 approval failed ({_extract_x_error(r_post)})")

        try:
            post_data = r_post.json()
        except Exception as exc:
            raise OAuthError(f"X OAuth2 approval returned non-JSON: {r_post.text[:200]}") from exc

        redirect_uri = str(post_data.get("redirect_uri") or "").strip()
        if not redirect_uri:
            raise OAuthError(f"X OAuth2 approval returned no redirect_uri: {str(post_data)[:240]}")

        code = _extract_query_first(redirect_uri, "code")
        state = _extract_query_first(redirect_uri, "state")
        if params.get("state") and parse_qs(urlparse(redirect_uri).query).get("state") != [params["state"]]:
            raise OAuthError("OAuth state missing or mismatched")
        if follow_callback:
            expected = urlparse(params.get("redirect_uri", ""))
            actual = urlparse(redirect_uri)
            if actual[:4] != expected[:4]:
                raise OAuthError("Unexpected OAuth callback destination")
        cb_error = _extract_query_first(redirect_uri, "error")
        if cb_error:
            err_desc = _extract_query_first(redirect_uri, "error_description")
            raise OAuthError(f"X OAuth2 callback error: {cb_error} {err_desc}".strip())

        callback_status: int | None = None
        callback_final_url = ""
        if follow_callback:
            callback_status, callback_final_url = await _follow_callback_url(
                session, redirect_uri
            )

        return {
            "ok": True,
            "protocol": "oauth2",
            "oauth_url": oauth_url,
            "app_name": app_name,
            "scopes": scopes,
            "auth_code": auth_code,
            "redirect_uri": redirect_uri,
            "code": code,
            "state": state,
            "oauth_token": "",
            "oauth_verifier": "",
            "pin": "",
            "ct0": csrf,
            "screen_name": screen_name,
            "callback_followed": follow_callback,
            "callback_status": callback_status,
            "callback_final_url": callback_final_url,
        }
    finally:
        if own_session:
            await session.close()


async def authorize_oauth1(
    oauth_url: str,
    auth_token: str,
    *,
    ct0: str = "",
    proxy: str | None = None,
    follow_callback: bool = False,
    extra_headers: dict[str, str] | None = None,
    session: Any | None = None,
) -> dict[str, Any]:
    """Authorize a third-party X OAuth 1.0a app (`api.x.com/oauth/authorize` or `/oauth/authenticate`)."""
    from curl_cffi.requests import AsyncSession

    _require_x(oauth_url)
    token = (auth_token or "").strip()
    if not token:
        raise ValueError("auth_token is empty")

    screen_name = ""
    csrf = (ct0 or "").strip()
    if not csrf:
        try:
            resolved = await resolve_ct0(token, proxy=proxy)
            csrf = resolved["ct0"]
            screen_name = resolved.get("screen_name", "")
        except Exception:
            csrf = ""

    own_session = session is None
    proxies = {"http": proxy, "https": proxy} if proxy else None
    if own_session:
        session = AsyncSession(impersonate="chrome", proxies=proxies, timeout=25)

    try:
        _set_x_cookies(session, token, csrf)

        current_url = oauth_url
        r_get: Any = None
        redirect_uri = ""
        pin = ""
        app_name = ""

        for _ in range(5):
            _require_x(current_url)
            r_get = await session.get(current_url, allow_redirects=False)
            loc = r_get.headers.get("location") or r_get.headers.get("Location") or ""
            if r_get.status_code in (301, 302, 303, 307, 308) and loc:
                next_url = urljoin(current_url, loc)
                if "oauth_verifier=" in next_url or not is_x_host(next_url):
                    redirect_uri = next_url
                    break
                if "/login" in urlparse(next_url).path.lower():
                    raise OAuthError("X redirected to login page — auth_token is invalid or expired.")
                current_url = next_url
                continue
            break

        if not redirect_uri:
            if r_get is None or r_get.status_code != 200:
                raise OAuthError(f"X OAuth1 GET failed ({_extract_x_error(r_get)})")

            body = r_get.text or ""
            redirect_uri, pin = _extract_oauth1_callback_from_html(body)

            if not redirect_uri and not pin:
                form_data = _extract_oauth1_form(body, current_url)
                if not form_data.get("authenticity_token"):
                    raise OAuthError(
                        f"authenticity_token not found on X OAuth1 page ({_extract_x_error(r_get)})"
                    )

                action_url = form_data.pop("_action", current_url)
                _require_x(action_url)
                app_name = form_data.pop("_app_name", "")
                if not form_data.get("oauth_token"):
                    url_ot = _extract_query_first(current_url, "oauth_token")
                    if url_ot:
                        form_data["oauth_token"] = url_ot

                r_post = await session.post(
                    action_url,
                    data=form_data,
                    headers={
                        "referer": current_url,
                        "origin": f"{urlparse(current_url).scheme}://{urlparse(current_url).netloc}",
                        "content-type": "application/x-www-form-urlencoded",
                    },
                    allow_redirects=False,
                )

                loc = r_post.headers.get("location") or r_post.headers.get("Location") or ""
                if r_post.status_code in (301, 302, 303, 307, 308) and loc:
                    redirect_uri = urljoin(action_url, loc)
                elif r_post.status_code == 200:
                    redirect_uri, pin = _extract_oauth1_callback_from_html(r_post.text or "")
                else:
                    raise OAuthError(f"X OAuth1 POST failed ({_extract_x_error(r_post)})")

                if not redirect_uri and not pin:
                    raise OAuthError("X OAuth1 POST succeeded but no redirect_uri/oauth_verifier found.")

        oauth_token_out = (
            _extract_query_first(redirect_uri, "oauth_token")
            or _extract_query_first(current_url, "oauth_token")
        )
        oauth_verifier = _extract_query_first(redirect_uri, "oauth_verifier")

        callback_status: int | None = None
        callback_final_url = ""
        if follow_callback and redirect_uri:
            callback_status, callback_final_url = await _follow_callback_url(
                session, redirect_uri
            )

        return {
            "ok": True,
            "protocol": "oauth1",
            "oauth_url": current_url,
            "app_name": app_name,
            "scopes": [],
            "auth_code": "",
            "redirect_uri": redirect_uri,
            "code": "",
            "state": "",
            "oauth_token": oauth_token_out,
            "oauth_verifier": oauth_verifier,
            "pin": pin,
            "ct0": csrf,
            "screen_name": screen_name,
            "callback_followed": follow_callback and bool(redirect_uri),
            "callback_status": callback_status,
            "callback_final_url": callback_final_url,
        }
    finally:
        if own_session:
            await session.close()


async def authorize_oauth(
    oauth_url: str,
    auth_token: str,
    *,
    ct0: str = "",
    proxy: str | None = None,
    follow_callback: bool = False,
    extra_cookies: dict[str, str] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Unified X OAuth 2.0 & OAuth 1.0a authorization helper.
    Supports direct X OAuth URLs and third-party dApp start URLs (preserving dApp session cookies).
    """
    from curl_cffi.requests import AsyncSession

    url = (oauth_url or "").strip()
    start_host = _https_host(url)

    proxies = {"http": proxy, "https": proxy} if proxy else None
    async with AsyncSession(impersonate="chrome", proxies=proxies, timeout=25) as session:
        if extra_cookies and not is_x_host(url):
            for k, v in extra_cookies.items():
                session.cookies.set(str(k), str(v), domain=start_host)

        resolved_url = url
        if not is_x_host(resolved_url):
            for _ in range(6):
                headers = extra_headers if _https_host(resolved_url) == start_host else None
                r = await session.get(resolved_url, headers=headers, allow_redirects=False)
                loc = r.headers.get("location") or r.headers.get("Location") or ""
                if r.status_code in (301, 302, 303, 307, 308) and loc:
                    resolved_url = urljoin(resolved_url, loc)
                    if is_x_host(resolved_url):
                        break
                    continue
                break

        _require_x(resolved_url)
        proto = detect_oauth_protocol(resolved_url)
        if proto == "oauth2":
            return await authorize_oauth2(
                resolved_url,
                auth_token,
                ct0=ct0,
                proxy=proxy,
                follow_callback=follow_callback,
                extra_headers=extra_headers,
                session=session,
            )
        if proto == "oauth1":
            return await authorize_oauth1(
                resolved_url,
                auth_token,
                ct0=ct0,
                proxy=proxy,
                follow_callback=follow_callback,
                extra_headers=extra_headers,
                session=session,
            )
        raise ValueError("Unrecognized X OAuth protocol")


async def authorize_oauth_batch(
    oauth_url: str,
    accounts: list[XAccount | dict[str, Any]],
    *,
    follow_callback: bool = False,
    concurrency: int = 3,
    extra_cookies: dict[str, str] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(max(1, concurrency))

    async def _one(acc_obj: XAccount | dict[str, Any]) -> dict[str, Any]:
        acc = acc_obj.to_dict() if isinstance(acc_obj, XAccount) else acc_obj
        label = acc.get("label") or acc.get("username") or "account"
        async with sem:
            try:
                res = await authorize_oauth(
                    oauth_url,
                    acc.get("auth_token") or "",
                    ct0=acc.get("ct0") or "",
                    proxy=acc.get("proxy") or None,
                    follow_callback=follow_callback,
                    extra_cookies=extra_cookies,
                    extra_headers=extra_headers,
                )
                return {"label": label, "username": res.get("screen_name") or acc.get("username") or "", **res}
            except Exception as exc:
                return {"ok": False, "label": label, "username": acc.get("username") or "", "error": str(exc)}

    return list(await asyncio.gather(*(_one(a) for a in accounts)))
