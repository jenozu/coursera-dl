"""The static interface: served correctly, self-contained, and in step with its script."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "coursera_app" / "web"


@pytest.mark.parametrize(
    ("path", "content_type"),
    [
        ("/", "text/html"),
        ("/app.js", "text/javascript"),
        ("/app.css", "text/css"),
        ("/icon.svg", "image/svg+xml"),
    ],
)
def test_assets_are_served_with_their_type(app, path, content_type):
    response = app.get(path, headers={"Authorization": ""})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(content_type)


def test_interface_loads_nothing_from_elsewhere_and_has_nothing_inline():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    for name in ("app.css", "app.js", "icon.svg"):
        assert name in page
    assert not re.findall(r'(?:src|href)="(?:https?:)?//', page)
    # The content security policy blocks inline script and style.
    assert not re.search(r"<style|<script(?![^>]*\bsrc=)|\sstyle=|\son[a-z]+=", page)
    assert "url(" not in (WEB / "app.css").read_text(encoding="utf-8")


def test_script_never_parses_html_and_only_uses_ids_that_exist():
    script = (WEB / "app.js").read_text(encoding="utf-8")
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\(", script)
    used = set(re.findall(r'\$\("([a-z0-9-]+)"\)', script))
    assert used and used <= set(re.findall(r'\bid="([a-z0-9-]+)"', page))
