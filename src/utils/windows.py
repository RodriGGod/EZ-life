"""
Top-level windows of running programs: which ones the user can see, and asking
them to close the way the X button does. Also the Windows "Open" dialog.
"""
import ctypes

_WM_CLOSE = 0x0010
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x80
_DWMWA_CLOAKED = 14


def visible_windows(hidden_too=False):
    """
    Returns:
        dict: {process id: [window handles]} of the windows shown on screen or
              in the taskbar. Hidden, tool and suspended app windows do not count,
              unless `hidden_too`: then every top-level window, as for a program
              that sits in the tray.
    """
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    get_style.argtypes = [wintypes.HWND, ctypes.c_int]
    get_style.restype = ctypes.c_ssize_t
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    found = {}

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        if hidden_too:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.setdefault(pid.value, []).append(hwnd)
            return True
        if not user32.IsWindowVisible(hwnd) or not user32.GetWindowTextLengthW(hwnd):
            return True
        if get_style(hwnd, _GWL_EXSTYLE) & _WS_EX_TOOLWINDOW:
            return True
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        found.setdefault(pid.value, []).append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found


def ask_to_close(handles):
    """Like pressing X: the program may ask to save, hide in the tray or exit."""
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    for hwnd in handles:
        user32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)


def pick_file(title, label, patterns):
    """
    The Windows "Open" dialog. A shortcut is returned as the .lnk file itself,
    not as the program it points to, so its arguments are kept.

    Args:
        patterns: like "*.exe;*.lnk"

    Returns:
        str or None: the chosen path, or None if the user cancelled
    """
    from ctypes import wintypes

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD), ("hwndOwner", wintypes.HWND), ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", wintypes.LPCWSTR), ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD), ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", wintypes.LPWSTR), ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR), ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR), ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD), ("nFileOffset", wintypes.WORD), ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR), ("lCustData", wintypes.LPARAM),
            ("lpfnHook", ctypes.c_void_p), ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p), ("dwReserved", wintypes.DWORD), ("FlagsEx", wintypes.DWORD),
        ]

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = wintypes.HWND
    path = ctypes.create_unicode_buffer(32768)
    dialog = OPENFILENAMEW()
    dialog.lStructSize = ctypes.sizeof(dialog)
    dialog.hwndOwner = user32.GetForegroundWindow()     # EZLife's window: the dialog stays on top of it
    # In a buffer: the filter has null characters inside, which a plain string cannot carry
    filters = ctypes.create_unicode_buffer(f"{label}\0{patterns}\0")
    dialog.lpstrFilter = ctypes.cast(filters, wintypes.LPCWSTR)
    dialog.lpstrFile = ctypes.cast(path, wintypes.LPWSTR)
    dialog.nMaxFile = len(path)
    dialog.lpstrTitle = title
    # OFN_EXPLORER | OFN_NODEREFERENCELINKS | OFN_FILEMUSTEXIST | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR | OFN_HIDEREADONLY
    dialog.Flags = 0x80000 | 0x100000 | 0x1000 | 0x800 | 0x8 | 0x4
    if not ctypes.WinDLL("comdlg32").GetOpenFileNameW(ctypes.byref(dialog)):
        return None
    return path.value or None
