import sys
from unittest.mock import AsyncMock

import pytest

from xkit import cli


@pytest.mark.parametrize("flags,expected", [([], "env-token"), (["--auth-token", "explicit"], "explicit")])
def test_cli_token(monkeypatch, capsys, flags, expected):
    monkeypatch.setenv("X_AUTH_TOKEN", "env-token")
    monkeypatch.setattr(sys, "argv", ["xkit", "ct0", *flags])
    resolve = AsyncMock(return_value={"ct0": "private"})
    monkeypatch.setattr(cli, "resolve_ct0", resolve)
    assert cli.main() == 0
    resolve.assert_awaited_once_with(expected, proxy=None)
    assert "private" not in capsys.readouterr().out


def test_missing_token(monkeypatch):
    monkeypatch.delenv("X_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["xkit", "verify"])
    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 2


def test_unconfirmed_follow(monkeypatch, capsys):
    monkeypatch.setenv("X_AUTH_TOKEN", "test")
    monkeypatch.setattr(sys, "argv", ["xkit", "action", "follow", "--target", "@example", "--verify"])
    action = AsyncMock(return_value={"ok": False, "verified": False, "ct0": "private"})
    monkeypatch.setattr(cli, "run_action", action)
    assert cli.main() == 1
    assert action.await_args.kwargs["verify"] is True
    assert "private" not in capsys.readouterr().out


@pytest.mark.parametrize("fail", [False, True])
def test_oauth_console_hides_secrets(monkeypatch, capsys, fail):
    monkeypatch.setenv("X_AUTH_TOKEN", "test")
    monkeypatch.setattr(sys, "argv", ["xkit", "oauth", "--url", "https://example.org"])
    oauth = AsyncMock(return_value={"ok": True, "code": "private", "redirect_uri": "private"})
    if fail:
        oauth.side_effect = RuntimeError("private")
    monkeypatch.setattr(cli, "authorize_oauth", oauth)
    assert cli.main() == int(fail)
    assert "private" not in capsys.readouterr().out
