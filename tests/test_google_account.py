"""クラスルームとカレンダーを別々の Google アカウントでつなぐ（Issue #62）。"""

import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import classroom, config, google_account, schedule


def id_token(email: str) -> str:
    """Google の id_token と同じ形（header.payload.署名）。署名は確かめないので何でもよい。"""
    def part(d: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{part({'alg': 'RS256', 'typ': 'JWT'})}.{part({'email': email, 'sub': '1'})}.c2ln"


def creds(email: str | None, token: str = "x"):
    return mock.Mock(to_json=lambda: json.dumps({"token": token}), id_token=id_token(email) if email else None)


class GoogleAccountTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.d = Path(self.tmp.name)
        (d / "credentials.json").write_text("{}")
        self.patches = [mock.patch.object(config, k, d / v) for k, v in {
            "CLASSROOM_CREDENTIALS_PATH": "credentials.json",
            "GOOGLE_TOKEN_PATH": "google_token.json",
            "GOOGLE_CALENDAR_TOKEN_PATH": "google_calendar_token.json",
            "GOOGLE_ACCOUNTS_PATH": "google_accounts.json",
            "CLASSROOM_CACHE_PATH": "classroom_cache.json",
            "CALENDAR_CACHE_PATH": "calendar_cache.json",
        }.items()]
        for p in self.patches:
            p.start()
        self.flows = []

    def tearDown(self):
        classroom._last_try_ms = None
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def login_as(self, module, email: str | None):
        """ブラウザのログインの代わり。どの権限・どの prompt で頼んだかを self.flows に残す。"""
        def from_file(path, scopes):
            flow = mock.Mock()

            def run(port, prompt):
                self.flows.append({"scopes": scopes, "prompt": prompt})
                return creds(email)
            flow.run_local_server = run
            return flow
        fake = mock.Mock(InstalledAppFlow=mock.Mock(from_client_secrets_file=from_file))
        with mock.patch.dict(sys.modules, {"google_auth_oauthlib.flow": fake}):
            return module.login()

    def test_two_accounts_are_kept_separately(self):
        self.assertEqual(self.login_as(classroom, "s123@example.ac.jp"), "s123@example.ac.jp")
        self.assertEqual(self.login_as(schedule, "me@gmail.com"), "me@gmail.com")
        self.assertEqual(classroom.account_email(), "s123@example.ac.jp")
        self.assertEqual(schedule.account_email(), "me@gmail.com")
        self.assertEqual(google_account.status_label("classroom"), "クラスルーム：s123@example.ac.jp")
        self.assertEqual(google_account.status_label("calendar"), "カレンダー：me@gmail.com")
        self.assertTrue((self.d / "google_token.json").exists())
        self.assertTrue((self.d / "google_calendar_token.json").exists())

    def test_login_always_asks_which_account(self):
        self.login_as(classroom, "a@example.ac.jp")
        self.login_as(schedule, "b@gmail.com")
        for f in self.flows:
            self.assertIn("select_account", f["prompt"].split())
            self.assertIn("https://www.googleapis.com/auth/userinfo.email", f["scopes"])
        self.assertIn(classroom.SCOPES[0], self.flows[0]["scopes"])
        self.assertIn(schedule.GOOGLE_SCOPES[0], self.flows[1]["scopes"])
        self.assertNotIn(schedule.GOOGLE_SCOPES[0], self.flows[0]["scopes"])   # クラスルームにはカレンダーの権限を頼まない

    def test_logout_one_keeps_the_other(self):
        self.login_as(classroom, "s123@example.ac.jp")
        self.login_as(schedule, "me@gmail.com")
        (self.d / "classroom_cache.json").write_text("{}")
        (self.d / "calendar_cache.json").write_text("{}")
        classroom.logout()
        self.assertFalse(classroom.logged_in())
        self.assertIsNone(classroom.account_email())
        self.assertFalse((self.d / "classroom_cache.json").exists())   # 前のアカウントの課題を出し続けない
        self.assertEqual(google_account.status_label("classroom"), "クラスルーム：つないでいません")
        # カレンダーはそのまま
        self.assertTrue(schedule.google_logged_in())
        self.assertEqual(schedule.account_email(), "me@gmail.com")
        self.assertTrue((self.d / "calendar_cache.json").exists())
        schedule.logout()
        self.assertFalse(schedule.google_logged_in())
        classroom.logout()   # 2回目でもエラーにしない

    def test_only_one_connected_still_works(self):
        self.login_as(schedule, "me@gmail.com")
        with mock.patch.dict("os.environ", {"CALENDAR": "", "CLASSROOM": ""}):
            self.assertEqual(schedule.source(), "google")
            self.assertEqual(classroom.source(), "api")
            self.assertFalse(classroom.refresh_if_stale(0))          # クラスルームはつないでいないので取らないだけ
            self.assertEqual(classroom.load_assignments(0), [])

    def test_switching_account_drops_old_cache(self):
        self.login_as(classroom, "old@example.ac.jp")
        (self.d / "classroom_cache.json").write_text("{}")
        self.login_as(classroom, "old@example.ac.jp")
        self.assertTrue((self.d / "classroom_cache.json").exists())    # 同じアカウントならそのまま
        self.login_as(classroom, "new@example.ac.jp")
        self.assertFalse((self.d / "classroom_cache.json").exists())
        self.assertEqual(classroom.account_email(), "new@example.ac.jp")

    def test_old_token_without_email(self):
        (self.d / "google_token.json").write_text("{}")   # #62 より前にログインしたトークン
        self.assertTrue(classroom.logged_in())
        self.assertIsNone(classroom.account_email())
        self.assertIn("ログインし直す", google_account.status_label("classroom"))

    def test_email_from_credentials(self):
        self.assertEqual(google_account.email_from_credentials(creds("x@y.jp")), "x@y.jp")
        self.assertIsNone(google_account.email_from_credentials(creds(None)))
        self.assertIsNone(google_account.email_from_credentials(mock.Mock(id_token="こわれた")))

    def test_email_is_not_logged(self):
        with self.assertNoLogs(level="DEBUG"):
            self.login_as(classroom, "s123@example.ac.jp")
            classroom.logout()


if __name__ == "__main__":
    unittest.main()
