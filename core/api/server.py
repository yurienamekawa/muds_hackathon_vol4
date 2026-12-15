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
import socket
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
WEB_DIR = Path(__file__).resolve().parents[2] / "panel" / "web"
PIPELINE_INTERVAL_S = 60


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

    @app.get("/suggestion")
    def suggestion():
        return svc.suggestion()

    @app.post("/suggestion/try")
    def suggestion_try(body: dict = Body(default={})):
        return svc.try_suggestion(body)

    @app.post("/self-report")
    def self_report(body: dict = Body(...)):
        return svc.self_report(body)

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
        app.mount("/ui", StaticFiles(directory=WEB_DIR, html=True), name="ui")
    return app


class ApiServer:
    """API と1分ごとの計算を、別のスレッドで動かす（core.main から使う）。"""

    def __init__(self, db: Database, host: str = HOST, port: int = PORT) -> None:
        import uvicorn

        self.db = db
        self.host = host
        self.port = port
        self._server = uvicorn.Server(uvicorn.Config(create_app(db), host=host, port=port, log_level="warning"))
        self._server.install_signal_handlers = lambda: None   # Ctrl+C は core.main が受け取る
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._api_socket: socket.socket | None = None

    def start(self) -> None:
        api_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            api_socket.bind((self.host, self.port))
            api_socket.listen(socket.SOMAXCONN)
        except OSError:
            api_socket.close()
            log.info("API のポート %s:%d は使用中のため、このプロセスでは API を起動しません", self.host, self.port)
        else:
            self._api_socket = api_socket
            t = threading.Thread(target=self._server.run, kwargs={"sockets": [api_socket]}, name="api", daemon=True)
            t.start()
            self._threads.append(t)
            log.info("API: http://%s:%d/status  画面: http://%s:%d/ui/", self.host, self.port, self.host, self.port)

        for name, target in (("pipeline", self._pipeline_loop),):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)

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
