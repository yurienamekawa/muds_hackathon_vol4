"""Slack（スマホ）から自己申告に答える（core/notify/slack.py と self_report.ask_anywhere）。Slack にはつながない。"""

from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from core.logger import self_report as sr
from core.notify import slack as sl

ME = "U123"


class FakeWeb:
    """slack_sdk の WebClient のまね。送った・書き換えたメッセージを覚えておく。"""

    def __init__(self, fail_post: bool = False) -> None:
        self.posted: list[dict] = []
        self.updated: list[dict] = []
        self.fail_post = fail_post

    def conversations_open(self, users):
        return {"channel": {"id": "D1"}}

    def chat_postMessage(self, **kw):
        if self.fail_post:
            raise RuntimeError("送れない")
        self.posted.append(kw)
        return {"channel": kw["channel"], "ts": f"1.{len(self.posted)}"}

    def views_open(self, **kw):
        self.opened = kw
        return {"ok": True}

    def chat_update(self, **kw):
        self.updated.append(kw)
        return {"ok": True}


def make_asker(**kw) -> tuple[sl.SlackAsker, FakeWeb]:
    web = FakeWeb(**kw)
    return sl.SlackAsker("xoxb", "xapp", ME, web=web, clock=lambda: 1_700_000_000_000), web


def press(asker: sl.SlackAsker, value: str, user: str = ME, ts: str = "1.1"):
    return asker.handle_action({
        "type": "block_actions",
        "user": {"id": user},
        "channel": {"id": "D1"},
        "message": {"ts": ts},
        "actions": [{"action_id": f"{sl.ACTION_PREFIX}_x", "value": value}],
    })


class BlocksTest(unittest.TestCase):
    def test_buttons(self):
        blocks = sl.prompt_blocks("abc")
        values = [e["value"] for b in blocks if b["type"] == "actions" for e in b["elements"]]
        self.assertEqual(values, [f"abc:{v}" for v in range(0, 101, 10)] + ["abc:detail", "abc:skip"])
        # Slack は1つの actions に25個まで。action_id はメッセージの中で重ならない
        ids = [e["action_id"] for b in blocks if b["type"] == "actions" for e in b["elements"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_parse_value(self):
        self.assertEqual(sl.parse_value("abc:60"), ("abc", 60))
        self.assertEqual(sl.parse_value("abc:skip"), ("abc", None))
        for bad in ("", "60", "abc:", "abc:x", "abc:101", "abc:-10"):
            self.assertIsNone(sl.parse_value(bad), bad)


class HandleActionTest(unittest.TestCase):
    def test_answer(self):
        asker, web = make_asker()
        prompt = asker.post_prompt()
        self.assertEqual(web.posted[0]["channel"], "D1")
        self.assertEqual(press(asker, f"{prompt.id}:70"), 70)
        self.assertTrue(prompt.done)
        self.assertEqual((prompt.fatigue, prompt.source), (70, "slack"))
        # 2回目は受け付けない
        self.assertEqual(press(asker, f"{prompt.id}:20"), "ignored")
        self.assertEqual(prompt.fatigue, 70)
        asker.finish(prompt)
        self.assertIn("記録しました", web.updated[-1]["text"])
        self.assertEqual(len(web.updated[-1]["blocks"]), 1)          # ボタンが消える

    def test_skip(self):
        asker, _ = make_asker()
        prompt = asker.post_prompt()
        self.assertIsNone(press(asker, f"{prompt.id}:skip"))
        self.assertEqual((prompt.fatigue, prompt.source), (None, "skip"))

    def test_unknown_prompt(self):
        asker, web = make_asker()
        self.assertEqual(press(asker, "old:50", ts="9.9"), "ignored")
        self.assertIn("締め切りました", web.updated[-1]["text"])
        self.assertEqual(web.updated[-1]["ts"], "9.9")

    def test_other_user(self):
        asker, _ = make_asker()
        prompt = asker.post_prompt()
        self.assertEqual(press(asker, f"{prompt.id}:50", user="U999"), "ignored")
        self.assertFalse(prompt.done)

    def test_finished_prompt_is_closed(self):
        asker, web = make_asker()
        prompt = asker.post_prompt()
        asker.finish(prompt)                                          # 時間切れ
        self.assertIn("時間切れ", web.updated[-1]["text"])
        self.assertEqual(press(asker, f"{prompt.id}:50"), "ignored")


class ModalTest(unittest.TestCase):
    """「細かく入力」：小窓で 0〜100 を1きざみで答える。"""

    def submit(self, asker, prompt_id, value, user=ME):
        return asker.handle_modal({
            "type": "view_submission",
            "user": {"id": user},
            "view": {"callback_id": sl.MODAL_ID, "private_metadata": prompt_id,
                     "state": {"values": {"fatigue": {"value": {"type": "number_input", "value": value}}}}},
        })

    def test_open_and_answer(self):
        asker, web = make_asker()
        prompt = asker.post_prompt()
        payload = {"type": "block_actions", "user": {"id": ME}, "trigger_id": "T1",
                   "channel": {"id": "D1"}, "message": {"ts": "1.1"},
                   "actions": [{"action_id": f"{sl.ACTION_PREFIX}_detail", "value": f"{prompt.id}:detail"}]}
        self.assertEqual(asker.handle_action(payload), "modal")
        self.assertEqual(web.opened["trigger_id"], "T1")
        self.assertEqual(web.opened["view"]["private_metadata"], prompt.id)
        self.assertFalse(prompt.done)                       # 開いただけでは答えにならない
        self.assertEqual(self.submit(asker, prompt.id, "37"), 37)
        self.assertEqual((prompt.fatigue, prompt.source), (37, "slack"))

    def test_bad_values(self):
        asker, _ = make_asker()
        prompt = asker.post_prompt()
        for bad in ("", "abc", "101", "-1"):
            self.assertEqual(self.submit(asker, prompt.id, bad), "ignored", bad)
        self.assertEqual(self.submit(asker, prompt.id, "50", user="U999"), "ignored")
        self.assertEqual(self.submit(asker, "old", "50"), "ignored")
        self.assertFalse(prompt.done)

    def test_closed_prompt(self):
        asker, web = make_asker()
        prompt = asker.post_prompt()
        asker.finish(prompt)
        payload = {"type": "block_actions", "user": {"id": ME}, "trigger_id": "T1",
                   "channel": {"id": "D1"}, "message": {"ts": "1.1"},
                   "actions": [{"action_id": f"{sl.ACTION_PREFIX}_detail", "value": f"{prompt.id}:detail"}]}
        self.assertEqual(asker.handle_action(payload), "ignored")
        self.assertIn("締め切りました", web.updated[-1]["text"])


class BarTest(unittest.TestCase):
    """「バーで答える」：スマホのページで答え、Supabase を通して PC が受け取る。"""

    def make(self, answers):
        web = FakeWeb()
        taken = []

        def take(key):
            taken.append(key)
            return answers.pop(0) if answers else None

        asker = sl.SlackAsker("xoxb", "xapp", ME, web=web, clock=lambda: 1_700_000_000_000,
                              bar_url="https://bar.example/", supabase_url="https://x.supabase.co/",
                              anon_key="anon", take_answer=take, poll_s=0.05)
        return asker, web, taken

    def test_link(self):
        from urllib.parse import parse_qs, urlsplit
        asker, web, _ = self.make([])
        prompt = asker.post_prompt()
        button = web.posted[0]["blocks"][1]["elements"][0]
        self.assertEqual(button["text"]["text"], "バーで答える")
        url = urlsplit(button["url"])
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}", "https://bar.example/")
        self.assertEqual(url.query, "")                                  # 値は # のあとだけ
        frag = {k: v[0] for k, v in parse_qs(url.fragment).items()}
        self.assertEqual(frag["k"], prompt.key)
        self.assertEqual(frag["u"], "https://x.supabase.co")
        self.assertEqual(frag["a"], "anon")
        self.assertEqual(int(frag["e"]), 1_700_000_000_000 + int(sl.config.SLACK_TIMEOUT_MIN * 60_000))
        asker.finish(prompt)

    def test_answer_from_page(self):
        asker, web, taken = self.make([None, None, 72])
        prompt = asker.post_prompt()
        self.assertTrue(prompt.wait(2))
        self.assertEqual((prompt.fatigue, prompt.source), (72, "slack"))
        self.assertTrue(all(k == prompt.key for k in taken))
        asker.finish(prompt)
        self.assertIn("記録しました：*72*", web.updated[-1]["text"])

    def test_bad_values_ignored(self):
        asker, _, _ = self.make([150, True, "50", 30])
        prompt = asker.post_prompt()
        self.assertTrue(prompt.wait(2))
        self.assertEqual(prompt.fatigue, 30)
        asker.finish(prompt)

    def test_stops_after_finish(self):
        asker, _, taken = self.make([])
        prompt = asker.post_prompt()
        time.sleep(0.15)
        asker.finish(prompt)
        time.sleep(0.15)
        n = len(taken)
        time.sleep(0.2)
        self.assertEqual(len(taken), n)                                 # 締め切ったら見に行かない

    def test_errors_keep_polling(self):
        calls = []

        def take(key):
            calls.append(key)
            if len(calls) < 3:
                raise OSError("つながらない")
            return 20

        asker, _, _ = self.make([])
        asker.take_answer = take
        prompt = asker.post_prompt()
        self.assertTrue(prompt.wait(2))
        self.assertEqual(prompt.fatigue, 20)
        asker.finish(prompt)

    def test_skip_button_still_works(self):
        asker, _, _ = self.make([])
        prompt = asker.post_prompt()
        self.assertIsNone(press(asker, f"{prompt.id}:skip"))
        self.assertEqual(prompt.source, "skip")
        # URL のボタンの押下（action_id が bar_open）は何もしない
        self.assertEqual(asker.handle_action({"type": "block_actions", "user": {"id": ME},
                                              "actions": [{"action_id": "bar_open"}]}), "ignored")
        asker.finish(prompt)


class AskAnywhereTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(sr.config, "SLACK_TIMEOUT_MIN", 2 / 60)   # 2秒
        p.start()
        self.addCleanup(p.stop)

    def test_no_slack(self):
        self.assertEqual(sr.ask_anywhere(None, pc_ask=lambda t=None, **kw: 30), 30)

    def test_pc_first(self):
        asker, web = make_asker()
        self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: 40), 40)
        self.assertIn("PC で答えました", web.updated[-1]["text"])

    def test_slack_first_closes_pc_window(self):
        asker, web = make_asker()
        closed = threading.Event()

        def pc(timeout_s=None, cancel=None):
            # PC のウィンドウは答えずに開いたまま。cancel が立ったら閉じる
            cancel.wait(10)
            closed.set()
            return None

        def press_soon():
            time.sleep(0.2)
            press(asker, f"{next(iter(asker._pending))}:80")

        threading.Thread(target=press_soon).start()
        t = time.monotonic()
        self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=pc), 80)
        self.assertLess(time.monotonic() - t, 2)
        self.assertTrue(closed.is_set())
        self.assertIn("記録しました", web.updated[-1]["text"])

    def test_slack_after_pc_window_closed(self):
        """PC のウィンドウが閉じた（時間切れ）あとでも、スマホで答えれば残る。"""
        asker, _ = make_asker()

        def press_later():
            time.sleep(0.5)
            press(asker, f"{next(iter(asker._pending))}:60")

        threading.Thread(target=press_later).start()
        self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: None), 60)

    def test_nobody_answers(self):
        asker, web = make_asker()
        self.assertIsNone(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: None))
        self.assertIn("時間切れ", web.updated[-1]["text"])

    def test_slack_post_fails(self):
        asker, _ = make_asker(fail_post=True)
        with self.assertLogs("core.logger.self_report", "WARNING"):
            self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: 50), 50)


class FromConfigTest(unittest.TestCase):
    def test_off_without_settings(self):
        with mock.patch.object(sl.config, "SLACK_ENABLED", False):
            self.assertIsNone(sl.from_config())


if __name__ == "__main__":
    unittest.main()
