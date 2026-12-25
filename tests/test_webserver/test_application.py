"""Tests for Starlette application assembly and static file mounting."""

import logging
from typing import TYPE_CHECKING

from httpx2 import ASGITransport, AsyncClient
from pulsarity._core.webserver import application

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


async def test_docs_mount_serves_html_and_redirects_trailing_slash(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Built docs under pulsarity/docs are served at /docs with 404 on missing pages."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "index.html").write_text("<h1>Docs Home</h1>", encoding="utf-8")
    sub_dir = docs_dir / "development"
    sub_dir.mkdir()
    (sub_dir / "index.html").write_text("<h1>Dev Guide</h1>", encoding="utf-8")

    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)
    app = application.generate_pulsarity_application()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        redirect_resp = await client.get("/docs", follow_redirects=False)
        assert redirect_resp.status_code == 307
        assert redirect_resp.headers["location"].endswith("/docs/")

        index_resp = await client.get("/docs/")
        assert index_resp.status_code == 200
        assert "<h1>Docs Home</h1>" in index_resp.text

        subpage_resp = await client.get("/docs/development/")
        assert subpage_resp.status_code == 200
        assert "<h1>Dev Guide</h1>" in subpage_resp.text

        missing_resp = await client.get("/docs/nonexistent.html")
        assert missing_resp.status_code == 404


async def test_docs_mount_takes_precedence_over_spa_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Mounting /docs before / prevents the SPA catch-all from intercepting docs."""
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "index.html").write_text("<h1>Docs Home</h1>", encoding="utf-8")

    frontend_dir = tmp_path / "frontend"
    frontend_dir.mkdir()
    (frontend_dir / "index.html").write_text("<h1>SPA Root</h1>", encoding="utf-8")

    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)
    app = application.generate_pulsarity_application()

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        docs_resp = await client.get("/docs/")
        assert docs_resp.status_code == 200
        assert "<h1>Docs Home</h1>" in docs_resp.text

        docs_missing = await client.get("/docs/missing.html")
        assert docs_missing.status_code == 404

        spa_root = await client.get("/")
        assert spa_root.status_code == 200
        assert "<h1>SPA Root</h1>" in spa_root.text

        spa_route = await client.get("/admin/race")
        assert spa_route.status_code == 200
        assert "<h1>SPA Root</h1>" in spa_route.text


async def test_missing_docs_dir_logs_warning_and_skips_mount(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Missing pulsarity/docs logs a warning and leaves /docs unmounted."""
    monkeypatch.setattr(application, "files", lambda _pkg: tmp_path)

    with caplog.at_level(logging.WARNING, logger=application.__name__):
        app = application.generate_pulsarity_application()

    assert any("pulsarity.docs" in record.message for record in caplog.records)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/docs/")
        assert resp.status_code == 404
