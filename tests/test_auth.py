import time

import pytest
from sanic import Sanic, response

from app import auth


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("WEB_PASSWORD", "secret")
    monkeypatch.setattr(auth, "FAILED_LOGIN_DELAY", 0)

    async def fake_render(template, context, status=200):
        return response.text(context["error"] or "login", status=status)

    monkeypatch.setattr(auth, "render", fake_render)
    Sanic.test_mode = True
    app = Sanic("auth_test")
    app.blueprint(auth.bp)
    app.register_middleware(auth.require_login, "request")

    @app.get("/")
    async def index(request):
        return response.text("panel")

    yield app
    Sanic.unregister_app(app)


@pytest.mark.asyncio
async def test_anonymous_requests_are_blocked(app):
    for path in ("/", "/missing"):
        _, res = await app.asgi_client.get(path)
        assert (res.status, res.headers["location"]) == (302, "/login")
    _, res = await app.asgi_client.get("/", headers={"HX-Request": "true"})
    assert (res.status, res.headers["hx-redirect"]) == (401, "/login")


@pytest.mark.asyncio
async def test_login(app):
    _, res = await app.asgi_client.post("/login", data={"password": "wrong"})
    assert res.status == 401
    assert "set-cookie" not in res.headers

    _, res = await app.asgi_client.post("/login", data={"password": "secret"})
    assert res.status == 302
    cookie = res.headers["set-cookie"].split(";")[0]
    _, res = await app.asgi_client.get("/", headers={"Cookie": cookie})
    assert res.text == "panel"


def test_token_validation(monkeypatch):
    monkeypatch.setenv("WEB_PASSWORD", "secret")
    token = auth.make_token()
    assert auth.is_valid_token(token)
    for bad in (None, "", "abc", "1.é", token + "0", "9" + token):
        assert not auth.is_valid_token(bad)
    expired = str(int(time.time()) - 1)
    assert not auth.is_valid_token(f"{expired}.{auth.sign(expired)}")

    monkeypatch.setenv("WEB_PASSWORD", "changed")
    assert not auth.is_valid_token(token)
    monkeypatch.setenv("WEB_PASSWORD", "")
    assert not auth.is_valid_token(auth.make_token())


@pytest.mark.asyncio
async def test_logout_clears_cookie(app):
    headers = {"Cookie": f"{auth.COOKIE_NAME}={auth.make_token()}"}
    _, res = await app.asgi_client.post("/logout", headers=headers)
    assert (res.status, res.headers["location"]) == (302, "/login")
    assert "max-age=0" in res.headers["set-cookie"].lower()
