from __future__ import annotations
import asyncio
from contextlib import asynccontextmanager
import secrets
from pathlib import Path
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.encoders import jsonable_encoder
from tsa.store import JsonStore
from tsa.config import get_settings
from tsa.routes import auth, states, conferences, events, event_ops, admin, signups, organizations, documents, email_rules, chat, modules, membership, rubric_score
from tsa.services.email_scheduler import email_scheduler_loop

BOOT_ID = secrets.token_hex(8)

def create_app(data_dir: str | Path | None = None, seed: bool = True) -> FastAPI:
    import logging
    store = JsonStore(data_dir or get_settings().data_dir)
    logging.getLogger("uvicorn.error").info("TSA_DATA_DIR=%s", store.data_dir)
    if seed:
        store.seed_if_empty()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(email_scheduler_loop(store, interval_seconds=60))
        try:
            yield
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    app = FastAPI(title="TSA Student Competition & Interview Platform", lifespan=lifespan)
    app.state.store = store

    @app.middleware("http")
    async def disable_webui_cache(request: Request, call_next):
        """Ensure browsers fetch fresh WebUI JS/CSS/HTML after updates."""
        import logging, time
        t0 = time.monotonic()
        response = await call_next(request)
        path = request.url.path or ""
        if path.startswith("/api/"):
            ms = int((time.monotonic() - t0) * 1000)
            logging.getLogger("uvicorn.error").info(
                "API %s %s -> %s (%dms)", request.method, path, response.status_code, ms
            )
        elif not path.startswith("/img/"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        details = jsonable_encoder(exc.errors(), custom_encoder={Exception: lambda e: str(e)})
        msg = details[0].get("msg", "Invalid request payload") if details else "Invalid request payload"
        return JSONResponse(status_code=400, content={"error": msg, "details": details})

    @app.get("/api/health")
    async def health_check():
        return {"ok": True, "bootId": BOOT_ID}

    app.include_router(auth.router)
    app.include_router(states.router)
    app.include_router(conferences.router)
    app.include_router(signups.router)
    app.include_router(event_ops.router)
    app.include_router(events.router)
    app.include_router(admin.router)
    app.include_router(admin.public_router)
    app.include_router(organizations.router)
    app.include_router(documents.router)
    app.include_router(documents.portal_router)
    app.include_router(email_rules.router)
    app.include_router(chat.router)
    app.include_router(chat.admin_router)
    app.include_router(modules.router)
    app.include_router(membership.chapters_router)
    app.include_router(membership.members_router)
    app.include_router(membership.registrations_router)
    app.include_router(rubric_score.router)

    webui_dir = Path(__file__).resolve().parents[2] / "webui"
    if (webui_dir / "js").is_dir():
        app.mount("/js", StaticFiles(directory=str(webui_dir / "js")), name="js")
    if (webui_dir / "img").is_dir():
        app.mount("/img", StaticFiles(directory=str(webui_dir / "img")), name="img")

    @app.get("/styles.css")
    async def styles():
        if (webui_dir / "styles.css").exists():
            return FileResponse(webui_dir / "styles.css")
        raise HTTPException(status_code=404, detail="Stylesheet not found")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        if (webui_dir / "index.html").exists():
            return FileResponse(webui_dir / "index.html")
        return JSONResponse({"ok": True})

    return app
