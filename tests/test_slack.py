"""スマホ（Slack）から自己申告に答える（core/notify/slack.py と self_report.ask_anywhere）。Supabase にはつながない。"""

from __future__ import annotations

import threading
import time
import unittest
from unittest import mock

from core.logger import self_report as sr
from core.notify import slack as sl


class FakeCalls:
    """SupabaseCalls のまね。Edge Function と RPC の呼び出しを覚えておく。"""

    def __init__(self, answers=None, ask_error: Exception | None = None) -> None:
        self.functions: list[tuple[str, dict]] = []
        self.answers = list(answers or [])
        self.takes: list[str] = []
        self.ask_error = ask_error
        self.n = 0

    def function(self, action, **body):
        self.functions.append((action, body))
        if action == "ask":
            if self.ask_error:
                raise self.ask_error
            self.n += 1
            return {"key": f"key-{self.n}", "expires_at": "x"}
        if action == "status":
            return {"linked": True, "slack_user_id": "U123"}
        return {"ok": True}

    def rpc(self, name, **args):
        assert name == "take_mobile_answer"
        self.takes.append(args["p_key"])
        item = self.answers.pop(0) if self.answers else None
        if isinstance(item, Exception):
            raise item
        return item

    def last(self, action):
        return [b for a, b in self.functions if a == action][-1]


def make(answers=None, **kw):
    calls = FakeCalls(answers, **kw)
    return sl.SlackAsker(calls=calls, clock=lambda: 1_700_000_000_000, poll_s=0.02), calls


class LinkTest(unittest.TestCase):
    def test_link(self):
        asker, calls = make()
        asker.link(" u01abcdef ")
        self.assertEqual(calls.last("link"), {"slack_user_id": "U01ABCDEF"})

    def test_bad_id(self):
        asker, calls = make()
        for bad in ("", "abc", "U", "U01-ABC", "<@U01>"):
            with self.assertRaises(sl.SlackError, msg=bad):
                asker.link(bad)
        self.assertEqual(calls.functions, [])


class PollTest(unittest.TestCase):
    def test_answer(self):
        asker, calls = make([None, None, {"fatigue": 72}])
        prompt = asker.post_prompt()
        self.assertEqual(calls.last("ask")["timeout_min"], sl.config.SLACK_TIMEOUT_MIN)
        self.assertTrue(prompt.wait(2))
        self.assertEqual((prompt.fatigue, prompt.source), (72, "slack"))
        self.assertTrue(all(k == prompt.key for k in calls.takes))
        asker.finish(prompt)
        self.assertEqual(calls.last("finish"), {"key": prompt.key, "result": "slack", "fatigue": None})

    def test_skip(self):
        asker, _ = make([{"skipped": True}])
        prompt = asker.post_prompt()
        self.assertTrue(prompt.wait(2))
        self.assertEqual((prompt.fatigue, prompt.source), (None, "skip"))

    def test_bad_values_ignored(self):
        asker, _ = make([{"fatigue": 150}, {"fatigue": True}, {"fatigue": "50"}, "x", 5, {"fatigue": 30}])
        prompt = asker.post_prompt()
        self.assertTrue(prompt.wait(2))
        self.assertEqual(prompt.fatigue, 30)

    def test_errors_keep_polling(self):
        asker, _ = make([OSError("つながらない"), OSError("つながらない"), {"fatigue": 20}])
        prompt = asker.post_prompt()
        self.assertTrue(prompt.wait(2))
        self.assertEqual(prompt.fatigue, 20)

    def test_stops_after_finish(self):
        asker, calls = make()
        prompt = asker.post_prompt()
        time.sleep(0.1)
        asker.finish(prompt)
        self.assertEqual(calls.last("finish")["result"], "timeout")
        time.sleep(0.1)
        n = len(calls.takes)
        time.sleep(0.15)
        self.assertEqual(len(calls.takes), n)                          # 締め切ったら見に行かない

    def test_finish_pc_sends_value(self):
        asker, calls = make()
        prompt = asker.post_prompt()
        prompt.answer(40, "pc")
        asker.finish(prompt)
        self.assertEqual(calls.last("finish"), {"key": prompt.key, "result": "pc", "fatigue": 40})

    def test_no_key(self):
        asker, calls = make()
        calls.function = lambda action, **b: {}
        with self.assertRaises(sl.SlackError):
            asker.post_prompt()


class AskAnywhereTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(sr.config, "SLACK_TIMEOUT_MIN", 1 / 60)   # 1秒
        p.start()
        self.addCleanup(p.stop)

    def test_no_slack(self):
        self.assertEqual(sr.ask_anywhere(None, pc_ask=lambda t=None, **kw: 30), 30)

    def test_pc_first(self):
        asker, calls = make()
        self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: 40), 40)
        self.assertEqual(calls.last("finish")["result"], "pc")

    def test_slack_first_closes_pc_window(self):
        asker, calls = make([None, {"fatigue": 80}])
        closed = threading.Event()

        def pc(timeout_s=None, cancel=None):
            cancel.wait(10)            # PC のウィンドウは答えずに開いたまま。cancel が立ったら閉じる
            closed.set()
            return None

        t = time.monotonic()
        self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=pc), 80)
        self.assertLess(time.monotonic() - t, 1)
        self.assertTrue(closed.is_set())
        self.assertEqual(calls.last("finish")["result"], "slack")

    def test_slack_after_pc_window_closed(self):
        """PC のウィンドウが閉じた（時間切れ）あとでも、スマホで答えれば残る。"""
        asker, _ = make([None] * 10 + [{"fatigue": 60}])
        self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: None), 60)

    def test_skip_on_phone(self):
        asker, _ = make([{"skipped": True}])
        self.assertIsNone(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, cancel=None: cancel.wait(5) and None))

    def test_nobody_answers(self):
        asker, calls = make()
        self.assertIsNone(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: None))
        self.assertEqual(calls.last("finish")["result"], "timeout")

    def test_not_linked_is_quiet(self):
        asker, _ = make(ask_error=sl.SlackError("つないでいない", code="not_linked", quiet=True))
        with self.assertNoLogs("core.logger.self_report", "WARNING"):
            self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: 50), 50)

    def test_slack_down(self):
        asker, _ = make(ask_error=OSError("つながらない"))
        with self.assertLogs("core.logger.self_report", "WARNING"):
            self.assertEqual(sr.ask_anywhere(asker, timeout_s=1, pc_ask=lambda t=None, **kw: 50), 50)


class FromConfigTest(unittest.TestCase):
    def test_unavailable(self):
        with mock.patch.object(sl.config, "SLACK_OFF", True):
            self.assertIsNone(sl.from_config())
            self.assertIn("SLACK=off", sl.unavailable_reason())
        with mock.patch.object(sl.config, "SLACK_OFF", False), mock.patch.object(sl.config, "SYNC_ENABLED", False):
            self.assertIsNone(sl.from_config())


if __name__ == "__main__":
    unittest.main()
