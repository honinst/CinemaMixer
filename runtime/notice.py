"""Short, click-through DirectShow notifications. Never activate the player or panel."""
import ctypes as ct
from ctypes import wintypes as w
import os
import time


class Transitions:
    """Debounce short buffer stalls, coalesce seeks and suppress repeated notices."""
    def __init__(self):
        self.shown = self.candidate = None
        self.since = self.end = 0.
        self.sent = -100.

    def event(self, key, generation, now):
        if not generation or key in ('offline','wait','paused'):
            self.candidate = None
            if not generation:
                self.shown = None
            return False
        group = 'preparing' if key in ('start','pending','locking') else key
        value = (generation, group)
        if self.candidate != value:
            self.candidate, self.since = value, now
        delay = .3 if group in ('live','bypass','error','failed') else .8
        if self.shown == value or now-self.since < delay or now-self.sent < 1.8:
            return False
        self.shown, self.sent, self.end = value, now, now+1.35
        return True


class Notice:
    def __init__(self, pid):
        self.pid = pid
        self.timing = Transitions()
        self.window = self.image = None
        self.owner = None
        self.ru = False
        self.shortcut = False
        self.tray_available = False
        self.hint_shown = False
        self.user = ct.WinDLL('user32')
        self.gdi = ct.WinDLL('gdi32')
        self._prepare()

    def _prepare(self):
        u, g = self.user, self.gdi
        handle, i, s = w.HANDLE, ct.c_int, w.LPCWSTR
        def bind(dll, name, ret, *args):
            f = getattr(dll,name)
            f.restype, f.argtypes = ret, args
        bind(u,'GetForegroundWindow',handle)
        bind(u,'GetWindowThreadProcessId',w.DWORD,handle,ct.POINTER(w.DWORD))
        bind(u,'GetClientRect',i,handle,ct.POINTER(w.RECT))
        bind(u,'ClientToScreen',i,handle,ct.POINTER(w.POINT))
        bind(u,'CreateWindowExW',handle,w.DWORD,s,s,w.DWORD,i,i,i,i,handle,handle,handle,handle)
        bind(u,'DestroyWindow',i,handle)
        bind(u,'SetWindowPos',i,handle,handle,i,i,i,i,w.UINT)
        bind(u,'SetLayeredWindowAttributes',i,handle,w.DWORD,ct.c_ubyte,w.DWORD)
        bind(u,'GetDC',handle,handle)
        bind(u,'ReleaseDC',i,handle,handle)
        bind(u,'DrawTextW',i,handle,s,i,ct.POINTER(w.RECT),w.UINT)
        bind(u,'SendMessageW',ct.c_ssize_t,handle,w.UINT,ct.c_size_t,ct.c_ssize_t)
        bind(u,'PeekMessageW',i,ct.POINTER(w.MSG),handle,w.UINT,w.UINT,w.UINT)
        bind(u,'DispatchMessageW',ct.c_ssize_t,ct.POINTER(w.MSG))
        bind(g,'CreateCompatibleDC',handle,handle)
        bind(g,'CreateCompatibleBitmap',handle,handle,i,i)
        bind(g,'SelectObject',handle,handle,handle)
        bind(g,'DeleteObject',i,handle)
        bind(g,'DeleteDC',i,handle)
        bind(g,'SetTextColor',w.DWORD,handle,w.DWORD)
        bind(g,'SetBkMode',i,handle,i)
        bind(g,'CreateFontW',handle,*([i]*13),s)
        bind(g,'CreateSolidBrush',handle,w.DWORD)
        bind(u,'FillRect',i,handle,ct.POINTER(w.RECT),handle)

    def _draw(self, text, width, live):
        u,g = self.user,self.gdi
        display = u.GetDC(None)
        dc = g.CreateCompatibleDC(display)
        bitmap = g.CreateCompatibleBitmap(display,width,38)
        u.ReleaseDC(None,display)
        font = g.CreateFontW(-16,0,0,0,500,0,0,0,1,0,0,4,0,'Segoe UI')
        brush = g.CreateSolidBrush(0x281F18)
        accent = g.CreateSolidBrush(0xB8DD55 if live else 0x54B7FF)
        try:
            if not dc or not bitmap or not font:
                raise OSError('GDI unavailable')
            g.SelectObject(dc,bitmap)
            g.SelectObject(dc,font)
            u.FillRect(dc,ct.byref(w.RECT(0,0,width,38)),brush)
            u.FillRect(dc,ct.byref(w.RECT(0,0,4,38)),accent)
            g.SetBkMode(dc,1)
            g.SetTextColor(dc,0xF7F5F1)
            u.DrawTextW(dc,text,-1,ct.byref(w.RECT(15,0,width-9,38)),0x8824)
            return bitmap
        finally:
            g.DeleteDC(dc)
            for obj in (brush,accent,font):
                if obj:
                    g.DeleteObject(obj)

    def _show(self, owner, text, live):
        u = self.user
        rect, pt = w.RECT(), w.POINT(18,18)
        if not u.GetClientRect(owner,ct.byref(rect)) or not u.ClientToScreen(owner,ct.byref(pt)):
            return
        if rect.right < 290 or rect.bottom < 150:
            return
        width = min(rect.right-36, max(246,24+len(text)*9))
        # TOOLWINDOW | LAYERED | NOACTIVATE | TRANSPARENT. Only this process
        # owns the STATIC window. No hooks, input capture or cross-process UI.
        self.window = u.CreateWindowExW(0x080800a0,'STATIC','',0x8000000e,
                                      pt.x,pt.y,width,38,None,None,None,None)
        if not self.window:
            return
        self.owner = owner
        self.image = self._draw(text,width,live)
        u.SendMessageW(self.window,0x172,0,self.image)  # STM_SETIMAGE
        u.SetLayeredWindowAttributes(self.window,0,236,2)
        if u.GetForegroundWindow()==owner:
            u.SetWindowPos(self.window,-1,pt.x,pt.y,width,38,0x0050)

    def update(self,key,gen,message,delay):
        now = time.monotonic()
        u = self.user
        if self.window:
            if u.GetForegroundWindow()!=self.owner or now>=self.timing.end or key in ('wait','offline','paused'):
                self.close()
            else:
                msg=w.MSG()
                for _ in range(8):
                    if not u.PeekMessageW(ct.byref(msg),self.window,0,0,1):
                        break
                    u.DispatchMessageW(ct.byref(msg))
        if not self.timing.event(key,gen,now):
            return
        owner = u.GetForegroundWindow()
        pid = w.DWORD()
        if not owner or not u.GetWindowThreadProcessId(owner,ct.byref(pid)) or pid.value != self.pid:
            return
        self.close()
        text = 'CinemaMixer  ·  ' + message
        if key=='live' and delay:
            text += f'  {delay:+d} ms'
        if key == 'live' and (self.shortcut or self.tray_available) and not self.hint_shown:
            if self.shortcut:
                hint = 'Микшер Ctrl+Alt+M' if self.ru else 'Mixer Ctrl+Alt+M'
            else:
                hint = 'Микшер в трее' if self.ru else 'Mixer in system tray'
            text += '  ·  ' + hint
            self.hint_shown = True
        self._show(owner,text,key=='live')

    def close(self):
        if self.window:
            self.user.DestroyWindow(self.window)
            self.window = None
        if self.image:
            self.gdi.DeleteObject(self.image)
            self.image = None


def create(pid, player):
    if (player in ('potplayer','mpc-hc','mpc-be') and
            os.getenv('CINEMAMIXER_OSD','1') != '0'):
        try:
            return Notice(pid)
        except (OSError, AttributeError):
            return None
    return None
