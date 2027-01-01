"""Windows notification area and event delivery, driven by Tk's message loop."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path
import time

from desktop import P, bind, k, u


_CLASS = "FolioPortable.v1.Tray"
_ICON, _SHOW = 0x8001, 0x8003  # WM_APP + n
_ADD, _MODIFY, _DELETE = 0, 1, 2
_proc = C.WINFUNCTYPE(C.c_ssize_t, P, W.UINT, W.WPARAM, W.LPARAM)


class _WindowClass(C.Structure):
    _fields_ = [('style', W.UINT), ('proc', _proc), ('class_extra', C.c_int),
                ('window_extra', C.c_int), ('instance', P), ('icon', P),
                ('cursor', P), ('background', P), ('menu', W.LPCWSTR), ('name', W.LPCWSTR)]


class _IconData(C.Structure):
    _fields_ = [('size', W.DWORD), ('window', P), ('id', W.UINT), ('flags', W.UINT),
                ('message', W.UINT), ('icon', P), ('tip', W.WCHAR * 128),
                ('state', W.DWORD), ('mask', W.DWORD), ('info', W.WCHAR * 256),
                ('version', W.UINT), ('title', W.WCHAR * 64), ('info_flags', W.DWORD),
                ('guid', C.c_byte * 16), ('balloon', P)]


_instance = bind(k, 'GetModuleHandleW', P, W.LPCWSTR)(None)
_register = bind(u, 'RegisterClassW', W.ATOM, C.POINTER(_WindowClass))
_unregister = bind(u, 'UnregisterClassW', W.BOOL, W.LPCWSTR, P)
_create = bind(u, 'CreateWindowExW', P, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
               C.c_int, C.c_int, C.c_int, C.c_int, P, P, P, P)
_destroy = bind(u, 'DestroyWindow', W.BOOL, P)
_default = bind(u, 'DefWindowProcW', C.c_ssize_t, P, W.UINT, W.WPARAM, W.LPARAM)
_post = bind(u, 'PostMessageW', W.BOOL, P, W.UINT, W.WPARAM, W.LPARAM)
_find = bind(u, 'FindWindowW', P, W.LPCWSTR, W.LPCWSTR)
_restart = bind(u, 'RegisterWindowMessageW', W.UINT, W.LPCWSTR)('TaskbarCreated')
_load = bind(u, 'LoadImageW', P, P, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT)
_free = bind(u, 'DestroyIcon', W.BOOL, P)
_notify = bind(C.WinDLL('shell32'), 'Shell_NotifyIconW', W.BOOL, W.DWORD, C.POINTER(_IconData))
_menu = bind(u, 'CreatePopupMenu', P)
_append = bind(u, 'AppendMenuW', W.BOOL, P, W.UINT, C.c_size_t, W.LPCWSTR)
_track = bind(u, 'TrackPopupMenu', W.UINT, P, W.UINT, C.c_int, C.c_int,
              C.c_int, P, P)
_free_menu = bind(u, 'DestroyMenu', W.BOOL, P)
_foreground = bind(u, 'SetForegroundWindow', W.BOOL, P)


def show_existing():
    # A second launch may coincide with the first instance creating its window.
    for _ in range(12):
        window = _find(_CLASS, None)
        if window and _post(window, _SHOW, 0, 0):
            return True
        time.sleep(.05)
    return False


class Tray:
    def __init__(self, events):
        self.events = events
        self.window = None
        self.added = False
        # A separate, invisible top-level window receives Explorer restart broadcasts.
        # Keep the callback alive until after DestroyWindow and UnregisterClass.
        self.callback = _proc(self._dispatch)
        cls = _WindowClass(proc=self.callback, instance=_instance, name=_CLASS)
        if not _register(C.byref(cls)):
            raise C.WinError(C.get_last_error())
        self.window = _create(0, _CLASS, '', 0, 0, 0, 0, 0, None, None, _instance, None)
        if not self.window:
            error = C.WinError(C.get_last_error())
            _unregister(_CLASS, _instance)
            raise error
        path = str(Path(__file__).with_name('Folio.ico'))
        icon = _load(None, path, 1, u.GetSystemMetrics(49), u.GetSystemMetrics(50), 0x10)
        self.data = _IconData(size=C.sizeof(_IconData), window=self.window, id=1,
                              flags=7, message=_ICON, icon=icon,
                              tip='拾页 · Folio  |  打开 Ctrl + Alt + J  ·  右键退出')
        self.ensure()

    def ensure(self):
        if not self.window or not self.data.icon:
            return False
        data = C.byref(self.data)
        self.added = bool((self.added and _notify(_MODIFY, data)) or _notify(_ADD, data))
        return self.added

    def _dispatch(self, window, message, wp, lp):
        # A Win32 callback can run in the middle of Tcl's event dispatcher.
        # Never call Tk from here, even for after_idle.
        if message == _SHOW:
            self.events.put(('restore', None))
        elif message == _ICON and wp == 1:
            if lp == 0x202:  # WM_LBUTTONUP
                self.events.put(('restore', None))
            elif lp == 0x205:  # WM_RBUTTONUP
                self._popup(window)
        elif _restart and message == _restart:
            self.added = False
            self.events.put(('explorer', None))
        elif message != 0x10:  # Ignore WM_CLOSE on this invisible helper window.
            return _default(window, message, wp, lp)
        return 0

    def _popup(self, window):
        pos = W.POINT()
        if not u.GetCursorPos(C.byref(pos)):
            return
        menu = _menu()
        if not menu:
            return
        try:
            _append(menu, 0, 1, '打开拾页\tCtrl + Alt + J')
            _append(menu, 0x800, 0, None)
            _append(menu, 0, 2, '退出拾页')
            _foreground(window)
            # TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
            choice = _track(menu, 0x182, pos.x, pos.y, 0, window, None)
            _post(window, 0, 0, 0)
            if choice in (1, 2):
                self.events.put(('restore' if choice == 1 else 'exit', None))
        finally:
            _free_menu(menu)

    def close(self):
        if not self.window:
            return
        window, self.window = self.window, None
        if self.added:
            _notify(_DELETE, C.byref(self.data))
        _destroy(window)
        _unregister(_CLASS, _instance)
        if self.data.icon:
            _free(self.data.icon)
