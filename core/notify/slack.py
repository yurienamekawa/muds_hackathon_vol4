"""Slack の DM で自己申告を聞く（スマホから答えられるようにする）。設定は docs/slack.md。

- 自分あての DM に「今の疲れ度合いは？」と 0〜100（10きざみ）のボタンを送る。スマホに通知が届く
- ボタンの押下は Socket Mode で受け取る（Mac から Slack へつなぎに行くだけなので、公開 URL やサーバーはいらない）
- 押したら、そのメッセージを「記録しました：60」に書き換えてボタンを消す
- SLACK_BAR_URL があれば、ボタンの代わりに「バーで答える」を出す。押すとスマホのブラウザで PC と同じバーのページ
  （mobile/index.html）が開き、答えは Supabase の mobile_answers を通して届く（PC が数秒おきに見に行く）
- PC のウィンドウで先に答えた・時間切れ、のときも、メッセージを書き換えてボタンを消す

Slack アプリは1人1つ作る。Socket Mode は、同じアプリにつないでいる Mac が複数あると、
押したボタンをどれか1台にしか届けないため（2人で共有すると、自分の申告が相手の Mac に届くことがある）。

試すとき:
    python -m core.notify.slack       自分あてに1回送って、押すのを待つ（DB には保存しない）
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from typing import Callable

from core import config

log = logging.getLogger(__name__)

ACTION_PREFIX = "self_report"
CHOICES = list(range(0, 101, 10))
SKIP = "skip"          # 「今は答えない」
DETAIL = "detail"      # 「細かく入力」（0〜100 を1きざみで入れる小窓を開く）
MODAL_ID = "self_report_modal"


# ----------------------------------------------------------------------
# メッセージの中身（Slack に頼らず作れるので、テストしやすい）
# ----------------------------------------------------------------------
def _hm(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%H:%M")


def prompt_blocks(prompt_id: str) -> list[dict]:
    """0〜100 のボタンを並べたメッセージ。スマホで押しやすいように 0〜50 と 60〜100 の2段に分ける。"""
    def button(v: int) -> dict:
        return {
            "type": "button",
            "text": {"type": "plain_text", "text": str(v)},
            "value": f"{prompt_id}:{v}",
            "action_id": f"{ACTION_PREFIX}_{v}",
        }

    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*今の疲れ度合いは？*\n0 = まったく疲れていない　100 = これ以上ないほど疲れている"}},
        {"type": "actions", "block_id": "row1", "elements": [button(v) for v in CHOICES if v <= 50]},
        {"type": "actions", "block_id": "row2", "elements": [button(v) for v in CHOICES if v > 50]},
        {"type": "actions", "block_id": "row3", "elements": [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "細かく入力"},
                "value": f"{prompt_id}:{DETAIL}",
                "action_id": f"{ACTION_PREFIX}_{DETAIL}",
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "今は答えない"},
                "value": f"{prompt_id}:{SKIP}",
                "action_id": f"{ACTION_PREFIX}_{SKIP}",
            },
        ]},
    ]


def modal_view(prompt_id: str) -> dict:
    """「細かく入力」で開く小窓。0〜100 の数字を1きざみで入れる（Slack にはバーがないため）。"""
    return {
        "type": "modal",
        "callback_id": MODAL_ID,
        "private_metadata": prompt_id,
        "title": {"type": "plain_text", "text": "今の疲れ度合い"},
        "submit": {"type": "plain_text", "text": "答える"},
        "close": {"type": "plain_text", "text": "やめる"},
        "blocks": [{
            "type": "input",
            "block_id": "fatigue",
            "label": {"type": "plain_text", "text": "0〜100 で入れてください"},
            "hint": {"type": "plain_text", "text": "0 = まったく疲れていない　100 = これ以上ないほど疲れている"},
            "element": {
                "type": "number_input",
                "action_id": "value",
                "is_decimal_allowed": False,
                "min_value": "0",
                "max_value": "100",
            },
        }],
    }


def read_modal(view: dict) -> tuple[str, int] | None:
    """小窓で答えた (prompt_id, 0〜100)。読めなければ None。"""
    try:
        raw = view["state"]["values"]["fatigue"]["value"]["value"]
        fatigue = int(raw)
    except (KeyError, TypeError, ValueError):
        return None
    prompt_id = view.get("private_metadata") or ""
    return (prompt_id, fatigue) if prompt_id and 0 <= fatigue <= 100 else None


def bar_link(bar_url: str, key: str, supabase_url: str, anon_key: str, expires_ms: int) -> str:
    """バーのページへのリンク。値は # のあとに入れる（ページのサーバーには送られない）。"""
    frag = urllib.parse.urlencode({"k": key, "u": supabase_url, "a": anon_key, "e": expires_ms})
    return f"{bar_url.split('#')[0]}#{frag}"


def bar_blocks(prompt_id: str, link: str) -> list[dict]:
    """「バーで答える」を出すメッセージ（スマホのブラウザで PC と同じバーを開く）。"""
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": "*今の疲れ度合いは？*\nボタンを押すと、PC と同じバーが開きます"}},
        {"type": "actions", "block_id": "bar", "elements": [
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "バーで答える"},
                "style": "primary",
                "url": link,
                "action_id": "bar_open",          # 押してもここでは何もしない（答えは Supabase から届く）
            },
            {
                "type": "button",
                "text": {"type": "plain_text", "text": "今は答えない"},
                "value": f"{prompt_id}:{SKIP}",
                "action_id": f"{ACTION_PREFIX}_{SKIP}",
            },
        ]},
    ]


def done_blocks(text: str) -> list[dict]:
    """答えたあと・締め切ったあと（ボタンを消す）。"""
    return [{"type": "section", "text": {"type": "mrkdwn", "text": text}}]


def parse_value(value: str) -> tuple[str, int | None] | None:
    """ボタンの value（"<prompt_id>:<値>"）を読む。(prompt_id, 0〜100 か None＝答えない)。読めなければ None。"""
    prompt_id, sep, v = (value or "").rpartition(":")
    if not sep or not prompt_id:
        return None
    if v in (SKIP, DETAIL):
        return prompt_id, None
    try:
        fatigue = int(v)
    except ValueError:
        return None
    return (prompt_id, fatigue) if 0 <= fatigue <= 100 else None


# ----------------------------------------------------------------------
# 1回分の問い
# ----------------------------------------------------------------------
class Prompt:
    """1回の問い。PC と Slack のどちらか先に答えたほうだけを受け付ける。"""

    def __init__(self, prompt_id: str, prompt_ms: int) -> None:
        self.id = prompt_id
        self.prompt_ms = prompt_ms
        self.channel: str | None = None
        self.ts: str | None = None
        self.fatigue: int | None = None
        self.source: str | None = None      # "slack" / "pc" / "skip"（答えない）
        self.key: str | None = None         # バーのページの鍵（バーで聞くときだけ）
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


# ----------------------------------------------------------------------
# Slack とのやりとり
# ----------------------------------------------------------------------
class SlackAsker:
    """DM にボタンを送り、押されたら Prompt に答えを入れる。

    web：slack_sdk の WebClient（テストではまねたものを渡す）
    """

    def __init__(self, bot_token: str, app_token: str, user_id: str, web=None,
                 clock: Callable[[], int] | None = None, bar_url: str = "",
                 supabase_url: str = "", anon_key: str = "",
                 take_answer: Callable[[str], int | None] | None = None,
                 poll_s: float | None = None) -> None:
        from core.storage.db import now_ms

        self.bar_url = bar_url
        self.supabase_url = supabase_url.rstrip("/")
        self.anon_key = anon_key
        self.take_answer = take_answer or self._take_from_supabase
        self.poll_s = config.SLACK_BAR_POLL_S if poll_s is None else poll_s
        self.bot_token = bot_token
        self.app_token = app_token
        self.user_id = user_id
        self.clock = clock or now_ms
        if web is None:
            from slack_sdk import WebClient
            web = WebClient(token=bot_token)
        self.web = web
        self._socket = None
        self._channel: str | None = None
        self._pending: dict[str, Prompt] = {}
        self._lock = threading.Lock()

    # --- つなぐ -------------------------------------------------------
    def start(self) -> None:
        """ボタンの押下を受け取り始める（裏のスレッドで動き、切れたら自動でつなぎ直す）。"""
        from slack_sdk.socket_mode import SocketModeClient

        self._socket = SocketModeClient(app_token=self.app_token, web_client=self.web)
        self._socket.socket_mode_request_listeners.append(self._on_request)
        self._socket.connect()
        log.info("Slack：つなぎました。自己申告をスマホにも送ります")

    def stop(self) -> None:
        if self._socket is not None:
            try:
                self._socket.close()
            except Exception:
                log.debug("Slack を閉じるときのエラー", exc_info=True)
            self._socket = None

    def _dm_channel(self) -> str:
        if self._channel is None:
            res = self.web.conversations_open(users=self.user_id)
            self._channel = res["channel"]["id"]
        return self._channel

    # --- 聞く ---------------------------------------------------------
    def post_prompt(self, prompt_ms: int | None = None) -> Prompt:
        """DM にボタンを送る。送れなければ例外（呼んだ側は PC だけで聞く）。"""
        prompt = Prompt(uuid.uuid4().hex[:12], prompt_ms if prompt_ms is not None else self.clock())
        if self.bar_url:
            prompt.key = str(uuid.uuid4())          # 推測できない鍵。これを知っている人だけが答えを置ける・読める
            expires_ms = self.clock() + int(config.SLACK_TIMEOUT_MIN * 60_000)
            link = bar_link(self.bar_url, prompt.key, self.supabase_url, self.anon_key, expires_ms)
            blocks = bar_blocks(prompt.id, link)
        else:
            blocks = prompt_blocks(prompt.id)
        res = self.web.chat_postMessage(
            channel=self._dm_channel(),
            text="今の疲れ度合いは？（0〜100）",          # スマホの通知に出る文
            blocks=blocks,
        )
        prompt.channel = res["channel"]
        prompt.ts = res["ts"]
        with self._lock:
            self._pending[prompt.id] = prompt
        if prompt.key:
            threading.Thread(target=self._poll, args=(prompt,), name="slack-bar", daemon=True).start()
        return prompt

    # --- バーのページの答え（Supabase）--------------------------------------
    def _poll(self, prompt: Prompt) -> None:
        """締め切るまで、スマホの答えが Supabase に届いたかを数秒おきに見る。"""
        while not prompt.done:
            with self._lock:
                if prompt.id not in self._pending:
                    return
            try:
                value = self.take_answer(prompt.key)
            except Exception as e:
                log.debug("スマホの答えを見に行けませんでした（次の回にもう一度）: %s", e)
                value = None
            if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 100:
                prompt.answer(value, "slack")
                return
            prompt.wait(self.poll_s)

    def _take_from_supabase(self, key: str) -> int | None:
        req = urllib.request.Request(
            f"{self.supabase_url}/rest/v1/rpc/take_mobile_answer",
            data=json.dumps({"p_key": key}).encode(),
            headers={"Content-Type": "application/json", "apikey": self.anon_key,
                     "Authorization": f"Bearer {self.anon_key}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read() or b"null")

    def finish(self, prompt: Prompt) -> None:
        """問いを締め切り、メッセージを書き換えてボタンを消す。"""
        with self._lock:
            self._pending.pop(prompt.id, None)
        if prompt.source == "slack":
            text = f"✅ 記録しました：*{prompt.fatigue}*（{_hm(prompt.prompt_ms)} の申告）"
        elif prompt.source == "pc":
            text = f"💻 PC で答えました：*{prompt.fatigue}*（{_hm(prompt.prompt_ms)} の申告）"
        elif prompt.source == "skip":
            text = f"今回は答えませんでした（{_hm(prompt.prompt_ms)} の申告）"
        else:
            text = f"⌛ 時間切れで締め切りました（{_hm(prompt.prompt_ms)} の申告）"
        self._update(prompt.channel, prompt.ts, text)

    def _update(self, channel: str | None, ts: str | None, text: str) -> None:
        if not channel or not ts:
            return
        try:
            self.web.chat_update(channel=channel, ts=ts, text=text, blocks=done_blocks(text))
        except Exception:
            log.warning("Slack のメッセージを書き換えられませんでした", exc_info=True)

    # --- 押されたとき ---------------------------------------------------
    def _on_request(self, client, req) -> None:
        from slack_sdk.socket_mode.response import SocketModeResponse

        # まず受け取ったことを返す（3秒以内に返さないと、スマホにエラーが出る）
        client.send_socket_mode_response(SocketModeResponse(envelope_id=req.envelope_id))
        if req.type != "interactive":
            return
        try:
            if req.payload.get("type") == "view_submission":
                self.handle_modal(req.payload)
            else:
                self.handle_action(req.payload)
        except Exception:
            log.exception("Slack のボタンを処理できませんでした")

    def handle_action(self, payload: dict) -> int | None | str:
        """ボタンの押下を1つ処理する。受け付けた値（答えないは None）を返す。受け付けなかったら "ignored"。"""
        if payload.get("type") != "block_actions":
            return "ignored"
        if (payload.get("user") or {}).get("id") != self.user_id:
            log.warning("自分以外の人のボタンの押下が届きました（Slack アプリを2人で共有していませんか）")
            return "ignored"
        for action in payload.get("actions") or []:
            if not str(action.get("action_id", "")).startswith(ACTION_PREFIX):
                continue
            parsed = parse_value(action.get("value", ""))
            if parsed is None:
                continue
            prompt_id, fatigue = parsed
            if action.get("value", "").endswith(f":{DETAIL}"):
                return self._open_modal(payload, prompt_id)
            with self._lock:
                prompt = self._pending.get(prompt_id)
            channel = (payload.get("channel") or {}).get("id")
            ts = (payload.get("message") or {}).get("ts") or (payload.get("container") or {}).get("message_ts")
            if prompt is None:
                # アプリを起動し直した・もう締め切った問い
                self._update(channel, ts, "⌛ この申告はもう締め切りました（記録していません）")
                return "ignored"
            if prompt.answer(fatigue, "slack" if fatigue is not None else "skip"):
                return fatigue
            return "ignored"
        return "ignored"


    def _open_modal(self, payload: dict, prompt_id: str) -> str:
        """「細かく入力」：数字を入れる小窓を開く。答えは handle_modal で受け取る。"""
        with self._lock:
            open_ = prompt_id in self._pending
        if not open_:
            channel = (payload.get("channel") or {}).get("id")
            ts = (payload.get("message") or {}).get("ts")
            self._update(channel, ts, "⌛ この申告はもう締め切りました（記録していません）")
            return "ignored"
        self.web.views_open(trigger_id=payload["trigger_id"], view=modal_view(prompt_id))
        return "modal"

    def handle_modal(self, payload: dict) -> int | str:
        """小窓の「答える」。受け付けた値を返す。受け付けなかったら "ignored"。"""
        if (payload.get("user") or {}).get("id") != self.user_id:
            return "ignored"
        view = payload.get("view") or {}
        if view.get("callback_id") != MODAL_ID:
            return "ignored"
        parsed = read_modal(view)
        if parsed is None:
            return "ignored"
        prompt_id, fatigue = parsed
        with self._lock:
            prompt = self._pending.get(prompt_id)
        if prompt is not None and prompt.answer(fatigue, "slack"):
            return fatigue
        return "ignored"


_asker: SlackAsker | None = None
_asker_lock = threading.Lock()


def from_config(start: bool = True) -> SlackAsker | None:
    """.env に Slack の設定があれば、つないだ SlackAsker を返す（1つのプログラムで1つだけ）。なければ None。"""
    global _asker
    if not config.SLACK_ENABLED:
        return None
    with _asker_lock:
        if _asker is None:
            try:
                bar_url = config.SLACK_BAR_URL
                if bar_url and not (config.SUPABASE_URL and config.SUPABASE_ANON_KEY):
                    log.warning("SLACK_BAR_URL を使うには SUPABASE_URL・SUPABASE_ANON_KEY も要ります。10きざみのボタンで聞きます")
                    bar_url = ""
                asker = SlackAsker(config.SLACK_BOT_TOKEN, config.SLACK_APP_TOKEN, config.SLACK_USER_ID,
                                   bar_url=bar_url, supabase_url=config.SUPABASE_URL,
                                   anon_key=config.SUPABASE_ANON_KEY)
                if start:
                    asker.start()
            except ImportError:
                log.warning("slack_sdk が入っていません（pip install -r requirements.txt）。PC だけで聞きます")
                return None
            except Exception:
                log.warning("Slack につなげませんでした。PC だけで聞きます", exc_info=True)
                return None
            _asker = asker
        return _asker


def _try() -> None:
    """自分あてに1回送って、押されるのを待つ（DB には保存しない）。"""
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    if not config.SLACK_ENABLED:
        sys.exit(".env に SLACK_BOT_TOKEN・SLACK_APP_TOKEN・SLACK_USER_ID を入れてください（docs/slack.md）")
    asker = from_config()
    if asker is None:
        sys.exit("Slack につなげませんでした（上のメッセージを見てください）")
    prompt = asker.post_prompt()
    print("Slack に送りました。スマホでボタンを押してください（2分待ちます）")
    prompt.wait(120)
    asker.finish(prompt)
    print(f"受け取った値: {prompt.fatigue}（{prompt.source or '時間切れ'}）")
    asker.stop()


if __name__ == "__main__":
    _try()
