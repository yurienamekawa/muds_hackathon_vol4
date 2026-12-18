"""クラスルームとカレンダーの Google ログインで共通の部分（Issue #62）。

クラスルームは大学のアカウント、カレンダーは自分のアカウント、のように別々の Google アカウントでつなげるようにする。

- ログインのときは毎回「アカウントを選ぶ」画面を出す（いつも使っているアカウントで勝手に進まないように）
- どのアカウントでつないだか（メールアドレス）は data/google_accounts.json に置くだけ。
  メニューバーに出すためだけに使い、ログ・SQLite・Supabase には入れない
- ログアウトは、そのつなぎ先のトークン・メールアドレス・前回取ってきた分を消す。もう片方には触らない
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from core import config

# メールアドレスを知るための権限（ログインした本人のメールアドレスだけ。ほかの情報は読まない）
EMAIL_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email"]
# 毎回アカウントを選ぶ画面を出す。consent も付けて、2回目以降のログインでもトークンの更新用の情報をもらう
LOGIN_PROMPT = "select_account consent"

# Google が返す権限の名前が頼んだものと少し違っても止めない（openid が付く、別名で返る など）
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

SERVICES = ("classroom", "calendar")


def _token_path(service: str) -> Path:
    return {"classroom": config.GOOGLE_TOKEN_PATH, "calendar": config.GOOGLE_CALENDAR_TOKEN_PATH}[service]


def _cache_path(service: str) -> Path:
    return {"classroom": config.CLASSROOM_CACHE_PATH, "calendar": config.CALENDAR_CACHE_PATH}[service]


# ----------------------------------------------------------------------
# つないだアカウント（メールアドレス）の記録。パソコンの中だけ
# ----------------------------------------------------------------------
def _read_accounts() -> dict:
    try:
        data = json.loads(config.GOOGLE_ACCOUNTS_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_accounts(data: dict) -> None:
    path = config.GOOGLE_ACCOUNTS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def email(service: str) -> str | None:
    """そのつなぎ先にログインしたアカウントのメールアドレス。分からなければ None。"""
    v = _read_accounts().get(service)
    return v if isinstance(v, str) and v else None


def remember(service: str, address: str | None) -> None:
    data = _read_accounts()
    if address:
        data[service] = address
    else:
        data.pop(service, None)    # 前のアカウントのメールアドレスを残さない
    _write_accounts(data)


def logged_in(service: str) -> bool:
    return _token_path(service).exists()


def status_label(service: str) -> str:
    """メニューバーに出す「クラスルーム：○○@xxx.ac.jp」の文字。"""
    name = {"classroom": "クラスルーム", "calendar": "カレンダー"}[service]
    if not logged_in(service):
        return f"{name}：つないでいません"
    return f"{name}：{email(service) or 'つないでいます（ログインし直すとアカウントが出ます）'}"


# ----------------------------------------------------------------------
# ログイン・ログアウト
# ----------------------------------------------------------------------
def email_from_credentials(creds) -> str | None:
    """ログインしたときに Google から直接もらった id_token から、メールアドレスを読む。"""
    token = getattr(creds, "id_token", None)
    if not token:
        return None
    try:
        from google.auth import jwt

        # Google のトークン用の窓口から HTTPS で直接もらったものなので、署名の確かめは省く（表示に使うだけ）
        claims = jwt.decode(token, verify=False)
    except Exception:
        return None
    v = claims.get("email")
    return v if isinstance(v, str) and v else None


def browser_login(scopes: list[str]):
    """ブラウザでアカウントを選んでログインし、トークン（Credentials）を返す。保存はしない。"""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not config.CLASSROOM_CREDENTIALS_PATH.exists():
        raise FileNotFoundError(f"{config.CLASSROOM_CREDENTIALS_PATH} がありません（docs/classroom.md を見て作る）")
    flow = InstalledAppFlow.from_client_secrets_file(str(config.CLASSROOM_CREDENTIALS_PATH),
                                                     [*scopes, *EMAIL_SCOPES])
    return flow.run_local_server(port=0, prompt=LOGIN_PROMPT)


def save_login(service: str, creds) -> str | None:
    """トークンを保存して、ログインしたアカウントのメールアドレスを覚える。メールアドレスを返す。"""
    token_path = _token_path(service)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    os.chmod(token_path, 0o600)
    address = email_from_credentials(creds)
    if address != email(service):
        _cache_path(service).unlink(missing_ok=True)   # 別のアカウントに変えたら、前のアカウントの課題・予定は使わない
    remember(service, address)
    return address


def logout(service: str) -> None:
    """そのつなぎ先だけログアウトする（トークン・メールアドレス・前回取ってきた分を消す）。もう片方はそのまま。"""
    _token_path(service).unlink(missing_ok=True)
    _cache_path(service).unlink(missing_ok=True)
    remember(service, None)
