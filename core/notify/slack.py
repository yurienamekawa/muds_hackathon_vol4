"""スマホ（Slack）から自己申告に答える：Mac 側（docs/slack.md）。

- Slack に送るのは Supabase の Edge Function（supabase/functions/slack-prompt）。Slack の鍵はそちらにだけ置き、Mac には置かない
- Mac は、自分の Supabase のログインで Edge Function に「聞いて」と頼む → DM に「バーで答える」リンクが届く
- スマホのバーのページ（mobile/index.html）が答えを Supabase に置き、Mac が数秒おきに受け取りに行く
  （受け取れるのは、頼んだ本人のログインだけ）
- 自分の Slack のメンバーIDを登録して（メニューバーの「スマホ（Slack）につなぐ…」か、下のコマンド）、
  本人の Slack に届いた「つなぐ」を押すまでは、PC だけで聞く

使い方（ターミナルから）:
    python -m core.notify.slack link U01ABCDEF   自分の Slack のメンバーIDを登録する（Slack に「つなぐ」が届く）
    python -m core.notify.slack status           つないであるか
    python -m core.notify.slack unlink           つなぐのをやめる
    python -m core.notify.slack test             自分あてに1回送って、答えるのを待つ（記録には保存しない）
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable

from core import config

log = logging.getLogger(__name__)

FUNCTION = "slack-prompt"
SLACK_ID_RE = re.compile(r"^[UW][A-Z0-9]{2,}$")

MESSAGES = {
    "not_linked": "Slack にはまだつないでいません",
    "too_often": "少し前に送ったばかりです。1分ほど待ってください",
    "bad_slack_user_id": "メンバーIDの形がちがいます（U から始まる英数字）",
    "slack_user_not_found": "その Slack のメンバーが見つかりません。チームの Slack のメンバーIDか確かめてください",
    "not_configured": "Supabase の Slack の設定（SLACK_BOT_TOKEN・BAR_URL）がまだです",
    "unauthorized": "Supabase にログインできていません",
}


class SlackError(RuntimeError):
    """Slack（Edge Function）に頼めなかった。quiet なら、ログを大きく出さない（つないでいないだけ、など）。"""

    def __init__(self, message: str, code: str = "", quiet: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.quiet = quiet


class Prompt:
    """1回の問い。PC と Slack のどちらか先に答えたほうだけを受け付ける。"""

    def __init__(self, key: str, prompt_ms: int) -> None:
        self.key = key
        self.prompt_ms = prompt_ms
        self.fatigue: int | None = None
        self.source: str | None = None      # "slack" / "pc" / "skip"（答えない）
        self._lock = threading.Lock()
        self._done = threading.Event()

    def answer(self, fatigue: int | None, source: str) -> bool:
        """答えを入れる。もう答えが入っていれば何もしないで False。"""
        with self._lock:
            if self._done.is_set():
                return False
            self.fatigue = fatigue
            self.source = source
            self._done.set()
            return True

    def wait(self, timeout_s: float) -> bool:
        return self._done.wait(timeout_s)

    @property
    def done(self) -> bool:
        return self._done.is_set()


class SupabaseCalls:
    """自分の Supabase のログインで、Edge Function と RPC を呼ぶ。"""

    def __init__(self, url: str | None = None, anon_key: str | None = None) -> None:
        self.url = (url or config.SUPABASE_URL).rstrip("/")
        self.anon_key = anon_key or config.SUPABASE_ANON_KEY
        self._client = None
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    def token(self) -> str:
        """ログインの鍵。切れそうなときだけログインし直す（記録の送信と同じログイン情報を使う）。"""
        from core.sync import auth

        with self._lock:
            if self._token is None or time.time() > self._expires_at - 120:
                if self._client is None:
                    self._client = auth.create_client()
                auth.sign_in(self._client)
                session = self._client.auth.get_session()
                self._token = session.access_token
                self._expires_at = float(getattr(session, "expires_at", 0) or time.time() + 600)
            return self._token

    def _post(self, path: str, body: dict) -> Any:
        req = urllib.request.Request(
            f"{self.url}{path}", data=json.dumps(body).encode(), method="POST",
            headers={"Content-Type": "application/json", "apikey": self.anon_key,
                     "Authorization": f"Bearer {self.token()}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as res:
                return json.loads(res.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read() or b"{}")
                code, detail = body.get("error", ""), body.get("detail", "")
            except (ValueError, AttributeError):
                code, detail = "", ""
            message = MESSAGES.get(code) or f"Supabase がエラーを返しました（{e.code} {code}）"
            if detail:
                message += f"\n{detail}"
            raise SlackError(message,
                             code=code, quiet=code in ("not_linked", "too_often")) from e

    def function(self, action: str, **body) -> dict:
        return self._post(f"/functions/v1/{FUNCTION}", {"action": action, **body}) or {}

    def rpc(self, name: str, **args) -> Any:
        return self._post(f"/rest/v1/rpc/{name}", args)


class SlackAsker:
    """Slack の DM に「バーで答える」を送り、スマホの答えを Supabase から受け取る。

    calls：SupabaseCalls（テストではまねたものを渡す）
    """

    def __init__(self, calls=None, clock: Callable[[], int] | None = None, poll_s: float | None = None) -> None:
        from core.storage.db import now_ms

        self.calls = calls or SupabaseCalls()
        self.clock = clock or now_ms
        self.poll_s = config.SLACK_BAR_POLL_S if poll_s is None else poll_s
        self._pending: dict[str, Prompt] = {}
        self._lock = threading.Lock()

    # --- つなぐ -------------------------------------------------------
    def link(self, slack_user_id: str) -> None:
        slack_user_id = (slack_user_id or "").strip().upper()
        if not SLACK_ID_RE.match(slack_user_id):
            raise SlackError(MESSAGES["bad_slack_user_id"], code="bad_slack_user_id")
        self.calls.function("link", slack_user_id=slack_user_id)

    def status(self) -> dict:
        return self.calls.function("status")

    def unlink(self) -> None:
        self.calls.function("unlink")

    # --- 聞く ---------------------------------------------------------
    def post_prompt(self, prompt_ms: int | None = None) -> Prompt:
        """DM に送る。送れなければ SlackError など（呼んだ側は PC だけで聞く）。"""
        res = self.calls.function("ask", timeout_min=config.SLACK_TIMEOUT_MIN)
        key = res.get("key")
        if not key:
            raise SlackError("Supabase から鍵が返ってきませんでした")
        prompt = Prompt(key, prompt_ms if prompt_ms is not None else self.clock())
        with self._lock:
            self._pending[key] = prompt
        threading.Thread(target=self._poll, args=(prompt,), name="slack-poll", daemon=True).start()
        return prompt

    def _poll(self, prompt: Prompt) -> None:
        """締め切るまで、スマホの答えが届いたかを数秒おきに見る。"""
        while not prompt.done:
            with self._lock:
                if prompt.key not in self._pending:
                    return
            try:
                got = self.calls.rpc("take_mobile_answer", p_key=prompt.key)
            except Exception as e:
                log.debug("スマホの答えを見に行けませんでした（次の回にもう一度）: %s", e)
                got = None
            if isinstance(got, dict):
                if got.get("skipped") is True:
                    prompt.answer(None, "skip")
                    return
                value = got.get("fatigue")
                if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100:
                    prompt.answer(value, "slack")
                    return
            prompt.wait(self.poll_s)

    def finish(self, prompt: Prompt) -> None:
        """問いを締め切り、DM を「記録しました」などに書き換える。"""
        with self._lock:
            self._pending.pop(prompt.key, None)
        result = prompt.source or "timeout"
        try:
            self.calls.function("finish", key=prompt.key, result=result,
                                fatigue=prompt.fatigue if result == "pc" else None)
        except Exception:
            log.warning("Slack のメッセージを書き換えられませんでした", exc_info=True)

    def stop(self) -> None:
        with self._lock:
            self._pending.clear()


_asker: SlackAsker | None = None
_asker_lock = threading.Lock()


def unavailable_reason() -> str | None:
    """この Mac で Slack を使えないなら、その理由。使えるなら None。"""
    if config.SLACK_OFF:
        return ".env で SLACK=off になっています"
    if not config.SYNC_ENABLED:
        return "Supabase に送らない設定なので、Slack も使えません"
    if not config.SUPABASE_URL or not config.SUPABASE_ANON_KEY:
        return "SUPABASE_URL・SUPABASE_ANON_KEY が空です"
    return None


def from_config() -> SlackAsker | None:
    """Slack を使える Mac なら SlackAsker を返す（1つのプログラムで1つだけ）。使えなければ None。
    つないでいなくても返す（あとからつないだら、起動し直さずに届くように）。"""
    global _asker
    if unavailable_reason() is not None:
        return None
    with _asker_lock:
        if _asker is None:
            _asker = SlackAsker()
        return _asker


def _main() -> None:
    import argparse
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    for name in ("httpx", "httpcore", "hpack"):
        logging.getLogger(name).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description="スマホ（Slack）から自己申告に答える")
    parser.add_argument("command", choices=["link", "status", "unlink", "test"])
    parser.add_argument("slack_user_id", nargs="?", help="link のとき：自分の Slack のメンバーID（U から始まる）")
    args = parser.parse_args()

    reason = unavailable_reason()
    if reason:
        sys.exit(f"Slack は使えません：{reason}")
    asker = from_config()
    try:
        if args.command == "link":
            if not args.slack_user_id:
                sys.exit("メンバーIDを入れてください：python -m core.notify.slack link U01ABCDEF")
            asker.link(args.slack_user_id)
            print("Slack に「疲れログを、この Slack につなぎますか？」が届きます。スマホで「つなぐ」を押してください")
        elif args.command == "status":
            s = asker.status()
            if s.get("linked"):
                print(f"つないであります（{s.get('slack_user_id')}）")
            elif s.get("pending"):
                print(f"{s.get('slack_user_id')} に「つなぐ」を送ってあります。Slack で押すとつながります")
            else:
                print("まだつないでいません：python -m core.notify.slack link <メンバーID>")
        elif args.command == "unlink":
            asker.unlink()
            print("つなぐのをやめました。これからは PC だけで聞きます")
        else:
            prompt = asker.post_prompt()
            print("Slack に送りました。スマホで「バーで答える」から答えてください（2分待ちます。記録には保存しません）")
            prompt.wait(120)
            asker.finish(prompt)
            print(f"受け取った値: {prompt.fatigue}（{prompt.source or '時間切れ'}）")
    except SlackError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    _main()
