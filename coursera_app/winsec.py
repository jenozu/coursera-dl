"""Windows access control for temporary credential files (roadmap 3.3).

A file is created with a protected DACL (nothing inherited) that names only the current user,
SYSTEM and Administrators. The DACL is read back from the open handle before the caller may
write. A file system that does not keep it (FAT, some shares) therefore fails closed. The
protection belongs to the file, so a permissive parent folder does not widen it.

Only the functions below the policy section call Windows.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import stat
from ctypes import wintypes
from dataclasses import dataclass

from coursera_app.errors import StorageError

SYSTEM = "S-1-5-18"
ADMINISTRATORS = "S-1-5-32-544"
_ALLOW = 0  # ACCESS_ALLOWED_ACE_TYPE


# Policy


@dataclass(frozen=True)
class Security:
    owner: str
    protected: bool
    aces: tuple[tuple[int, str], ...] | None  # (type, SID); None: no DACL, so open to all


def is_private(security: Security, user: str) -> bool:
    """True only if nobody but the user, SYSTEM and Administrators is granted access."""
    trusted = {user, SYSTEM, ADMINISTRATORS}
    return (
        security.owner in {user, ADMINISTRATORS}
        and security.protected
        and security.aces is not None
        and any(sid == user for _, sid in security.aces)
        and all(kind == _ALLOW and sid in trusted for kind, sid in security.aces)
    )


def _refused() -> StorageError:
    return StorageError(
        "Could not keep the temporary sign-in file private, so it was not written.",
        hint="Set LOCALAPPDATA to your Windows profile's local AppData folder, then restart.",
    )


# Windows calls

_SE_FILE_OBJECT = 1
_OWNER_INFO = 0x1
_DACL_INFO = 0x4
_PROTECTED_DACL_INFO = 0x80000000
_SE_DACL_PROTECTED = 0x1000


class _SecurityAttributes(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


def _api():
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    ptr, out = ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    dword, pdword = wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
    pbool = ctypes.POINTER(wintypes.BOOL)
    signatures = [
        (k.GetCurrentProcess, [], wintypes.HANDLE),
        (k.CloseHandle, [wintypes.HANDLE], wintypes.BOOL),
        (k.LocalFree, [ptr], ptr),
        (
            k.CreateFileW,
            [wintypes.LPCWSTR, dword, dword, ptr, dword, dword, wintypes.HANDLE],
            wintypes.HANDLE,
        ),
        (
            a.OpenProcessToken,
            [wintypes.HANDLE, dword, ctypes.POINTER(wintypes.HANDLE)],
            wintypes.BOOL,
        ),
        (
            a.GetTokenInformation,
            [wintypes.HANDLE, ctypes.c_int, ptr, dword, pdword],
            wintypes.BOOL,
        ),
        (a.ConvertSidToStringSidW, [ptr, out], wintypes.BOOL),
        (
            a.ConvertStringSecurityDescriptorToSecurityDescriptorW,
            [wintypes.LPCWSTR, dword, out, pdword],
            wintypes.BOOL,
        ),
        (a.GetSecurityInfo, [wintypes.HANDLE, ctypes.c_int, dword, out, out, out, out, out], dword),
        (
            a.GetNamedSecurityInfoW,
            [wintypes.LPCWSTR, ctypes.c_int, dword, out, out, out, out, out],
            dword,
        ),
        (
            a.SetNamedSecurityInfoW,
            [wintypes.LPWSTR, ctypes.c_int, dword, ptr, ptr, ptr, ptr],
            dword,
        ),
        (
            a.GetSecurityDescriptorControl,
            [ptr, ctypes.POINTER(wintypes.WORD), pdword],
            wintypes.BOOL,
        ),
        (a.GetSecurityDescriptorDacl, [ptr, pbool, out, pbool], wintypes.BOOL),
        (a.GetAclInformation, [ptr, ptr, dword, ctypes.c_int], wintypes.BOOL),
        (a.GetAce, [ptr, dword, out], wintypes.BOOL),
    ]
    for function, argtypes, restype in signatures:
        function.argtypes, function.restype = argtypes, restype
    return a, k


def _check(ok) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())


def _sid_text(sid: int) -> str:
    a, k = _api()
    text = ctypes.c_void_p()
    _check(a.ConvertSidToStringSidW(sid, ctypes.byref(text)))
    try:
        return ctypes.wstring_at(text.value)
    finally:
        k.LocalFree(text)


def _current_user() -> str:
    a, k = _api()
    token = wintypes.HANDLE()
    _check(a.OpenProcessToken(k.GetCurrentProcess(), 0x8, ctypes.byref(token)))  # TOKEN_QUERY
    try:
        size = wintypes.DWORD()
        a.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser: get the size
        buf = ctypes.create_string_buffer(size.value)
        _check(a.GetTokenInformation(token, 1, buf, size, ctypes.byref(size)))
        return _sid_text(ctypes.c_void_p.from_buffer(buf).value)  # TOKEN_USER.User.Sid
    finally:
        k.CloseHandle(token)


@contextlib.contextmanager
def _descriptor(sddl: str):
    a, k = _api()
    sd = ctypes.c_void_p()
    _check(a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None))
    try:
        yield sd
    finally:
        k.LocalFree(sd)


def _read(function, target) -> Security:
    """Owner and DACL through GetSecurityInfo (handle) or GetNamedSecurityInfoW (path)."""
    a, k = _api()
    owner, dacl, sd = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    error = function(
        target,
        _SE_FILE_OBJECT,
        _OWNER_INFO | _DACL_INFO,
        ctypes.byref(owner),
        None,
        ctypes.byref(dacl),
        None,
        ctypes.byref(sd),
    )
    if error:
        raise ctypes.WinError(error)
    try:
        control, revision = wintypes.WORD(), wintypes.DWORD()
        _check(a.GetSecurityDescriptorControl(sd, ctypes.byref(control), ctypes.byref(revision)))
        aces = None
        if dacl.value:
            sizes = (wintypes.DWORD * 3)()  # ACL_SIZE_INFORMATION
            _check(a.GetAclInformation(dacl, sizes, ctypes.sizeof(sizes), 2))
            found = []
            for index in range(sizes[0]):
                ace = ctypes.c_void_p()
                _check(a.GetAce(dacl, index, ctypes.byref(ace)))
                kind = ctypes.c_ubyte.from_address(ace.value).value
                # An allow ACE is a 4-byte header, a 4-byte mask, then the SID.
                found.append((kind, _sid_text(ace.value + 8) if kind == _ALLOW else ""))
            aces = tuple(found)
        return Security(_sid_text(owner.value), bool(control.value & _SE_DACL_PROTECTED), aces)
    finally:
        k.LocalFree(sd)


def _security_of_path(path: str) -> Security:
    return _read(_api()[0].GetNamedSecurityInfoW, path)


def _security_of_handle(handle: int) -> Security:
    return _read(_api()[0].GetSecurityInfo, handle)


def _grants(user: str, inherit: str) -> str:
    return "".join(f"(A;{inherit};FA;;;{sid})" for sid in (user, "SY", "BA"))


def restrict_directory(path: str) -> None:
    """Make an existing folder of ours private, or raise StorageError.

    A junction or link, and a folder owned by someone else, are refused and left unchanged.
    """
    try:
        a, _ = _api()
        user = _current_user()
        if os.lstat(path).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise _refused()
        if _security_of_path(path).owner not in {user, ADMINISTRATORS}:
            raise _refused()
        with _descriptor("D:P" + _grants(user, "OICI")) as sd:
            present, defaulted = wintypes.BOOL(), wintypes.BOOL()
            dacl = ctypes.c_void_p()
            _check(
                a.GetSecurityDescriptorDacl(
                    sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
                )
            )
            error = a.SetNamedSecurityInfoW(
                path, _SE_FILE_OBJECT, _DACL_INFO | _PROTECTED_DACL_INFO, None, None, dacl, None
            )
            if error:
                raise ctypes.WinError(error)
        if not is_private(_security_of_path(path), user):
            raise _refused()
    except OSError:
        raise _refused() from None


def create_private_file(path: str) -> int:
    """Create a new file, verify it is private, and return a writable descriptor for it."""
    import msvcrt

    try:
        _, k = _api()
        user = _current_user()
        with _descriptor(f"O:{user}D:P" + _grants(user, "")) as sd:
            attributes = _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd, False)
            handle = k.CreateFileW(
                path,
                0x40000000 | 0x00020000,  # GENERIC_WRITE | READ_CONTROL
                0x1 | 0x2,  # share read and write
                ctypes.byref(attributes),
                1,  # CREATE_NEW
                0x80,  # FILE_ATTRIBUTE_NORMAL
                None,
            )
        _check(handle != wintypes.HANDLE(-1).value)
        fd = None
        try:
            if is_private(_security_of_handle(handle), user):
                fd = msvcrt.open_osfhandle(handle, os.O_WRONLY)
                return fd
            raise _refused()
        finally:
            if fd is None:  # never leave the handle or an unverified file behind
                k.CloseHandle(handle)
                with contextlib.suppress(OSError):
                    os.remove(path)
    except OSError:
        raise _refused() from None
