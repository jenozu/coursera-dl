"""M2-R1 F02: path-length invariant. Synthetic data only."""

import os

import pytest

from coursera_app import security
from coursera_app.errors import PathTooLong

pytestmark = pytest.mark.unit


def _units(text):
    return len(text.encode("utf-16-le")) // 2


# F02


@pytest.mark.parametrize("parts", [["d" * 80, "e" * 80, "f" * 80, "v" * 90 + ".mp4"],
                                   ["\U0001F600" * 80] * 3 + ["\U0001F600" * 80 + ".pdf"]])
def test_long_parents_stay_within_limit(tmp_path, parts):
    seen = set()
    paths = [security.safe_file_path(tmp_path, parts, seen) for _ in range(12)]
    assert max(map(_units, paths)) <= security.MAX_PATH
    assert len(set(paths)) == 12 and all(p.endswith(os.path.splitext(parts[-1])[1]) for p in paths)
    assert len({os.path.dirname(p) for p in paths}) == 1
    again = set()
    assert paths == [security.safe_file_path(tmp_path, parts, again) for _ in range(12)]


def test_exact_boundary_and_collision_suffix(tmp_path):
    limit = len(os.path.realpath(tmp_path)) + 1 + 20  # room for a 20 character file name
    seen = set()
    first = security.safe_file_path(tmp_path, ["a" * 16 + ".mp4"], seen, max_path=limit)
    second = security.safe_file_path(tmp_path, ["a" * 16 + ".mp4"], seen, max_path=limit)
    assert len(first) == limit and len(second) == limit
    assert second.endswith(" (2).mp4")


def test_impossible_path_raises_typed_error_without_the_path(tmp_path):
    with pytest.raises(PathTooLong) as info:
        security.safe_file_path(tmp_path, ["lecture-name.mp4"], max_path=len(str(tmp_path)) + 5)
    assert str(tmp_path) not in info.value.message


RESERVED = ["CONIN$", "conout$.txt", "COM\u00b9", "LPT\u00b3.pdf", "nul .txt"]


@pytest.mark.parametrize("name", RESERVED)
def test_more_windows_reserved_names(name):
    assert security.sanitize_segment(name).startswith("_")


def test_truncation_cannot_expose_a_reserved_name():
    assert security.sanitize_segment("CON" + " " * 20 + "x" * 80, max_len=16).startswith("_")


def test_lone_surrogate_is_replaced():
    assert security.sanitize_segment("a\ud800b") == "a_b"
