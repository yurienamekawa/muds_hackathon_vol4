"""FastAPI（Issue #12）。docs/api.md の約束どおりにデータを返し、panel/web を /ui/ で配信する。

- 127.0.0.1（このパソコンの中）だけで待ち受ける。外のパソコンからはつながらない
- 中身は core/api/service.py。ここは URL と関数をつなぐだけ
- 1分ごとに #8 → #10 → #11 の計算を回す（start_pipeline）

ふつうは python -m core.main（記録）の中で一緒に起動する。
画面だけ作りたいときは、API だけ起動できる（記録はしない）:
    python -m core.api.server
    DB_PATH=data/dummy.db USER_ID=dummy python -m core.api.server    ダミーデータで
→ http://127.0.0.1:8765/status 、画面は http://127.0.0.1:8765/ui/
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from core import config
from core.api.service import ApiError, Service, run_pipeline
from core.storage.db import Database

log = logging.getLogger(__name__)

HOST = "127.0.0.1"
PORT = 8765
WEB_DIR = config.ROOT_DIR / "panel" / "web"     # .app のときは .app の中（#41）
PIPELINE_INTERVAL_S = 60


class NoCacheStaticFiles(StaticFiles):
    """パネルの画面（/ui）を毎回読み直させる。

    メニューバーのパネル（WKWebView）は、一度読んだ JS・CSS を覚えて使い回すことがあり、
    ブランチを切り替えたり pull したりしても、パネルだけ古い画面のままになる。
    ブラウザで見ると新しいのにパネルだと古い、を防ぐ（ファイルは小さく、自分の Mac の中なので毎回読んでも軽い）。
    """

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-store"
        return response


def create_app(db: Database) -> FastAPI:
    svc = Service(db)
    app = FastAPI(title="fatigue-log", docs_url="/docs", redoc_url=None)

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, e: ApiError):
        return JSONResponse(status_code=e.status, content={"error": {"code": e.code, "message": e.message}})

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, e: Exception):
        log.exception("API でエラー")
        return JSONResponse(status_code=500, content={"error": {"code": "internal", "message": str(e)}})

    @app.get("/status")
    def status():
        return svc.status()

    @app.get("/history")
    def history(from_ms: int | None = None, to_ms: int | None = None):
        return svc.history(from_ms, to_ms)

    @app.get("/metrics")
    def metrics():
        return svc.metrics()

    @app.get("/detail")
    def detail():
        return svc.detail()

    @app.get("/breaks")
    def breaks(from_ms: int | None = None, to_ms: int | None = None):
        return svc.breaks(from_ms, to_ms)

    @app.get("/suggestion")
    def suggestion():
        return svc.suggestion()

    @app.post("/suggestion/try")
    def suggestion_try(body: dict = Body(default={})):
        return svc.try_suggestion(body)

    @app.post("/assignments/open")
    def assignments_open(body: dict = Body(default={})):
        return svc.open_assignment(body)

    @app.get("/self-report/streak")
    def report_streak():
        return svc.report_streak()

    @app.post("/self-report")
    def self_report(body: dict = Body(...)):
        return svc.self_report(body)

    # スマホ（Slack）につなぐ（docs/slack.md）。メニューバーの「スマホ（Slack）につなぐ…」から呼ぶ
    def _slack():
        from core.notify import slack

        asker = slack.from_config()
        if asker is None:
            raise ApiError(409, "slack_unavailable", slack.unavailable_reason() or "Slack は使えません")
        return slack, asker

    def _slack_call(fn):
        slack, asker = _slack()
        try:
            return fn(asker)
        except slack.SlackError as e:
            raise ApiError(400, e.code or "slack_error", str(e))
        except Exception as e:
            raise ApiError(502, "slack_error", f"Supabase につながりませんでした（{e}）")

    @app.get("/slack/status")
    def slack_status():
        return _slack_call(lambda a: a.status())

    @app.post("/slack/link")
    def slack_link(body: dict = Body(...)):
        return _slack_call(lambda a: (a.link(str(body.get("slack_user_id", ""))), {"ok": True})[1])

    @app.post("/slack/unlink")
    def slack_unlink():
        return _slack_call(lambda a: (a.unlink(), {"ok": True})[1])

    @app.get("/logs/recent")
    def logs_recent(limit: int = 50):
        return svc.recent_logs(limit)

    @app.post("/recording/pause")
    def pause():
        return svc.pause()

    @app.post("/recording/resume")
    def resume():
        return svc.resume()

    @app.get("/")
    def root():
        return RedirectResponse("/ui/")

    if WEB_DIR.exists():
        app.mount("/ui", NoCacheStaticFiles(directory=WEB_DIR, html=True), name="ui")
    return app


class ApiServer:
    """API と1分ごとの計算を、別のスレッドで動かす（core.main から使う）。"""

    def __init__(self, db: Database, host: str = HOST, port: int = PORT) -> None:
        import uvicorn

        self.db = db
        self._server = uvicorn.Server(uvicorn.Config(create_app(db), host=host, port=port, log_level="warning"))
        self._server.install_signal_handlers = lambda: None   # Ctrl+C は core.main が受け取る
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for name, target in (("api", self._server.run), ("pipeline", self._pipeline_loop)):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        log.info("API: http://%s:%d/status  画面: http://%s:%d/ui/", HOST, PORT, HOST, PORT)

    def _pipeline_loop(self) -> None:
        while True:
            try:
                run_pipeline(self.db)
            except Exception:
                log.exception("1分ごとの計算でエラー（次の回にもう一度）")
            if self._stop.wait(PIPELINE_INTERVAL_S):
                return

    def stop(self) -> None:
        self._stop.set()
        self._server.should_exit = True
        for t in self._threads:
            t.join(timeout=5)


def main() -> None:
    import uvicorn

    from core.sync.auth import resolve_user_id

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    db = Database(user_id=resolve_user_id(), path=config.DB_PATH)
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            try:
                run_pipeline(db)
            except Exception:
                log.exception("1分ごとの計算でエラー")
            stop.wait(PIPELINE_INTERVAL_S)

    threading.Thread(target=loop, daemon=True).start()
    print(f"API: http://{HOST}:{PORT}/status   画面: http://{HOST}:{PORT}/ui/   止める: Ctrl+C")
    try:
        uvicorn.run(create_app(db), host=HOST, port=PORT, log_level="warning")
    finally:
        stop.set()
        db.close()


if __name__ == "__main__":
    main()
