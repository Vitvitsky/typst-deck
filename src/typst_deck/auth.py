"""Одна общая учётная запись для демонстрации в одном процессе."""

import re
import secrets
import time
from collections import deque
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.base import RequestResponseEndpoint

from .config import Settings

COOKIE = "typst_deck_session"
LIFETIME = 12 * 3600
PAGE = re.compile(r"/(?:decks|history|templates|d/[a-zA-Z0-9_-]+)?")
DOWNLOAD = re.compile(r"/api/decks/[a-zA-Z0-9_-]+/deck\.(?:pptx|pdf)")


def install_auth(app: FastAPI, settings: Settings) -> None:
    username = settings.auth_username.strip()
    password = settings.auth_password.get_secret_value()
    local = settings.bind_ip == "127.0.0.1" and (
        not settings.public_base_url
        or urlsplit(settings.public_base_url).hostname in {"127.0.0.1", "localhost"}
    )
    if not username and not password and settings.bind_ip == "127.0.0.1":
        return
    local_demo = local and username == "demo" and password == "demo"
    if not username or (len(password.strip()) < 12 and not local_demo):
        raise RuntimeError(
            "Укажите логин и пароль от 12 символов в TYPST_DECK_AUTH_USERNAME и TYPST_DECK_AUTH_PASSWORD"
        )

    sessions: dict[str, float] = {}
    failures: deque[float] = deque()
    template = (Path(__file__).parent / "static/login.html").read_text(encoding="utf-8")
    secure = settings.public_base_url.startswith("https://")

    def form(message: str = "", status: int = 200) -> HTMLResponse:
        return HTMLResponse(template.replace("<!-- error -->", message), status)

    @app.get("/login", include_in_schema=False)
    async def login_page() -> Response:
        return form()

    @app.post("/login", include_in_schema=False)
    async def login(request: Request) -> Response:
        now = time.monotonic()
        while failures and failures[0] <= now - 60:
            failures.popleft()
        if len(failures) >= 10:
            return form("Слишком много попыток. Попробуйте через минуту.", 429)
        if (
            request.headers.get("content-type", "").split(";")[0]
            != "application/x-www-form-urlencoded"
        ):
            return form("Заполните форму входа.", 400)
        data = await request.form()
        valid_user = secrets.compare_digest(
            str(data.get("username", "")).encode(), username.encode()
        )
        valid_password = secrets.compare_digest(
            str(data.get("password", "")).encode(), password.encode()
        )
        if not (valid_user and valid_password):
            failures.append(now)
            return form("Неверный логин или пароль.", 401)

        target = request.query_params.get("next", "/")
        if not (PAGE.fullmatch(target) or DOWNLOAD.fullmatch(target)):
            target = "/"
        response = RedirectResponse("." + target, 303)
        sessions.pop(request.cookies.get(COOKIE, ""), None)
        while sessions and (
            len(sessions) >= 128 or sessions[next(iter(sessions))] <= now
        ):
            del sessions[next(iter(sessions))]
        token = secrets.token_urlsafe(32)
        sessions[token] = now + LIFETIME
        response.set_cookie(
            COOKIE,
            token,
            max_age=LIFETIME,
            httponly=True,
            secure=secure or request.url.scheme == "https",
            samesite="lax",
        )
        return response

    @app.post("/logout", include_in_schema=False)
    async def logout(request: Request) -> Response:
        sessions.pop(request.cookies.get(COOKIE, ""), None)
        response = RedirectResponse("./login", 303)
        response.delete_cookie(COOKIE)
        return response

    @app.middleware("http")
    async def protect(request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.scope["path"]
        read = request.method in ("GET", "HEAD")
        origin = request.headers.get("origin")
        if (
            not read
            and origin
            and origin
            != f"{'https' if secure else request.url.scheme}://{request.headers.get('host')}"
        ):
            return Response(status_code=403)
        if (
            path != "/login"
            and sessions.get(request.cookies.get(COOKIE, ""), 0) <= time.monotonic()
        ):
            if read and path == "/api/health":
                return JSONResponse({"ok": True})
            if read and (
                PAGE.fullmatch(path)
                or (
                    DOWNLOAD.fullmatch(path)
                    and "text/html" in request.headers.get("accept", "")
                )
            ):
                prefix = "../" * (path.count("/") - 1)
                return RedirectResponse(
                    prefix + "login?next=" + quote(path, safe=""), 303
                )
            return JSONResponse(
                {"error": {"code": "unauthorized", "message": "Войдите в сервис."}}, 401
            )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Frame-Options"] = "DENY"
        return response
