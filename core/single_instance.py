"""同じものを2つ同時に起動しないための印（ロック）。

記録（python -m core.main）を2つ起動すると、同じキーが2回記録され、2つ目の API は 8765 番で起動できない。
data/<名前>.lock をロックして、もう誰かがロックしていたら起動しない。
プログラムが終わる（落ちる・止められる）と、ロックは Mac が自動で外す。
"""

from __future__ import annotations

import os
from pathlib import Path

from core import config

_held: dict[str, object] = {}     # 持っているロックのファイル（閉じるとロックが外れるので、終わるまで持っておく）


def lock_path(name: str) -> Path:
    return config.DATA_DIR / f"{name}.lock"


def acquire(name: str) -> bool:
    """ロックが取れたら True。もうほかのプログラムが持っていたら False。"""
    import fcntl

    if name in _held:
        return True
    path = lock_path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    f.seek(0)
    f.truncate()
    f.write(str(os.getpid()))
    f.flush()
    _held[name] = f
    return True


def holder_pid(name: str) -> int | None:
    """ロックを持っているプログラムの番号（わかれば）。"""
    try:
        return int(lock_path(name).read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def release(name: str) -> None:
    f = _held.pop(name, None)
    if f is not None:
        f.close()
