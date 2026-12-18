""".app まわり（Issue #41）のテスト。Mac でなくても動く部分だけ。

    python -m unittest tests.test_app
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import config  # noqa: E402


class TempDataDir(unittest.TestCase):
    """データの置き場所を一時フォルダにする。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.patches = [
            mock.patch.object(config, "DATA_DIR", d),
            mock.patch.object(config, "SETTINGS_PATH", d / "settings.json"),
            mock.patch.object(config, "LOCAL_USER_ID_PATH", d / "local_user_id"),
        ]
        for p in self.patches:
            p.start()
        self.dir = d

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()


class RoleCmdTest(unittest.TestCase):
    def test_python(self):
        from app.launch import role_cmd

        with mock.patch.object(config, "FROZEN", False):
            self.assertEqual(role_cmd("self-report"), [sys.executable, "-m", "panel.self_report_window"])
            self.assertEqual(role_cmd("core", "run"), [sys.executable, "-m", "core.main", "run"])

    def test_frozen(self):
        from app.launch import role_cmd

        with mock.patch.object(config, "FROZEN", True), mock.patch.object(sys, "executable", "/A.app/Contents/MacOS/a"):
            self.assertEqual(role_cmd("core", "run"), ["/A.app/Contents/MacOS/a", "--role", "core", "run"])

    def test_every_role_has_main(self):
        import importlib
        from app.launch import ROLES

        for role, (module, func) in ROLES.items():
            if module == "menubar.app":
                continue           # rumps は Mac だけ
            self.assertTrue(callable(getattr(importlib.import_module(module), func)), role)

    def test_run_role_passes_args(self):
        from app import launch

        seen = {}

        def fake_main():
            seen["argv"] = list(sys.argv)
            return 3

        fake = mock.Mock(main=fake_main)
        with mock.patch.dict(launch.ROLES, {"x": ("fake_mod", "main")}), \
                mock.patch("importlib.import_module", return_value=fake), mock.patch.object(sys, "argv", ["prog"]):
            self.assertEqual(launch.run_role("x", ["run", "--y"]), 3)
        self.assertEqual(seen["argv"][1:], ["run", "--y"])


class AppMainTest(unittest.TestCase):
    def test_dispatch_role_and_strip_psn(self):
        import app_main

        with mock.patch.object(sys, "argv", ["app", "-psn_0_123", "--role", "core", "status"]), \
                mock.patch("app.launch.run_role", return_value=0) as run_role:
            self.assertEqual(app_main.main(), 0)
        run_role.assert_called_once_with("core", ["status"])

    def test_no_args_runs_launcher(self):
        import app_main

        with mock.patch.object(sys, "argv", ["app"]), mock.patch("app.launcher.run", return_value=0) as run:
            app_main.main()
        run.assert_called_once()


class SingleInstanceTest(TempDataDir):
    def test_second_process_cannot_lock(self):
        from core import single_instance

        self.assertTrue(single_instance.acquire("t"))
        self.assertTrue(single_instance.acquire("t"))           # 同じプログラムからなら何度でも
        code = (
            "import sys; from pathlib import Path; from core import config;"
            f"config.DATA_DIR = Path({str(self.dir)!r});"
            "from core import single_instance as s; sys.exit(0 if s.acquire('t') else 7)"
        )
        res = subprocess.run([sys.executable, "-c", code], cwd=ROOT)
        self.assertEqual(res.returncode, 7)                      # ほかのプログラムからは取れない
        self.assertEqual(single_instance.holder_pid("t"), __import__("os").getpid())
        single_instance.release("t")
        res = subprocess.run([sys.executable, "-c", code], cwd=ROOT)
        self.assertEqual(res.returncode, 0)                      # 外したら取れる


class SettingsTest(TempDataDir):
    def test_save_merges(self):
        config.save_settings({"consent_ms": 1})
        config.save_settings({"sync": False})
        self.assertEqual(config.load_settings(), {"consent_ms": 1, "sync": False})

    def test_broken_file_is_empty(self):
        config.SETTINGS_PATH.write_text("{", encoding="utf-8")
        self.assertEqual(config.load_settings(), {})


class LocalUserIdTest(TempDataDir):
    def test_sync_off_uses_local_id_without_network(self):
        from core.sync import auth

        with mock.patch.object(config, "USER_ID", ""), mock.patch.object(config, "SYNC_ENABLED", False), \
                mock.patch.object(auth, "saved_user_id", return_value=None), \
                mock.patch.object(auth, "create_client", side_effect=AssertionError("ネットを使った")):
            uid = auth.resolve_user_id()
            self.assertTrue(uid.startswith("local-"))
            self.assertEqual(auth.resolve_user_id(), uid)        # 2回目も同じ ID


class SyncerOffTest(unittest.TestCase):
    def test_does_not_start(self):
        from core.sync.supabase_sync import Syncer

        db = mock.Mock(user_id="00000000-0000-0000-0000-000000000000")
        with mock.patch.object(config, "SYNC_ENABLED", False):
            s = Syncer(db)
            s.start()
        self.assertIsNone(getattr(s, "_thread", None))


def _jwt(role: str) -> str:
    def b(d):
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{b({'alg': 'HS256'})}.{b({'role': role})}.sig"


class MakeAppEnvTest(unittest.TestCase):
    def test_key_problem(self):
        sys.path.insert(0, str(ROOT / "packaging"))
        from make_app_env import key_problem

        self.assertIsNone(key_problem("sb_publishable_abc"))
        self.assertIsNone(key_problem(_jwt("anon")))
        self.assertIsNotNone(key_problem("sb_secret_abc"))
        self.assertIsNotNone(key_problem(_jwt("service_role")))
        self.assertIsNotNone(key_problem(""))
        self.assertIsNotNone(key_problem("nonsense"))


class ConsentTest(TempDataDir):
    def test_agree_and_choose_not_to_send(self):
        from app import launcher

        answers = iter(["同意して始める", "送らない"])
        with mock.patch.object(launcher, "dialog", side_effect=lambda *a, **k: next(answers)), \
                mock.patch.object(launcher, "set_login_item") as login:
            self.assertTrue(launcher.ensure_consent())
        s = config.load_settings()
        self.assertFalse(s["sync"])
        self.assertIn("consent_ms", s)
        login.assert_called_once_with(True)
        with mock.patch.object(launcher, "dialog", side_effect=AssertionError("2回目は聞かない")):
            self.assertTrue(launcher.ensure_consent())

    def test_decline(self):
        from app import launcher

        with mock.patch.object(launcher, "dialog", return_value=None):
            self.assertFalse(launcher.ensure_consent())
        self.assertEqual(config.load_settings(), {})

    def test_trial_saves_nothing(self):
        """#53 体験モード：何も保存しない（次に開いたときもまた選べる）。送る／送らないも聞かない。"""
        from app import launcher

        calls = []

        def answer(text, buttons, default, cancel=None):
            calls.append(buttons)
            return launcher.TRIAL

        with mock.patch.object(launcher, "dialog", side_effect=answer), \
                mock.patch.object(launcher, "set_login_item") as login:
            self.assertEqual(launcher.ensure_consent(allow_trial=True), "trial")
            self.assertEqual(launcher.ensure_consent(allow_trial=True), "trial")
        self.assertEqual(config.load_settings(), {})
        self.assertEqual(len(calls), 2)                       # 2回とも聞く。SYNC_TEXT は出さない
        self.assertIn(launcher.TRIAL, calls[0])
        login.assert_not_called()

    def test_start_from_trial_does_not_offer_trial_again(self):
        """体験モードの「記録を始める…」からは、同意の画面に体験モードのボタンを出さない。"""
        from app import launcher

        seen = []

        def answer(text, buttons, default, cancel=None):
            seen.append(buttons)
            return launcher.START if launcher.START in buttons else "送らない"

        with mock.patch.object(launcher, "dialog", side_effect=answer), mock.patch.object(launcher, "set_login_item"):
            self.assertEqual(launcher.ensure_consent(), "start")
        self.assertNotIn(launcher.TRIAL, seen[0])
        self.assertIn("consent_ms", config.load_settings())

    def test_input_monitoring_url_by_macos(self):
        """macOS 13 からは新しい設定画面のアドレス、それより前は古いアドレス。"""
        from app import launcher

        with mock.patch("platform.mac_ver", return_value=("26.6.2", ("", "", ""), "")):
            self.assertEqual(launcher.input_monitoring_url(), launcher.INPUT_MONITORING_URL)
        with mock.patch("platform.mac_ver", return_value=("12.7", ("", "", ""), "")):
            self.assertEqual(launcher.input_monitoring_url(), launcher.INPUT_MONITORING_URL_OLD)

    def test_dialog_parses_button(self):
        from app import launcher

        out = subprocess.CompletedProcess([], 0, stdout="button returned:送る\n", stderr="")
        with mock.patch("subprocess.run", return_value=out) as run:
            self.assertEqual(launcher.dialog('a"b', ["送らない", "送る"], "送る"), "送る")
        self.assertIn('\\"', run.call_args[0][0][2])            # " はエスケープされる
        with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 1, "", "")):
            self.assertIsNone(launcher.dialog("a", ["x"], "x", cancel="x"))


if __name__ == "__main__":
    unittest.main()


class PermissionWaitTest(unittest.TestCase):
    def test_waits_until_granted(self):
        from app import launcher

        answers = iter([False, False, True])
        t = [0.0]
        with mock.patch.object(launcher, "permission_granted", side_effect=lambda: next(answers)):
            ok = launcher.wait_for_permission(timeout_s=60, poll_s=2,
                                              sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        self.assertTrue(ok)
        self.assertEqual(t[0], 4)

    def test_gives_up(self):
        from app import launcher

        t = [0.0]
        with mock.patch.object(launcher, "permission_granted", return_value=False):
            ok = launcher.wait_for_permission(timeout_s=10, poll_s=2,
                                              sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0])
        self.assertFalse(ok)

    def test_flow_opens_settings_then_continues(self):
        from app import launcher
        import core.logger.input_tap as tap

        with mock.patch.object(tap, "has_input_monitoring_permission", return_value=False), \
                mock.patch.object(launcher, "dialog", return_value="設定を開く"), \
                mock.patch("subprocess.run") as run, \
                mock.patch.object(launcher, "wait_for_permission", return_value=True):
            self.assertTrue(launcher.ensure_permission())
        self.assertIn(launcher.input_monitoring_url(), run.call_args[0][0])

    def test_later_quits(self):
        from app import launcher
        import core.logger.input_tap as tap

        with mock.patch.object(tap, "has_input_monitoring_permission", return_value=False), \
                mock.patch.object(launcher, "dialog", return_value="あとで"), \
                mock.patch.object(launcher, "wait_for_permission", side_effect=AssertionError("待たない")):
            self.assertFalse(launcher.ensure_permission())

    def test_check_permission_role(self):
        from app.launch import role_cmd

        with mock.patch.object(config, "FROZEN", False):
            self.assertEqual(role_cmd("check-permission"), [sys.executable, "-m", "app.permission"])
