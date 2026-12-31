"""Other processes, read and waited for with plain Windows calls: no PowerShell, no command window, no extra package.

    find("WoW.exe")            [(pid, "D:\\Game\\WoW.exe" or None when Windows will not say), ...]
    command_line(pid)          what a process was started with, or ""
    Process(pid)               one process, held open, so a new process that is given its number is never taken for it
    StopSignal()               the event a setup or an uninstall uses to ask a running EqVoice to close properly
"""
from __future__ import annotations

import sys
from typing import Optional

IS_WINDOWS = sys.platform == "win32"
STOP_EVENT = "Local\\EqVoice-please-close"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    from . import resources as _res

    _k32 = _res._k32
    _ntdll = ctypes.WinDLL("ntdll")
    SYNCHRONIZE = 0x00100000
    WAIT_TIMEOUT = 0x102
    PROCESS_COMMAND_LINE = 60                     # NtQueryInformationProcess: ProcessCommandLineInformation (Windows 8.1 and newer)

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT), ("Buffer", ctypes.c_void_p)]

    _k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    _k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    _k32.WaitForSingleObject.restype = wintypes.DWORD
    _k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    _k32.CreateEventW.restype = wintypes.HANDLE
    _k32.SetEvent.argtypes = [wintypes.HANDLE]
    _k32.ResetEvent.argtypes = [wintypes.HANDLE]
    _ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]


def image_path(pid: int) -> Optional[str]:
    if not IS_WINDOWS:
        return None
    h = _k32.OpenProcess(_res.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        return buf.value if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else None
    finally:
        _k32.CloseHandle(h)


def find(*names: str) -> list:
    """(pid, path or None) of every running program with one of these file names."""
    out: list = []
    if not IS_WINDOWS:
        return out
    wanted = {n.lower() for n in names}
    snap = _k32.CreateToolhelp32Snapshot(_res.TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _res.INVALID_HANDLE:
        return out
    try:
        e = _res.PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(_res.PROCESSENTRY32W)
        ok = _k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() in wanted:
                out.append(int(e.th32ProcessID))
            ok = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    return [(pid, image_path(pid)) for pid in out]


def command_line(pid: int) -> str:
    if not IS_WINDOWS:
        return ""
    h = _k32.OpenProcess(_res.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        need = wintypes.ULONG(0)
        _ntdll.NtQueryInformationProcess(h, PROCESS_COMMAND_LINE, None, 0, ctypes.byref(need))
        if not need.value:
            return ""
        buf = ctypes.create_string_buffer(need.value)
        if _ntdll.NtQueryInformationProcess(h, PROCESS_COMMAND_LINE, buf, need, ctypes.byref(need)) != 0:
            return ""
        s = ctypes.cast(buf, ctypes.POINTER(UNICODE_STRING)).contents
        return ctypes.wstring_at(s.Buffer, s.Length // 2) if s.Buffer else ""
    finally:
        _k32.CloseHandle(h)


class Process:
    """A running process, held open. ``alive()`` is False once it has ended. One that Windows will not let us hold (a game started as administrator)
    is looked up in the process list instead."""

    def __init__(self, pid: int):
        self.pid = int(pid)
        self.path = image_path(self.pid)
        self._h = _k32.OpenProcess(SYNCHRONIZE, False, self.pid) if IS_WINDOWS else None

    def alive(self, wait_s: float = 0.0) -> bool:
        if not self._h:
            return IS_WINDOWS and self.pid in _res.process_table()
        return _k32.WaitForSingleObject(self._h, int(wait_s * 1000)) == WAIT_TIMEOUT

    def close(self) -> None:
        if self._h:
            _k32.CloseHandle(self._h)
            self._h = None


class StopSignal:
    """One named event shared by every running copy. A setup sets it, waits for the copies to end, and takes it back."""

    def __init__(self, name: str = STOP_EVENT):
        self._h = _k32.CreateEventW(None, True, False, name) if IS_WINDOWS else None

    def ask(self) -> None:
        if self._h:
            _k32.SetEvent(self._h)

    def asked(self) -> bool:
        return bool(self._h) and _k32.WaitForSingleObject(self._h, 0) == 0

    def close(self, take_back: bool = False) -> None:
        if self._h:
            if take_back:
                _k32.ResetEvent(self._h)
            _k32.CloseHandle(self._h)
            self._h = None
