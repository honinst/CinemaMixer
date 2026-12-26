"""Windows session controls. No resident launcher or keyboard hooks.

Only the worker touches its own shared header and launches the panel.
Explorer and its blocking popup menu run on a separate UI thread.
"""
import ctypes as ct
from ctypes import wintypes as w
import logging
import os
import queue
import threading
import time

from sync_control import PANEL

LOG = logging.getLogger('cm')
HOSTS = {'mpc-hc': 'MPC-HC', 'mpc-be': 'MPC-BE', 'potplayer': 'PotPlayer',
         'vlc': 'VLC', 'mpv': 'mpv', 'mpvnet': 'mpv.net'}
WM_CLOSE, WM_TIMER, WM_HOTKEY = 0x10, 0x113, 0x312
CALLBACK = 0x8001
OPEN, HIDE, SWITCH = 1, 2, 3
HOTKEY_ID = 19
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETFOCUS, NIM_SETVERSION = range(5)


class IconData(ct.Structure):
    _fields_ = [
        ('size', w.DWORD), ('window', w.HWND), ('id', w.UINT), ('flags', w.UINT),
        ('message', w.UINT), ('icon', w.HICON), ('tip', w.WCHAR * 128),
        ('state', w.DWORD), ('mask', w.DWORD), ('info', w.WCHAR * 256),
        ('version', w.UINT), ('title', w.WCHAR * 64), ('info_flags', w.DWORD),
        ('guid', ct.c_byte * 16), ('balloon', w.HICON)
    ]


class WindowClass(ct.Structure):
    _fields_ = [
        ('style', w.UINT), ('proc', ct.c_void_p), ('extra', ct.c_int),
        ('extra_window', ct.c_int), ('module', w.HINSTANCE), ('icon', w.HICON),
        ('cursor', w.HANDLE), ('brush', w.HBRUSH), ('menu', w.LPCWSTR),
        ('name', w.LPCWSTR)
    ]


def _win32():
    user = ct.WinDLL('user32', use_last_error=True)
    shell = ct.WinDLL('shell32', use_last_error=True)
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    H, I, U, S = w.HANDLE, ct.c_int, w.UINT, w.LPCWSTR
    W, L = ct.c_size_t, ct.c_ssize_t

    def bind(name, result, *args, dll=user):
        f = getattr(dll, name)
        f.restype, f.argtypes = result, args
        return f

    user.module = bind('GetModuleHandleW', H, S, dll=kernel)(None)
    user.notify = bind('Shell_NotifyIconW', I, w.DWORD, ct.POINTER(IconData), dll=shell)
    bind('GetForegroundWindow', H)
    bind('GetWindowThreadProcessId', w.DWORD, H, ct.POINTER(w.DWORD))
    bind('FindWindowExW', H, H, H, S, S)
    bind('ShowWindowAsync', I, H, I)
    bind('SetForegroundWindow', I, H)
    bind('PostMessageW', I, H, U, W, L)
    bind('RegisterClassW', w.ATOM, ct.POINTER(WindowClass))
    bind('UnregisterClassW', I, S, H)
    bind('CreateWindowExW', H, U, S, S, U, I, I, I, I, H, H, H, H)
    bind('DefWindowProcW', L, H, U, W, L)
    bind('DestroyWindow', I, H)
    bind('RegisterWindowMessageW', U, S)
    bind('SetTimer', W, H, W, U, H)
    bind('KillTimer', I, H, W)
    bind('RegisterHotKey', I, H, I, U, U)
    bind('UnregisterHotKey', I, H, I)
    bind('GetMessageW', I, ct.POINTER(w.MSG), H, U, U)
    bind('DispatchMessageW', L, ct.POINTER(w.MSG))
    bind('CreateIcon', H, H, I, I, w.BYTE, w.BYTE, H, H)
    bind('DestroyIcon', I, H)
    bind('CreatePopupMenu', H)
    bind('AppendMenuW', I, H, U, W, S)
    bind('GetCursorPos', I, ct.POINTER(w.POINT))
    bind('TrackPopupMenu', I, H, U, I, I, I, H, H)
    bind('EndMenu', I)
    bind('DestroyMenu', I, H)
    return user


def _belongs(user, window, pid):
    owner = w.DWORD()
    return bool(window and user.GetWindowThreadProcessId(window, ct.byref(owner))
                and owner.value == pid)


def _panel_window(user, panel):
    if not user or panel is None or panel.poll() is not None:
        return None
    window = None
    while True:
        window = user.FindWindowExW(None, window, 'CinemaMixerControls', None)
        if not window or _belongs(user, window, panel.pid):
            return window


def _icon(user, color):
    # Three equalizer bars with a high-contrast edge on light and dark taskbars.
    mask = (ct.c_ubyte * 32)()
    rgb = (w.DWORD * 256)()
    for y in range(16):
        for x in range(16):
            if (min(x, 15-x) + min(y, 15-y)) < 2:
                mask[y*2+x//8] |= 128 >> (x%8)
                continue
            bar = any(left <= x < left+3 and low <= y < 14-low
                      for left, low in ((2, 4), (7, 1), (12, 3)))
            rgb[y*16+x] = color if bar else 0xFF18222F
    return user.CreateIcon(user.module, 16, 16, 1, 32, mask, rgb)


class Controls:
    def __init__(self, pid, player, ru):
        self.pid, self.player = pid, HOSTS.get(player, player)
        self.actions = queue.SimpleQueue()
        self.update('start', 'Подготовка' if ru else 'Starting', 0, ru, False)
        self.user = None
        self.thread = None
        self.window = None
        self.stopping = threading.Event()
        self.has_panel = False
        self.menu_active = False
        self.shortcut = False
        self.tray = os.getenv('CINEMAMIXER_TRAY', '1') != '0'
        self.hotkey = os.getenv('CINEMAMIXER_HOTKEY', '1') != '0'
        self.added = self.version4 = False
        self.retry_icon = self.retry_key = 0.
        self.previous = None
        self.icons = {}

    def start(self):
        self.user = _win32()
        if self.hotkey or self.tray:
            self.thread = threading.Thread(target=self._run, name='CinemaMixer UI', daemon=True)
            self.thread.start()

    def update(self, key, message, ms, ru, original):
        # Publish immutable values, not a live reference to shared memory.
        self.view = (key, message, ms, ru, original)

    def poll(self, h, panel):
        self.has_panel = panel is not None and panel.poll() is None
        while not self.actions.empty():
            action = self.actions.get_nowait()
            if action == OPEN:
                h[PANEL] = 1
            elif action == SWITCH:
                h[32] = 0 if int(h[32]) else 1
            elif action == HIDE:
                handle = _panel_window(self.user, panel)
                if handle:
                    self.user.ShowWindowAsync(handle, 0)
        # Also bring forward an existing window for player-native requests.
        if h[PANEL] and self.has_panel:
            handle = _panel_window(self.user, panel)
            if handle:
                self.user.ShowWindowAsync(handle, 9)  # SW_RESTORE
                self.user.SetForegroundWindow(handle)
                h[PANEL] = 0

    def close(self, panel):
        self.stopping.set()
        if self.window:
            self.user.PostMessageW(self.window, WM_CLOSE, 0, 0)
        if self.thread and self.thread.is_alive():
            self.thread.join(1.5)
        if panel is not None and panel.poll() is None:
            # Closing the player may race the panel startup. This process
            # owns the child and only its corresponding window is addressed.
            until = time.monotonic() + .7
            while panel.poll() is None:
                handle = _panel_window(self.user, panel)
                if handle:
                    self.user.PostMessageW(handle, WM_CLOSE, 0, 0)
                    break
                if time.monotonic() >= until:
                    break
                time.sleep(.02)

    def _foreground(self):
        return _belongs(self.user, self.user.GetForegroundWindow(), self.pid)

    def _release_key(self):
        if self.shortcut:
            self.user.UnregisterHotKey(self.window, HOTKEY_ID)
            self.shortcut = False
        self.retry_key = 0.

    def _key(self, now):
        # Register only during active playback in this particular foreground
        # host. Check the actual foreground PID again on every WM_HOTKEY.
        if not self.hotkey:
            return
        if self.menu_active or not self._foreground():
            self._release_key()
        elif not self.shortcut and now >= self.retry_key:
            self.shortcut = bool(self.user.RegisterHotKey(self.window, HOTKEY_ID, 0x4003, ord('M')))
            self.retry_key = now + 1.

    def _tip(self, view=None):
        key, text, ms, ru, _ = view or self.view
        if key == 'live' and ms:
            text += f'  {ms:+d} ' + ('мс' if ru else 'ms')
        action = 'Открыть микшер' if ru else 'Open mixer'
        lines = [f'CinemaMixer · {self.player} ({self.pid})', text, action]
        return '\n'.join(lines)[:127]

    def _refresh(self):
        now = time.monotonic()
        self._key(now)
        if not self.tray or now < self.retry_icon or (self.added and self.previous == self.view):
            return
        view = self.view
        key = view[0]
        color = (0xFF53E0AA if key == 'live' else 0xFFEB766B if key in ('failed', 'error')
                 else 0xFFB7C5D3 if key in ('wait', 'paused', 'bypass') else 0xFFFFBE57)
        if color not in self.icons:
            self.icons[color] = _icon(self.user, color)
        d = self.data
        d.tip = self._tip(view)
        d.icon = self.icons[color]
        d.flags = 0x87  # NIF_SHOWTIP | NIF_TIP | NIF_ICON | NIF_MESSAGE
        if not self.user.notify(NIM_MODIFY if self.added else NIM_ADD, ct.byref(d)):
            # Explorer can broadcast TaskbarCreated after a DPI change while
            # retaining the old icon. Try its other state before backing off.
            if not self.user.notify(NIM_ADD if self.added else NIM_MODIFY, ct.byref(d)):
                self.retry_icon = now + 2.
                self.previous = None
                return
            self.added = False
        if not self.added:
            self.added = True
            d.version = 4
            self.version4 = bool(self.user.notify(NIM_SETVERSION, ct.byref(d)))
        self.previous = view

    def _menu(self):
        if self.menu_active:
            return
        u, window = self.user, self.window
        point = w.POINT()
        if not u.GetCursorPos(ct.byref(point)):
            return
        menu = u.CreatePopupMenu()
        if not menu:
            return
        self.menu_active = True
        try:
            self._release_key()
            _, _, _, ru, original = self.view
            u.AppendMenuW(menu, 1, 0, f'CinemaMixer · {self.player} ({self.pid})')
            u.AppendMenuW(menu, 0, OPEN, 'Открыть микшер' if ru else 'Open mixer')
            if self.has_panel:
                u.AppendMenuW(menu, 0, HIDE, 'Скрыть микшер' if ru else 'Hide mixer')
            u.AppendMenuW(menu, 0x800, 0, None)
            u.AppendMenuW(menu, 8 if original else 0, SWITCH, 'Оригинал' if ru else 'Original audio')
            u.SetForegroundWindow(window)
            choice = u.TrackPopupMenu(menu, 0x182, point.x, point.y, 0, window, None)
            u.PostMessageW(window, 0, 0, 0)
            if choice in (OPEN, HIDE, SWITCH):
                self.actions.put(choice)
            elif self.added:
                u.notify(NIM_SETFOCUS, ct.byref(self.data))
        finally:
            self.menu_active = False
            u.DestroyMenu(menu)

    def _dispatch(self, window, message, a, b):
        if message == WM_CLOSE:
            self.stopping.set()
            self.user.EndMenu()
            return 0
        if message == WM_TIMER and not self.stopping.is_set():
            self._refresh()
            return 0
        if message == WM_HOTKEY and a == HOTKEY_ID:
            if self.shortcut and self._foreground():
                self.actions.put(OPEN)
            return 0
        if message == CALLBACK and self.added:
            event = b & 0xFFFF
            if self.version4:
                if (b >> 16) & 0xFFFF != self.data.id:
                    return 0
                if event in (0x202, 0x400, 0x401):  # WM_LBUTTONUP, NIN_SELECT, NIN_KEYSELECT
                    self.actions.put(OPEN)
                elif event == 0x7B:  # WM_CONTEXTMENU
                    self._menu()
            elif a == self.data.id:
                if event == 0x202:  # WM_LBUTTONUP
                    self.actions.put(OPEN)
                elif event == 0x205:  # WM_RBUTTONUP
                    self._menu()
            return 0
        if message and message == self.taskbar:
            self.added = False
            self.retry_icon = 0.
            return 0
        return self.user.DefWindowProcW(window, message, a, b)

    def _run(self):
        u = self.user
        name = f'CinemaMixerTray-{id(self):x}'
        registered = False
        try:
            def dispatch(*args):
                try:
                    return self._dispatch(*args)
                except Exception:
                    LOG.exception('Session controls stopped')
                    self.stopping.set()
                    return 0

            proc = ct.WINFUNCTYPE(ct.c_ssize_t, w.HWND, w.UINT, ct.c_size_t, ct.c_ssize_t)(dispatch)
            wc = WindowClass(proc=ct.cast(proc, ct.c_void_p), name=name, module=u.module)
            self.taskbar = u.RegisterWindowMessageW('TaskbarCreated')
            registered = u.RegisterClassW(ct.byref(wc))
            if not registered:
                raise ct.WinError(ct.get_last_error())
            # An unshown top-level window also receives TaskbarCreated if
            # Explorer restarts. A message-only window would miss it.
            self.window = u.CreateWindowExW(0x80, name, None, 0x80000000,
                                            0, 0, 0, 0, None, None, u.module, None)
            if not self.window or not u.SetTimer(self.window, 1, 120, None):
                raise ct.WinError(ct.get_last_error())
            self.data = IconData(size=ct.sizeof(IconData), window=self.window, id=1, message=CALLBACK)
            msg = w.MSG()
            while not self.stopping.is_set() and u.GetMessageW(ct.byref(msg), None, 0, 0) > 0:
                u.DispatchMessageW(ct.byref(msg))
        except Exception:
            LOG.exception('Cannot start session controls')
        finally:
            if self.window:
                u.KillTimer(self.window, 1)
                self._release_key()
                if self.added:
                    u.notify(NIM_DELETE, ct.byref(self.data))
                    self.added = False
                u.DestroyWindow(self.window)
                self.window = None
            for icon in self.icons.values():
                if icon:
                    u.DestroyIcon(icon)
            self.icons.clear()
            if registered:
                u.UnregisterClassW(name, u.module)


def create(pid, player, ru):
    controls = Controls(pid, player, ru)
    try:
        controls.start()
    except (AttributeError, OSError, RuntimeError):
        LOG.warning('Session controls unavailable')
    return controls
