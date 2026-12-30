"""M2-R2 final correction: temporary credential files are private on Windows. Synthetic data only.

Permissions are read back with PowerShell and whoami, not with the code under test.
"""

import os
import subprocess

import pytest

from coursera_app import engine, tmpstore, winsec
from coursera_app.errors import StorageError

pytestmark = pytest.mark.unit

USER = "S-1-5-21-1-2-3-1001"
OTHER = "S-1-5-21-1-2-3-1002"
EVERYONE = "S-1-1-0"
USERS = "S-1-5-32-545"
SECRET = "FAKESECRET"
windows = pytest.mark.skipif(os.name != "nt", reason="Windows ACLs; runs on the Windows CI jobs")


def _security(owner=USER, protected=True, extra=()):
    aces = ((0, USER), (0, winsec.SYSTEM), (0, winsec.ADMINISTRATORS), *extra)
    return winsec.Security(owner, protected, aces)


@pytest.mark.parametrize(
    ("security", "expected"),
    [
        (_security(), True),
        (_security(owner=winsec.ADMINISTRATORS), True),
        (_security(owner=OTHER), False),
        (_security(protected=False), False),
        (_security(extra=((0, EVERYONE),)), False),
        (_security(extra=((0, USERS),)), False),
        (_security(extra=((0, OTHER),)), False),
        (_security(extra=((9, ""),)), False),  # an entry type we do not understand
        (winsec.Security(USER, True, None), False),  # no DACL: open to everyone
        (winsec.Security(USER, True, ()), False),
    ],
)
def test_privacy_policy(security, expected):
    assert winsec.is_private(security, USER) is expected


# Windows


def _run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout  # noqa: S603


def _me():
    return _run("whoami", "/user", "/fo", "csv", "/nh").strip().split(",")[-1].strip('"')


def _acl(path):
    """(SIDs with any access rule, True if inheritance is switched off)."""
    script = (
        "$a = Get-Acl -LiteralPath $env:ACL_PATH; $a.AreAccessRulesProtected; "
        "$a.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier])"
        " | ForEach-Object { $_.IdentityReference.Value }"
    )
    # A PSModulePath inherited from PowerShell 7 stops Windows PowerShell loading Get-Acl.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    done = subprocess.run(  # noqa: S603
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        env=env | {"ACL_PATH": str(path)},
    )
    assert done.returncode == 0, done.stderr
    out = done.stdout.split()
    return set(out[1:]), out[0] == "True"


def _assert_private(path):
    me = _me()
    sids, protected = _acl(path)
    assert protected
    assert me in sids
    assert sids <= {me, winsec.SYSTEM, winsec.ADMINISTRATORS}


def _cookie():
    base = {"name": "CAUTH", "value": SECRET, "domain": ".coursera.org", "path": "/"}
    return base | {"secure": True}


@pytest.fixture
def shared(tmp_path, monkeypatch):
    """LOCALAPPDATA deliberately pointed at a folder that Everyone has full control of."""
    base = tmp_path / "shared"
    base.mkdir()
    _run("icacls", str(base), "/grant", f"*{EVERYONE}:(OI)(CI)F")
    monkeypatch.setenv("LOCALAPPDATA", str(base))
    monkeypatch.setattr(engine, "COOKIE_TMP_DIR", None)
    return base / "coursera-downloader" / "tmp"


def _secret_files(root):
    return [p for p in root.rglob("*") if p.is_file() and SECRET.encode() in p.read_bytes()]


def _assert_refused(tmp_path):
    with pytest.raises(StorageError) as info:
        engine.write_cookie_file([_cookie()])
    error = info.value
    assert error.code == "storage_error"
    shown = str(error.to_dict()) + str(error)
    for leak in (SECRET, str(tmp_path), "S-1-"):
        assert leak not in shown
    assert not _secret_files(tmp_path)


@windows
def test_shared_localappdata_still_gets_a_private_file(shared):
    path = engine.write_cookie_file([_cookie()])
    try:
        assert os.path.dirname(path) == str(shared)
        with open(path, encoding="utf-8") as fh:
            assert SECRET in fh.read()  # the owner, and so the engine, can read it
        _assert_private(path)
        _assert_private(shared)
    finally:
        engine.remove_cookie_file(path)
    assert not os.path.exists(path)


@windows
def test_existing_broad_folder_is_tightened(shared):
    shared.mkdir(parents=True)
    _run("icacls", str(shared), "/grant", f"*{EVERYONE}:(OI)(CI)F")
    path = engine.write_cookie_file([_cookie()])
    try:
        _assert_private(path)
        _assert_private(shared)
    finally:
        engine.remove_cookie_file(path)


@windows
def test_folder_owned_by_another_principal_is_refused(shared, tmp_path):
    shared.mkdir(parents=True)
    _run("icacls", str(shared), "/setowner", f"*{USERS}")
    _assert_refused(tmp_path)
    assert not list(shared.iterdir())


@windows
def test_junction_is_refused(shared, tmp_path):
    target = tmp_path / "elsewhere"
    target.mkdir()
    shared.parent.mkdir(parents=True)
    _run("cmd", "/c", "mklink", "/J", str(shared), str(target))
    _assert_refused(tmp_path)
    assert not list(target.iterdir())


@windows
@pytest.mark.parametrize("seam", ["_security_of_handle", "_security_of_path", "_current_user"])
def test_unverifiable_permissions_fail_closed(shared, tmp_path, monkeypatch, seam):
    def broken(*_args):
        if seam == "_current_user":
            raise OSError("synthetic")
        return winsec.Security(_me(), False, None)

    monkeypatch.setattr(winsec, seam, broken)
    _assert_refused(tmp_path)
    assert not list(shared.glob(f"{tmpstore.PREFIX}*"))  # no cookie or lock file left


@windows
def test_scratch_folder_and_its_files_stay_private(shared):
    """The engine writes signed URLs there; it inherits the access list of the private folder."""
    with tmpstore.staging(str(shared)) as long_form:
        scratch = long_form.removeprefix("\\\\?\\")
        inside = os.path.join(scratch, "crawl.pkl")
        with open(inside, "w", encoding="utf-8") as fh:
            fh.write(SECRET)
        me = _me()
        _assert_private(shared)
        for path in (scratch, inside):
            sids, _ = _acl(path)  # inherited entries, so inheritance stays on here
            assert me in sids
            assert sids <= {me, winsec.SYSTEM, winsec.ADMINISTRATORS}
    assert not os.path.exists(scratch)
