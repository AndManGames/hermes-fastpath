"""Owner-only language storage (plus Windows SYSTEM and Administrators)."""

import os
import re
import sys
from pathlib import Path

if sys.platform == "win32":
    import ctypes as c
    from ctypes import wintypes as w

    def _checked(ok: int) -> None:
        if not ok:
            raise c.WinError()

    def _user_sid() -> str:
        token, size = w.HANDLE(), w.DWORD()
        api = c.windll.advapi32
        _checked(api.OpenProcessToken(w.HANDLE(-1), 8, c.byref(token)))  # TOKEN_QUERY
        try:
            api.GetTokenInformation(token, 1, None, 0, c.byref(size))  # TokenUser
            buf = c.create_string_buffer(size.value)
            _checked(api.GetTokenInformation(token, 1, buf, size, c.byref(size)))
            value = w.LPWSTR()
            _checked(api.ConvertSidToStringSidW(c.c_void_p.from_buffer(buf), c.byref(value)))
            try:
                assert value.value is not None
                return value.value
            finally:
                c.windll.kernel32.LocalFree(value)
        finally:
            c.windll.kernel32.CloseHandle(token)

    def _windows(path: Path, fresh: bool) -> None:
        # Only set permissions on new empty objects, never 'repair' an untrusted file.
        user = _user_sid()
        api = c.windll.advapi32
        if fresh:
            acl = "D:P" + "".join(f"(A;OICI;FA;;;{sid})" for sid in (user, "BA", "SY"))
            sd = c.c_void_p()
            _checked(
                api.ConvertStringSecurityDescriptorToSecurityDescriptorW(acl, 1, c.byref(sd), None)
            )
            try:
                _checked(api.SetFileSecurityW(str(path), w.DWORD(0x80000004), sd))
            finally:
                c.windll.kernel32.LocalFree(sd)
        size = w.DWORD()
        flags = 5  # owner + DACL
        api.GetFileSecurityW(str(path), flags, None, 0, c.byref(size))
        buf = c.create_string_buffer(size.value)
        _checked(api.GetFileSecurityW(str(path), flags, buf, len(buf), c.byref(size)))
        value = w.LPWSTR()
        _checked(
            api.ConvertSecurityDescriptorToStringSecurityDescriptorW(
                buf, 1, flags, c.byref(value), None
            )
        )
        try:
            sddl = value.value or ""
        finally:
            c.windll.kernel32.LocalFree(value)
        # Only simple allow entries; reject null/absent ACLs, extra trustees and
        # unfamiliar ACE formats rather than guessing effective access rights.
        trusted = f"(?:{user}|BA|SY)"
        if not re.fullmatch(rf"O:{trusted}D:[AIPR]*(?:\(A;[A-Z]*;FA;;;{trusted}\))+", sddl):
            raise ValueError("private Windows language storage required")


def private(path: Path, *, fresh: bool = False) -> None:
    if sys.platform == "win32":
        _windows(path, fresh)
    else:
        meta = path.lstat()
        if meta.st_uid != os.getuid() or meta.st_mode & 0o077:
            raise ValueError("private language storage required (0700/0600)")
