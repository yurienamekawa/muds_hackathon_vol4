"""Supabase へのサインインと、自分の ID（user_id）を決める（Issue #7）。

- .env に SUPABASE_EMAIL と SUPABASE_PASSWORD があれば、そのユーザーでログインする
- なければ「匿名サインイン」を使う。初回だけ Supabase に新しい匿名ユーザーを作り、
  ログイン情報（ID と、ログインし直すための鍵）を data/supabase_session.json に残す。
  2回目からはこのファイルでログインし直すので、パソコンごとに同じ ID のまま
- このファイルを消すと別人扱いになるので、data/ は消さない

Supabase のダッシュボードで Authentication → Sign In / Providers →「Allow anonymous sign-ins」をオンにしておく。
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from core import config

log = logging.getLogger(__name__)


class AuthError(RuntimeError):
    pass


# 送信（Syncer）と Slack（core.notify.slack）が同時にログインし直すと、同じ鍵を2回使ってしまうので、1つずつにする
_sign_in_lock = threading.RLock()


def saved_user_id(path: Path | None = None) -> str | None:
    """前にサインインしたときの自分の ID（ネットにつながっていなくても読める）。"""
    path = path or config.SUPABASE_SESSION_PATH
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("user_id") or None
    except (FileNotFoundError, ValueError):
        return None


def _save(session: Any, path: Path) -> None:
    if session is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({
        "user_id": str(session.user.id),
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
    }), encoding="utf-8")
    os.chmod(tmp, 0o600)      # 自分だけ読める
    tmp.replace(path)


def create_client():
    """Supabase の接続を作る（まだログインしていない）。"""
    if not config.SUPABASE_URL or not config.SUPABASE_ANON_KEY:
        raise AuthError(".env の SUPABASE_URL と SUPABASE_ANON_KEY を入れてください（Project Settings → API）")
    from supabase import create_client as _create

    try:
        from supabase import ClientOptions
        options = ClientOptions(auto_refresh_token=False, persist_session=False)
    except ImportError:   # 古い supabase-py
        options = None
    return _create(config.SUPABASE_URL, config.SUPABASE_ANON_KEY, options=options) if options else \
        _create(config.SUPABASE_URL, config.SUPABASE_ANON_KEY)


def sign_in(client, path: Path | None = None) -> str:
    """ログインして、自分の ID を返す。ログイン情報は毎回保存し直す（鍵は使うたびに新しくなるため）。"""
    with _sign_in_lock:
        return _sign_in(client, path)


def _sign_in(client, path: Path | None = None) -> str:
    path = path or config.SUPABASE_SESSION_PATH

    if config.SUPABASE_EMAIL and config.SUPABASE_PASSWORD:
        res = client.auth.sign_in_with_password({"email": config.SUPABASE_EMAIL, "password": config.SUPABASE_PASSWORD})
        _save(res.session, path)
        return str(res.user.id)

    saved = None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except ValueError:
        log.warning("%s が壊れています", path)

    if saved:
        try:
            res = client.auth.set_session(saved["access_token"], saved["refresh_token"])
        except Exception as e:
            # 匿名ユーザーは、鍵が切れたら同じ ID に戻れない。勝手に新しい ID を作ると別人扱いになるので止める
            raise AuthError(
                f"保存してあるログイン情報でログインできませんでした（{e}）。"
                f"ネットにつながっているか確かめてください。ずっと続くときは相談してください（{path} は消さない）"
            ) from e
        session = res.session or client.auth.get_session()
        _save(session, path)
        return str(session.user.id)

    res = client.auth.sign_in_anonymously()
    _save(res.session, path)
    log.info("Supabase に匿名でサインインしました。このパソコンの ID: %s", res.user.id)
    return str(res.user.id)


def local_user_id(path: Path | None = None) -> str:
    """Supabase に送らないときの、このパソコンだけの ID（初回に作って残す。ネットはいらない）。"""
    import uuid

    path = path or config.LOCAL_USER_ID_PATH
    try:
        uid = path.read_text(encoding="utf-8").strip()
        if uid:
            return uid
    except FileNotFoundError:
        pass
    uid = f"local-{uuid.uuid4()}"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(uid, encoding="utf-8")
    return uid


def resolve_user_id() -> str:
    """記録に使う自分の ID を決める。.env の USER_ID → 保存してある ID →
    送らない設定ならこのパソコンだけの ID → 初回なら匿名サインインで作る。"""
    if config.USER_ID:
        return config.USER_ID
    uid = saved_user_id()
    if uid:
        return uid
    if not config.SYNC_ENABLED:
        return local_user_id()
    try:
        return sign_in(create_client())
    except AuthError:
        raise
    except Exception as e:
        raise AuthError(
            f"初回の起動では、ID を作るためにネットにつながっている必要があります（{e}）。"
            "Supabase で「Allow anonymous sign-ins」がオンになっているかも確かめてください"
        ) from e
