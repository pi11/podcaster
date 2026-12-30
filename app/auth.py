"""Single-password authorization for the web panel."""

import asyncio
import hashlib
import hmac
import os
import time

from sanic import Blueprint, response
from sanic_ext import render

from app.utils.helpers import inject_template_context as inj

bp = Blueprint("auth")

COOKIE_NAME = "podcaster_auth"
SESSION_SECONDS = 30 * 24 * 60 * 60
FAILED_LOGIN_DELAY = 1


def get_password():
    return os.getenv("WEB_PASSWORD", "").strip()


def sign(expires):
    """Sign an expiry time; changing the password invalidates every session."""
    return hmac.new(
        get_password().encode(), f"podcaster:{expires}".encode(), hashlib.sha256
    ).hexdigest()


def make_token():
    expires = str(int(time.time()) + SESSION_SECONDS)
    return f"{expires}.{sign(expires)}"


def is_valid_token(token):
    expires, _, signature = (token or "").partition(".")
    if not get_password() or not (expires.isascii() and expires.isdigit()):
        return False
    return (
        hmac.compare_digest(signature.encode(), sign(expires).encode())
        and int(expires) > time.time()
    )


def set_session_cookie(request, result, value, max_age):
    result.add_cookie(
        COOKIE_NAME,
        value,
        max_age=max_age,
        httponly=True,
        # Strict, because some state-changing panel routes are plain GETs
        samesite="Strict",
        secure=request.scheme == "https",
    )


async def require_login(request):
    """Request middleware: let only the login page through without a session."""
    if request.path == "/login" or is_valid_token(request.cookies.get(COOKIE_NAME)):
        return None
    if request.headers.get("HX-Request"):
        # htmx would swap a redirected login page into the current fragment
        return response.empty(status=401, headers={"HX-Redirect": "/login"})
    return response.redirect("/login")


@bp.get("/login")
async def login_form(request):
    return await render("login.html", context=inj({"error": None}))


@bp.post("/login")
async def login(request):
    password = request.form.get("password") or ""
    if not hmac.compare_digest(password.strip().encode(), get_password().encode()):
        await asyncio.sleep(FAILED_LOGIN_DELAY)
        return await render(
            "login.html", context=inj({"error": "Неверный пароль"}), status=401
        )
    result = response.redirect("/")
    set_session_cookie(request, result, make_token(), SESSION_SECONDS)
    return result


@bp.post("/logout")
async def logout(request):
    result = response.redirect("/login")
    set_session_cookie(request, result, "", 0)
    return result
