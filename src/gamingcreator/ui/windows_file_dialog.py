"""Use the Windows Common Item Dialog on the caller's interactive desktop."""

import ctypes
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from uuid import UUID

_CLSID_FILE_OPEN = "DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7"
_IID_FILE_OPEN = "D57C7288-D4AD-4768-BE02-9D969532D960"
_IID_SHELL_ITEM = "43826D1E-E718-42EE-BC55-A1E261C37BFE"
_DIALOG_CANCELLED = 0x800704C7
_COINIT_STA = 2
_CLSCTX_INPROC_SERVER = 1
_SIGDN_FILESYSPATH = 0x80058000
_FOS_PICKFOLDERS = 0x20
_FOS_FORCEFILESYSTEM = 0x40
_FOS_ALLOWMULTISELECT = 0x200
_FOS_PATHMUSTEXIST = 0x800
_FOS_FILEMUSTEXIST = 0x1000
_FOS_DONTADDTORECENT = 0x02000000


class _FileFilter(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("pattern", ctypes.c_wchar_p)]


def _guid(value: str) -> ctypes.Array[ctypes.c_ubyte]:
    return (ctypes.c_ubyte * 16).from_buffer_copy(UUID(value).bytes_le)


def _method(
    pointer: ctypes.c_void_p, index: int, *arguments: Any, result: Any = ctypes.c_int32
) -> Any:
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *arguments)(table[index])


def _check(code: int) -> None:
    if code < 0:
        raise OSError(f"Windows Common Item Dialog failed (0x{code & 0xFFFFFFFF:08X}).")


def _release(pointer: ctypes.c_void_p) -> None:
    _method(pointer, 2, result=ctypes.c_uint32)(pointer)


def _foreground_owner() -> int:
    user32 = ctypes.windll.user32
    owner = user32.GetForegroundWindow
    owner.restype = ctypes.c_void_p
    handle: int | None = owner()
    if handle is None or not user32.IsWindowVisible(ctypes.c_void_p(handle)):
        raise OSError("An interactive foreground window is required.")
    return handle


def _configure(
    dialog: ctypes.c_void_p, directory: Path | None, *, folders: bool, file_pattern: str
) -> None:
    options = ctypes.c_uint32()
    _check(_method(dialog, 10, ctypes.c_void_p)(dialog, ctypes.byref(options)))  # GetOptions
    flags = options.value | _FOS_FORCEFILESYSTEM | _FOS_PATHMUSTEXIST | _FOS_DONTADDTORECENT
    if folders:
        flags = (flags & ~_FOS_FILEMUSTEXIST) | _FOS_PICKFOLDERS
        title = "选择或新建项目目录"
    else:
        flags |= _FOS_ALLOWMULTISELECT | _FOS_FILEMUSTEXIST
        title = "选择本机视频"
        filters = (_FileFilter * 1)(_FileFilter("视频文件", file_pattern))
        _check(_method(dialog, 4, ctypes.c_uint32, ctypes.c_void_p)(dialog, len(filters), filters))
    _check(_method(dialog, 9, ctypes.c_uint32)(dialog, flags))  # SetOptions
    _check(_method(dialog, 17, ctypes.c_wchar_p)(dialog, title))  # SetTitle
    if directory is not None:
        item = ctypes.c_void_p()
        result = ctypes.windll.shell32.SHCreateItemFromParsingName(
            ctypes.c_wchar_p(str(directory)),
            None,
            ctypes.byref(_guid(_IID_SHELL_ITEM)),
            ctypes.byref(item),
        )
        if result >= 0:
            try:
                _check(_method(dialog, 12, ctypes.c_void_p)(dialog, item))  # SetFolder
            finally:
                _release(item)


def _results(dialog: ctypes.c_void_p) -> list[str]:
    items = ctypes.c_void_p()
    _check(_method(dialog, 27, ctypes.c_void_p)(dialog, ctypes.byref(items)))  # GetResults
    with ExitStack() as cleanup:
        cleanup.callback(_release, items)
        count = ctypes.c_uint32()
        _check(_method(items, 7, ctypes.c_void_p)(items, ctypes.byref(count)))  # GetCount
        if count.value > 100:
            raise ValueError("Selection exceeds 100 files.")
        paths = []
        for index in range(count.value):
            item = ctypes.c_void_p()
            _check(
                _method(items, 8, ctypes.c_uint32, ctypes.c_void_p)(
                    items, index, ctypes.byref(item)
                )
            )
            cleanup.callback(_release, item)
            name = ctypes.c_void_p()
            _check(
                _method(item, 5, ctypes.c_uint32, ctypes.c_void_p)(
                    item, _SIGDN_FILESYSPATH, ctypes.byref(name)
                )
            )
            cleanup.callback(ctypes.windll.ole32.CoTaskMemFree, name)
            paths.append(ctypes.wstring_at(name))
        return paths


def select_windows_paths(directory: Path | None, *, folders: bool, file_pattern: str) -> list[str]:
    """Show a system modal dialog owned by the foreground application window."""
    if not hasattr(ctypes, "windll"):
        raise OSError("Windows is required.")
    owner = _foreground_owner()
    ole = ctypes.windll.ole32
    _check(ole.CoInitializeEx(None, _COINIT_STA))
    with ExitStack() as cleanup:
        cleanup.callback(ole.CoUninitialize)
        dialog = ctypes.c_void_p()
        _check(
            ole.CoCreateInstance(
                ctypes.byref(_guid(_CLSID_FILE_OPEN)),
                None,
                _CLSCTX_INPROC_SERVER,
                ctypes.byref(_guid(_IID_FILE_OPEN)),
                ctypes.byref(dialog),
            )
        )
        cleanup.callback(_release, dialog)
        _configure(dialog, directory, folders=folders, file_pattern=file_pattern)
        code = _method(dialog, 3, ctypes.c_void_p)(dialog, ctypes.c_void_p(owner))  # Show
        if code & 0xFFFFFFFF == _DIALOG_CANCELLED:
            return []
        _check(code)
        return _results(dialog)
