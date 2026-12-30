import os

import pytest

from coursera_app.errors import InvalidSlug
from coursera_app.security import (
    is_allowed_host,
    safe_course_dir,
    safe_file_path,
    sanitize_segment,
    validate_slug,
)


@pytest.mark.unit
@pytest.mark.parametrize(
    "slug",
    ["../x", "a/b", "a\\b", "/abs", "C:evil", "", "-leading", "A-upper", "x" * 129, "a\n"],
)
def test_rejects_traversal_slug(slug):
    """'../x', 'a/b', absolute paths, empty and over-long slugs raise InvalidSlug (audit M-6)."""
    with pytest.raises(InvalidSlug):
        validate_slug(slug)


@pytest.mark.unit
@pytest.mark.parametrize("slug", ["machine-learning", "python-3", "a", "x" * 128])
def test_accepts_normal_slug(slug):
    """'machine-learning', 'python-3' pass unchanged."""
    assert validate_slug(slug) == slug


@pytest.mark.unit
def test_course_dir_is_inside_download_root(tmp_path):
    """safe_course_dir never resolves outside the download root."""
    root = tmp_path / "downloads"
    root.mkdir()
    course = safe_course_dir(str(root), "python-3")
    assert os.path.commonpath([os.path.realpath(root), str(course)]) == os.path.realpath(root)
    assert course.name == "python-3"
    with pytest.raises(InvalidSlug):
        safe_course_dir(str(root), "../escaped")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("CON", "_CON"),
        ("con.txt", "_con.txt"),
        ("LPT9", "_LPT9"),
        ("CONSOLE.txt", "CONSOLE.txt"),
        ("Week 1. ", "Week 1"),
        ("notes...", "notes"),
        ("..", "_"),
        (".", "_"),
        ("", "_"),
        ("a/b\\c", "a_b_c"),
        ('what?: "x" <y>|*', "what__ _x_ _y___"),
        ("tab\tnew\nline", "tab_new_line"),
        ("Résumé – 日本語.pdf", "Résumé – 日本語.pdf"),
    ],
)
def test_sanitize_segment_windows_rules(raw, expected):
    """CON, trailing dots/spaces, 300-char titles, unicode, '..', separators."""
    assert sanitize_segment(raw) == expected


def test_sanitize_segment_caps_length_and_keeps_extension():
    out = sanitize_segment("t" * 300 + ".mp4")
    assert len(out) == 80 and out.endswith(".mp4")


def test_unicode_is_nfc_normalized():
    assert sanitize_segment("e\u0301.pdf") == "\u00e9.pdf"


def test_same_title_twice_is_deduplicated_deterministically(tmp_path):
    seen: set[str] = set()
    a = safe_file_path(tmp_path, ["c", "Intro.mp4"], seen)
    b = safe_file_path(tmp_path, ["c", "intro.MP4"], seen)  # Windows: same file
    c = safe_file_path(tmp_path, ["c", "Intro.mp4"], seen)
    names = [os.path.basename(p) for p in (a, b, c)]
    assert names == ["Intro.mp4", "intro (2).MP4", "Intro (3).mp4"]


def test_dotdot_segments_stay_inside_root(tmp_path):
    p = safe_file_path(tmp_path, ["..", "..", "etc", "passwd"])
    assert os.path.commonpath([os.path.realpath(tmp_path), p]) == os.path.realpath(tmp_path)


def test_total_path_length_is_capped(tmp_path):
    limit = len(os.path.realpath(tmp_path)) + 60
    p = safe_file_path(tmp_path, ["c", "v" * 300 + ".mp4"], max_path=limit)
    assert len(p) <= limit and p.endswith(".mp4")


def test_engine_paths_are_sanitized_and_deduplicated(monkeypatch, tmp_path, cookies):
    from coursera_app import engine

    out = tmp_path / "dl"
    raw = [
        {"url": "http://x/1", "filename": str(out / "c" / "CON" / "Lecture?.mp4")},
        {"url": "http://x/2", "filename": str(out / "c" / "CON" / "Lecture*.mp4")},
        {"url": "http://x/3", "filename": str(out / "c" / ".." / ".." / "escape.pdf")},
    ]
    monkeypatch.setattr(engine, "crawl", lambda c, s, o: {"slug": s})
    monkeypatch.setattr(engine, "gather_dl_tasks", lambda o, c: raw)
    tasks = engine.crawl_and_gather(cookies=cookies, slug="c", output_dir=str(out),
                                    tmp_dir=str(tmp_path / "tmp"))
    names = [os.path.relpath(t.path, os.path.realpath(out)) for t in tasks]
    assert names[0] == os.path.join("c", "_CON", "Lecture_.mp4")
    assert names[1] == os.path.join("c", "_CON", "Lecture_ (2).mp4")
    assert not names[2].startswith("..")


@pytest.mark.unit
def test_host_header_allowlist():
    """Only 127.0.0.1:<port> and localhost:<port> are accepted."""
    for host in ("127.0.0.1:8765", "localhost:8765", "LocalHost:8765"):
        assert is_allowed_host(host, 8765)
    for host in ("", "127.0.0.1", "127.0.0.1:80", "evil.test:8765", "localhost.evil.test:8765",
                 "[::1]:8765", "0.0.0.0:8765"):
        assert not is_allowed_host(host, 8765)
