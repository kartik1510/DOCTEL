"""Tests for the FastAPI ``RequestValidationError`` handler.

Regression test for the bug where FastAPI's default 422 body (a list of
``{type, loc, msg, input}`` objects in ``detail``) crashed the React
frontend with "Objects are not valid as a React child". The handler in
``kernel/middleware.py`` converts those into the project's RFC 7807
Problem JSON envelope so every error response shares the same wire shape.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, ConfigDict, EmailStr

from docintel_api.kernel.middleware import install_exception_handlers


class _SignupReq(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str


def _build_app() -> FastAPI:
    """Build a tiny FastAPI app with the project's error handlers wired in."""

    app = FastAPI()
    install_exception_handlers(app)

    @app.post("/dev-signup")
    def dev_signup(payload: _SignupReq) -> dict[str, bool]:
        return {"ok": True}

    return app


def test_invalid_email_produces_rfc7807_envelope() -> None:
    client = TestClient(_build_app())
    resp = client.post(
        "/dev-signup",
        json={"email": "not-an-email", "password": "dev-password-12345"},
    )

    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()

    # detail MUST be a string — that's the contract the frontend relies on
    # to render errors in JSX without React's "Objects are not a valid
    # React child" crash.
    assert isinstance(body["detail"], str)
    assert "email" in body["detail"]
    assert "valid email" in body["detail"]

    assert body["code"] == "validation_failed"
    assert body["title"] == "Validation failed"
    assert body["status"] == 422
    assert body["type"] == "https://errors.docintel.example/validation"
    assert body["instance"] == "http://testserver/dev-signup"
    assert isinstance(body["errors"], list)
    assert len(body["errors"]) == 1
    err = body["errors"][0]
    assert err["field"] == "email"
    assert err["code"] == "value_error"
    assert isinstance(err["message"], str)


def test_missing_required_field() -> None:
    client = TestClient(_build_app())
    resp = client.post("/dev-signup", json={"email": "foo@bar.com"})

    assert resp.status_code == 422
    body = resp.json()
    assert isinstance(body["detail"], str)
    assert body["detail"].startswith("password: ")
    assert body["errors"][0]["field"] == "password"
    assert body["errors"][0]["code"] == "missing"


def test_extra_forbidden_field() -> None:
    client = TestClient(_build_app())
    resp = client.post(
        "/dev-signup",
        json={
            "email": "foo@bar.com",
            "password": "dev-password-12345",
            "rogue": True,
        },
    )

    assert resp.status_code == 422
    body = resp.json()
    assert isinstance(body["detail"], str)
    assert "rogue" in body["detail"]
    assert body["errors"][0]["field"] == "rogue"
    assert body["errors"][0]["code"] == "extra_forbidden"


def test_multiple_errors_are_joined_with_semicolons() -> None:
    client = TestClient(_build_app())
    resp = client.post(
        "/dev-signup",
        json={"email": "bad", "password": "ok-but-rogue-too", "rogue": True},
    )

    assert resp.status_code == 422
    body = resp.json()
    assert isinstance(body["detail"], str)
    # Two errors joined by "; " in the detail string, with the full breakdown
    # mirrored in the per-field list.
    assert "; " in body["detail"]
    assert len(body["errors"]) == 2
    fields = {e["field"] for e in body["errors"]}
    assert fields == {"email", "rogue"}


def test_valid_payload_still_returns_2xx() -> None:
    """The handler must not regress the happy path."""
    client = TestClient(_build_app())
    resp = client.post(
        "/dev-signup",
        json={"email": "foo@bar.com", "password": "dev-password-12345"},
    )
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}