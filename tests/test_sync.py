"""Supabase へ送る仕組みのテスト（Issue #7）。本物の Supabase の代わりに、偽物の送り先を使う。

    python -m unittest discover -s tests
"""

import tempfile
import unittest
from pathlib import Path

from core.storage.db import Database
from core.sync.supabase_sync import SYNC_TABLES, SyncError, sync_once, unsynced_counts

T0 = 1_765_000_000_000
UID = "e25afd75-039a-40af-be56-c944e6f1a4e9"


class FakeRemote:
    """Supabase の代わり。主キー (user_id, id) で upsert し、fail_on のテーブルで1回だけ失敗する。"""

    def __init__(self, uid=UID):
        self.uid = uid
        self.tables = {t: {} for t in SYNC_TABLES}
        self.fail_on: set[str] = set()
        self.calls = 0

    def user_id(self):
        return self.uid

    def upsert(self, table, rows, overwrite):
        self.calls += 1
        if table in self.fail_on:
            self.fail_on.discard(table)
            raise ConnectionError("ネットにつながっていない（テスト用）")
        for r in rows:
            assert "dirty" not in r, "dirty は送らない"
            key = (r["user_id"], r["id"])
            if overwrite or key not in self.tables[table]:
                self.tables[table][key] = dict(r)

    def get_row(self, table, row_id):
        return self.tables[table].get((self.uid, row_id))

    def count(self, table):
        return len(self.tables[table])


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(user_id=UID, path=Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def fill(self, n_keys=25, t=T0):
        sid = self.db.start_session("builtin", start_ms=t)
        self.db.add_key_presses([(t + i * 100, t + i * 100 + 60, "char") for i in range(n_keys)])
        self.db.add_mouse_moves([(t, 1, 2)])
        self.db.add_mouse_click("left", ts_ms=t + 1)
        self.db.add_mouse_scroll(0, -3, ts_ms=t + 2)
        self.db.add_app_switch("Code", ts_ms=t + 3)
        gid = self.db.start_gap("paused", start_ms=t + 5000)
        self.db.add_answered_report(prompt_ms=t, fatigue=50, answer_ms=t + 10)
        return sid, gid

    def test_sends_everything_once_in_batches(self):
        self.fill(n_keys=25)
        remote = FakeRemote()
        sent = sync_once(self.db, remote, batch_size=10)
        self.assertEqual(sent["key_presses"], 25)
        self.assertEqual(remote.count("key_presses"), 25)
        for t in ("sessions", "gaps", "self_reports", "mouse_clicks", "mouse_scrolls", "app_switches"):
            self.assertEqual(remote.count(t), 1, t)
        self.assertNotIn("mouse_moves", remote.tables)            # mouse_moves は送らない
        self.assertEqual(sum(unsynced_counts(self.db).values()), 0)
        # もう一度送っても何も送らない
        self.assertEqual(sum(sync_once(self.db, remote, batch_size=10).values()), 0)

    def test_offline_then_retry_has_no_gaps_or_duplicates(self):
        self.fill(n_keys=25)
        remote = FakeRemote()
        remote.fail_on = {"key_presses"}
        with self.assertRaises(ConnectionError):
            sync_once(self.db, remote, batch_size=10)
        self.assertEqual(remote.count("key_presses"), 0)
        self.assertEqual(self.db.unsynced_count("key_presses"), 25)   # 送れなかった分は印がつかない
        # 記録は続いている
        self.db.add_key_presses([(T0 + 99_000, T0 + 99_050, "backspace")])
        sync_once(self.db, remote, batch_size=10)
        self.assertEqual(remote.count("key_presses"), self.db.count("key_presses"))   # 行数が一致

    def test_upload_succeeded_but_mark_lost_is_safe(self):
        """送れたのに印をつける前に落ちた → 次の回に送り直しても行は増えない。"""
        self.fill(n_keys=5)
        remote = FakeRemote()
        sync_once(self.db, remote)
        self.db._conn.execute("UPDATE sync_state SET last_synced_id = 0")
        self.db._conn.execute("UPDATE sessions SET dirty = 1")
        sync_once(self.db, remote)
        self.assertEqual(remote.count("key_presses"), 5)
        self.assertEqual(remote.count("sessions"), 1)

    def test_updates_of_mutable_rows_are_sent(self):
        sid, gid = self.fill(n_keys=1)
        remote = FakeRemote()
        sync_once(self.db, remote)
        self.assertIsNone(remote.tables["gaps"][(UID, gid)]["end_ms"])
        self.db.end_gap(gid, end_ms=T0 + 9000)
        self.db.end_session(sid, end_ms=T0 + 10_000)
        self.assertEqual(self.db.unsynced_count("gaps"), 1)
        sync_once(self.db, remote)
        self.assertEqual(remote.tables["gaps"][(UID, gid)]["end_ms"], T0 + 9000)
        self.assertEqual(remote.tables["sessions"][(UID, sid)]["end_ms"], T0 + 10_000)

    def test_change_while_sending_stays_dirty(self):
        """送っている最中に gaps の end_ms が入ったら、印はつけずに次の回に送る。"""
        _, gid = self.fill(n_keys=1)
        remote = FakeRemote()
        real_upsert = remote.upsert

        def upsert_then_change(table, rows, overwrite):
            real_upsert(table, rows, overwrite)
            if table == "gaps":
                self.db.end_gap(gid, end_ms=T0 + 7000)

        remote.upsert = upsert_then_change
        sync_once(self.db, remote)
        self.assertEqual(self.db.unsynced_count("gaps"), 1)
        remote.upsert = real_upsert
        sync_once(self.db, remote)
        self.assertEqual(remote.tables["gaps"][(UID, gid)]["end_ms"], T0 + 7000)
        self.assertEqual(self.db.unsynced_count("gaps"), 0)

    def test_wrong_user_is_refused(self):
        self.fill(n_keys=1)
        with self.assertRaises(SyncError):
            sync_once(self.db, FakeRemote(uid="00000000-0000-0000-0000-000000000000"))

    def test_restarted_numbering_is_detected(self):
        """data/ を消してやり直すと番号が1から振り直しになる → 気づいて止める。"""
        self.fill(n_keys=3)
        remote = FakeRemote()
        sync_once(self.db, remote)
        before = {t: dict(rows) for t, rows in remote.tables.items()}
        self.db.close()
        (Path(self.tmp.name) / "t.db").unlink()
        self.db = Database(user_id=UID, path=Path(self.tmp.name) / "t.db")
        self.fill(n_keys=3, t=T0 + 86_400_000)                 # 次の日の記録。番号はまた1から
        with self.assertRaises(SyncError):
            sync_once(self.db, remote)
        self.assertEqual(remote.tables, before)                 # 前の記録は上書きされていない


if __name__ == "__main__":
    unittest.main()
