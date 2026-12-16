""".app の中に入れる設定ファイル（build/app.env）を作る（Issue #41）。

自分の .env から、**送り先の URL と公開キーだけ** を取り出す。
USER_ID・メール・パスワードは入れない（.app を入れた人は、それぞれ匿名サインインで自分の ID を持つ）。
Secret キー（service_role）だったら、作るのを止める（.app は誰でも中身を見られるので、Secret キーを入れると全員のデータが読める）。

    python packaging/make_app_env.py
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "app.env"


def read_env(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip().strip('"').strip("'")
    return values


def key_problem(key: str) -> str | None:
    """公開してよいキーなら None。だめなら理由。"""
    if not key:
        return "SUPABASE_ANON_KEY が空です"
    if key.startswith("sb_secret_"):
        return "Secret キー（sb_secret_…）です。Publishable キー（sb_publishable_…）を入れてください"
    if key.startswith("sb_publishable_"):
        return None
    parts = key.split(".")
    if len(parts) == 3:                      # 昔の形（JWT）。中の role を見る
        try:
            payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except ValueError:
            return "キーの形が読めません"
        if payload.get("role") != "anon":
            return f"role が {payload.get('role')!r} のキーです。anon（公開してよいキー）を入れてください"
        return None
    return "キーの形が読めません（sb_publishable_… か、anon の JWT を入れてください）"


def main() -> int:
    env_path = ROOT / ".env"
    if not env_path.exists():
        print(".env がありません", file=sys.stderr)
        return 1
    env = read_env(env_path)
    url = env.get("SUPABASE_URL", "")
    key = env.get("SUPABASE_ANON_KEY", "")
    if not url.startswith("https://"):
        print("SUPABASE_URL が https:// で始まっていません", file=sys.stderr)
        return 1
    problem = key_problem(key)
    if problem:
        print(f"止めました：{problem}", file=sys.stderr)
        return 1
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        "# .app の中に入れる設定（packaging/make_app_env.py が作る。GitHub に上げない）\n"
        f"SUPABASE_URL={url}\nSUPABASE_ANON_KEY={key}\n",
        encoding="utf-8",
    )
    print(f"{OUT.relative_to(ROOT)} を作りました（URL と公開キーだけ）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
