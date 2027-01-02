"""Tests for Starlette application assembly and static file mounting."""

import logging
from typing import TYPE_CHECKING

import pytest
from httpx2 import ASGITransport, AsyncClient
from pulsarity._core.utils import config
from pulsarity._core.webserver import application

if TYPE_CHECKING:
    from pathlib import Path


async def test_docs_mount_redirects_missing_trailing_slash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Requesting /docs without a trailing slash returns a 307 redirect to /docs/."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "index.html").write_text("<h1>Docs Home</h1>", encoding="utf-8")

    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)
    app = application.generate_pulsarity_application()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/docs", follow_redirects=False)

    assert resp.status_code == 307
    assert resp.headers["location"] == "http://test/docs/"


@pytest.mark.parametrize(
    ("path", "expected_status", "expected_body"),
    [
        pytest.param("/docs/", 200, "<h1>Docs Home</h1>", id="docs-index"),
        pytest.param(
            "/docs/development/", 200, "<h1>Dev Guide</h1>", id="docs-subpage"
        ),
        pytest.param("/docs/missing.html", 404, None, id="docs-missing-404"),
        pytest.param("/", 200, "<h1>SPA Root</h1>", id="spa-root"),
        pytest.param("/admin/race", 200, "<h1>SPA Root</h1>", id="spa-fallback-route"),
    ],
)
async def test_docs_and_spa_route_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    expected_status: int,
    expected_body: str | None,
) -> None:
    """Mounted /docs takes precedence over the SPA catch-all mount at /."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "index.html").write_text("<h1>Docs Home</h1>", encoding="utf-8")
    sub_dir = docs_dir / "development"
    sub_dir.mkdir()
    (sub_dir / "index.html").write_text("<h1>Dev Guide</h1>", encoding="utf-8")

    frontend_dir = tmp_path / "frontend"
    frontend_dir.mkdir()
    (frontend_dir / "index.html").write_text("<h1>SPA Root</h1>", encoding="utf-8")

    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)
    app = application.generate_pulsarity_application()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get(path)

    assert resp.status_code == expected_status
    if expected_body is not None:
        assert resp.text == expected_body


async def test_missing_docs_and_frontend_dirs_log_warnings_and_skip_mounts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Missing pulsarity/docs and pulsarity/frontend log warnings and run headless."""
    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)

    with caplog.at_level(logging.WARNING, logger=application.__name__):
        app = application.generate_pulsarity_application()

    assert any("pulsarity.docs" in record.message for record in caplog.records)
    assert any("pulsarity.frontend" in record.message for record in caplog.records)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        assert (await client.get("/docs/")).status_code == 404
        assert (await client.get("/")).status_code == 404


async def test_cors_middleware_allows_configured_origin_and_rejects_other(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CORSMiddleware on generate_pulsarity_application enforces configured origins."""
    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)
    monkeypatch.setattr(
        config.config_manager.webserver,
        "origins",
        ["https://allowed.example"],
    )
    app = application.generate_pulsarity_application()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        allowed_resp = await client.options(
            "/api/auth-check",
            headers={
                "Origin": "https://allowed.example",
                "Access-Control-Request-Method": "POST",
            },
        )
        rejected_resp = await client.options(
            "/api/auth-check",
            headers={
                "Origin": "https://blocked.example",
                "Access-Control-Request-Method": "POST",
            },
        )

    assert allowed_resp.status_code == 200
    assert allowed_resp.headers["access-control-allow-origin"] == (
        "https://allowed.example"
    )
    assert rejected_resp.status_code == 400
    assert "access-control-allow-origin" not in rejected_resp.headers
