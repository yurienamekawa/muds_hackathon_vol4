"""テスト全体の設定。"""

import pytest

from core import config


@pytest.fixture(autouse=True)
def _no_team_baseline(monkeypatch):
    """テストは「自分の基準だけ」を前提にする（チームの基準を試すテストは、その中で入れ直す）。"""
    monkeypatch.setattr(config, "TEAM_BASELINE", None)
