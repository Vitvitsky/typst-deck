from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import SecretStr

from typst_deck import auth
from typst_deck.app import create_app
from typst_deck.config import Settings

LOGIN = {"username": "demo", "password": "пример-для-теста"}


@pytest.fixture
async def protected(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    settings.auth_username = LOGIN["username"]
    settings.auth_password = SecretStr(LOGIN["password"])
    app = create_app(settings, llm=None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://t"
    ) as client:
        yield client


async def test_guest(protected: httpx.AsyncClient) -> None:
    assert (await protected.get("/api/health")).json() == {"ok": True}
    for path in ("/", "/history", "/templates", "/decks", "/d/abc"):
        r = await protected.get(path, follow_redirects=True)
        assert r.url.path == "/login" and r.url.params["next"] == path
        assert 'type="password"' in r.text
    for path in (
        "/docs",
        "/openapi.json",
        "/static/index.html",
        "/api/decks",
        "/api/decks/abc/deck.pdf",
        "/api/decks/abc/deck.pptx",
        "/api/templates",
        "/api/history",
    ):
        assert (await protected.get(path)).status_code == 401
    assert (await protected.post("/api/agent/create_deck", json={})).status_code == 401


async def test_session(protected: httpx.AsyncClient) -> None:
    r = await protected.post("/login?next=/d/abc", data=LOGIN, follow_redirects=True)
    assert r.url.path == "/d/abc" and 'id="sidebar"' in r.text
    cookie = r.history[0].headers["set-cookie"]
    assert all(v in cookie for v in ("HttpOnly", "SameSite=lax", "Secure"))
    token = protected.cookies[auth.COOKIE]
    assert (await protected.get("/api/decks")).status_code == 200
    assert (await protected.get("/api/health")).json()["auth"] is True
    assert r.headers["cache-control"] == "no-store"
    assert (await protected.post("/logout")).status_code == 303
    protected.cookies.set(auth.COOKIE, token)
    assert (await protected.get("/api/decks")).status_code == 401


async def test_expiry(
    protected: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(auth, "LIFETIME", -1)
    r = await protected.post("/login", data=LOGIN)
    protected.cookies.set(
        auth.COOKIE, r.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1]
    )
    assert (await protected.get("/api/decks")).status_code == 401


async def test_login_limits(protected: httpx.AsyncClient) -> None:
    assert (
        await protected.post("/login", data=LOGIN, headers={"Origin": "https://other"})
    ).status_code == 403
    for _ in range(10):
        r = await protected.post("/login", data={**LOGIN, "password": "bad"})
        assert r.status_code == 401 and "Неверный" in r.text
    assert (await protected.post("/login", data=LOGIN)).status_code == 429


async def test_redirect(protected: httpx.AsyncClient) -> None:
    r = await protected.post("/login?next=//other.example", data=LOGIN)
    assert r.headers["location"] == "./"


@pytest.mark.parametrize(
    "values",
    [
        {"auth_username": "demo"},
        {"auth_password": SecretStr("long password")},
        {"bind_ip": "0.0.0.0"},
        {
            "bind_ip": "192.0.2.10",
            "public_base_url": "http://localhost",
            "auth_username": "demo",
            "auth_password": SecretStr("demo"),
        },
        {
            "public_base_url": "https://demo.example.org",
            "auth_username": "demo",
            "auth_password": SecretStr("demo"),
        },
        {
            "public_base_url": "http://127.0.0.1",
            "auth_username": "other",
            "auth_password": SecretStr("demo"),
        },
        {"auth_username": "demo", "auth_password": SecretStr("short")},
    ],
)
def test_bad_settings(settings: Settings, values: dict[str, object]) -> None:
    with pytest.raises(RuntimeError, match="AUTH_PASSWORD"):
        create_app(settings.model_copy(update=values), llm=None)


async def test_local_demo(settings: Settings) -> None:
    settings.public_base_url = "http://127.0.0.1:8091"
    settings.auth_username = "demo"
    settings.auth_password = SecretStr("demo")
    app = create_app(settings, llm=None)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=settings.public_base_url
    ) as client:
        assert (await client.get("/api/decks")).status_code == 401
        result = await client.post(
            "/login", data={"username": "demo", "password": "demo"}
        )
        assert result.status_code == 303
        assert (await client.get("/api/decks")).status_code == 200
