"""Explicit shortcuts for the Windows desktop client. Does not poll clipboard contents."""
import ctypes as C
from ctypes import wintypes as W
import os, re, sys, time, threading
from pathlib import Path

WINDOWS = sys.platform == 'win32'
if WINDOWS:
    u=C.WinDLL("user32",use_last_error=True)
    k=C.WinDLL("kernel32",use_last_error=True)
    P=C.c_void_p
    def bind(lib,n,r,*args):
        f=getattr(lib,n);f.argtypes=args;f.restype=r;return f
    front=bind(u,'GetForegroundWindow',P)
    getowner=bind(u,'GetClipboardOwner',P)
    getpid=bind(u,'GetWindowThreadProcessId',W.DWORD,P,C.POINTER(W.DWORD))
    seq=bind(u,'GetClipboardSequenceNumber',W.DWORD)
    wndtext=bind(u,'GetWindowTextW',C.c_int,P,W.LPWSTR,C.c_int)
    proc=bind(k,'OpenProcess',P,W.DWORD,W.BOOL,W.DWORD)
    imagename=bind(k,'QueryFullProcessImageNameW',W.BOOL,P,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD))
    close=bind(k,'CloseHandle',W.BOOL,P)
    mutex=bind(k,'CreateMutexW',P,P,W.BOOL,W.LPCWSTR)
    getkey=bind(u,'GetAsyncKeyState',C.c_short,C.c_int)
    class KEY(C.Structure):
        _fields_=[('vk',W.WORD),('scan',W.WORD),('flags',W.DWORD),('time',W.DWORD),('extra',C.c_size_t)]
    class DATA(C.Union):
        _fields_=[('key',KEY),('unused',C.c_byte*(32 if C.sizeof(P)==8 else 24))]
    class INPUT(C.Structure):
        _fields_=[('type',W.DWORD),('data',DATA)]
    send=bind(u,'SendInput',W.UINT,W.UINT,C.POINTER(INPUT),C.c_int)
    ole=C.OleDLL('ole32')
    oleaut=C.WinDLL('oleaut32')
    bstrfree=bind(oleaut,'VariantClear',C.c_long,P)
    alloc_string=bind(oleaut,'SysAllocString',P,W.LPCWSTR)
    free_string=bind(oleaut,'SysFreeString',None,P)

def unique():
    if not WINDOWS:return True
    global _mu
    _mu=mutex(None,False,'Local\\FolioPortable_v1')
    return _mu and C.get_last_error()!=183

def _pid(h):
    d=W.DWORD()
    getpid(h,C.byref(d));return d.value

def process_name(h):
    if not WINDOWS or not h:return ''
    p=proc(0x1000,False,_pid(h))
    if not p:return ''
    try:
        s=C.create_unicode_buffer(2048);n=W.DWORD(len(s))
        if imagename(p,0,s,C.byref(n)):
            return Path(s.value).name.lower()
        return ''
    finally:close(p)

def supported(h):
    return process_name(h) in ('codex.exe','chatgpt.exe','openai.chatgpt.exe','chatgpt.desktop.exe')

def _chord(h,*codes):
    if not supported(h) or h!=front():return False
    keys=[INPUT(1,DATA(key=KEY(i,0,flag,0,0))) for flag,items in [(0,codes),(2,reversed(codes))] for i in items]
    n=len(keys)
    return send(n,(INPUT*n)(*keys),C.sizeof(INPUT))==n

def _copy(tk,h,link=False,timeout=1.05):
    old=seq()
    if not _chord(h,*([17,18,76] if link else [17,67])):return ''
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        time.sleep(.022)
        if h!=front() or not supported(h):return ''
        current=seq()
        if old==current:continue
        o=getowner()
        # The clipboard may change in another application while Ctrl+C is pending.
        owner_pid=_pid(o) if o else 0
        if not owner_pid or owner_pid!=_pid(h):continue
        try:
            value=tk.clipboard_get()
            if value.strip() and seq()==current and front()==h and getowner()==o:
                return value.strip()
        except Exception:pass
    return ''

def listen(events):
    if not WINDOWS:return
    def worker():
        class Message(C.Structure):
            _fields_=[('msg',W.MSG),('padding',W.DWORD)]
        storage=Message()
        msg=storage.msg
        registered=0
        for i,ch in enumerate("DJH",1):
            if not u.RegisterHotKey(None,i,0x4003,ord(ch)):
                events.put(('bad',ch+' ('+str(C.get_last_error())+')'))
            else:
                registered+=1
                events.put(('ready',ch))
        if not registered:return
        while u.GetMessageW(C.byref(msg),None,0,0)>0:
            if msg.message!=0x312:continue
            h=front()
            pressed=time.monotonic()
            for _ in range(100):
                if all(not (getkey(i)&0x8000) for i in (16,17,18,68,74,72,91,92)):break
                time.sleep(.017)
            else:continue
            if h==front():events.put((int(msg.wParam),(h,pressed)))
    threading.Thread(target=worker,daemon=True).start()

def source_label(title, config=None):
    """Map a locally named Dot to the same label without publishing the name."""
    title = title.strip()
    if re.search(r'(?<!\w)dot(?!\w)', title, re.I):
        return 'Dot'
    config = config or Path(__file__).with_name('dot-name.txt')
    try:
        if config.is_file() and not config.is_symlink() and config.stat().st_size <= 256:
            alias = config.read_text(encoding='utf-8-sig').strip()
            if alias and re.search(r'(?<!\w)' + re.escape(alias) + r'(?!\w)', title, re.I):
                return 'Dot'
    except (OSError, UnicodeError):
        pass
    return title or 'ChatGPT'

def capture(tk,h):
    from portable_data import safe_link
    if h!=front() or not supported(h):raise ValueError('请先切换到 ChatGPT 客户端，再选中一段文字。')
    title=C.create_unicode_buffer(240);wndtext(h,title,len(title))
    text=_copy(tk,h)
    if not text:raise ValueError('未识别新选区。请重新划选，或复制后使用手动收藏。')
    if len(text)>200000:raise ValueError('请分段收藏，每段不超过 20 万字。')
    raw=_copy(tk,h,True)
    link=safe_link(raw)
    src=source_label(title.value)
    return dict(Text=text,Link=link,Source=src)

def _method(obj,index,*args):
    addr=C.cast(obj,C.POINTER(C.POINTER(P)))[0][index]
    return C.WINFUNCTYPE(C.c_long,P,*args)(addr)

def _release(x):
    if x:_method(x,2)(x)

def _field(el,i):
    value=(C.c_ulonglong*3)()
    try:
        if _method(el,10,C.c_int,P)(el,i,C.byref(value))!=0:return None
        vt=value[0]&65535
        if vt in (3,19):return value[1]&0xffffffff
        if vt==11:return bool(value[1]&65535)
        if vt==8:return C.wstring_at(value[1]) if value[1] else ''
    finally:bstrfree(C.byref(value))

def _find_field(label, automation_id, help_text):
    """Reject composers and application-wide search, even if their hint mentions Find."""
    hint=' '.join((label,automation_id,help_text)).casefold()
    if re.search(r'composer|prompt|message.input|发消息|发送消息|输入消息|搜索聊天|搜索对话|全局搜索|search (?:all |your )?(?:chats|conversations|history)|global.search',hint):
        return False
    return bool(re.search(r'查找|尋找|搜索本页|在(?:当前)?(?:页面|页|对话|聊天)中搜索|\bfind\b|find[-_]?in[-_]?(?:page|chat|conversation)|search (?:in |this )(?:page|chat|conversation)\b|ページ内検索',hint))

def _try_find(h,term,stop):
    import uuid
    # Windows UI Automation. Read only the focused edit's role, labels and process.
    # Use ValuePattern on that particular Find edit; never type or press Enter.
    obj=P()
    def guid(s):return (C.c_ubyte*16).from_buffer_copy(uuid.UUID(s).bytes_le)
    ole.CoInitializeEx(None,0)
    try:
        ole.CoCreateInstance(C.byref(guid('ff48dba4-60ef-4201-aa87-54103eef594e')),None,1,
            C.byref(guid('30cbe57d-d9d0-452a-ab13-7ac5ac4825ee')),C.byref(obj))
        if not obj:return False
        end=time.monotonic()+2.25
        for _ in range(21):
            time.sleep(.1)
            if stop.is_set() or front()!=h or time.monotonic()>end:return False
            el=P();pat=P()
            try:
                if _method(obj,8,P)(obj,C.byref(el))!=0 or not el:continue
                if _field(el,30003)!=50004 or _field(el,30019)!=False or _field(el,30002)!=_pid(h):continue
                if not _find_field(*(str(_field(el,f) or '') for f in (30005,30011,30013))):continue
                # GetCurrentPatternAs requests the typed IUIAutomationValuePattern interface.
                iid=guid('a94cd8b1-0844-4cd6-9d2d-640537ab39e9')
                if _method(el,14,C.c_int,P,P)(el,10002,C.byref(iid),C.byref(pat))!=0 or not pat:continue
                if not _field(el,30008) or stop.is_set() or h!=front() or time.monotonic()>end:return False
                bstr=alloc_string(term)
                try:return bool(bstr) and not stop.is_set() and h==front() and _method(pat,3,P)(pat,bstr)==0 and _field(el,30045)==term
                finally:free_string(bstr)
            finally:_release(pat);_release(el)
    finally:_release(obj);ole.CoUninitialize()
    return False

def locate(tk,c,events,here=None,stop=None):
    from portable_data import safe_link
    addr=safe_link(c.get('Link',''))
    term=c.get('Anchor','')
    stop=stop or threading.Event()
    if not term or len(term)>180 or any(ord(i)<32 for i in term):return False
    def finish(ok,why):
        if not stop.is_set():events.put(('located',(stop,ok,term,why)))
    if WINDOWS and addr.lower().startswith('https:') and (here is None or not supported(here)):
        import web_jump
        if here is not None and (here!=front() or not web_jump.browser(here)):
            return False
        initial=front()
        if here is None:
            os.startfile(addr)
        def progress(msg):
            if not stop.is_set():events.put(('progress',(stop,msg)))
        def web():
            try:finish(*web_jump.locate(addr,term,initial,stop,progress,here))
            except Exception:finish(False,'网页定位失败，已停止查找')
        threading.Thread(target=web,daemon=True).start()
        return True
    def find(h):
        if stop.is_set():return
        if not WINDOWS or h!=front() or not _chord(h,17,70):
            finish(False,'窗口已切换或无法调用查找');return
        events.put(('progress',(stop,'已请求在当前对话中查找')))
        def work():
            try:found=_try_find(h,term,stop)
            except Exception:found=False
            finish(found,'已填入查找框，需目视确认高亮' if found else '未识别到可写的对话查找框')
        threading.Thread(target=work,daemon=True).start()
    if here is not None:
        if not WINDOWS or here!=front() or not supported(here):return False
        find(here);return True
    if here is None:
        if not addr:return False
        if not WINDOWS or not addr.lower().startswith('codex:'):
            if addr.startswith('https://'):
                import webbrowser
                webbrowser.open(addr)
            elif sys.platform=='darwin':
                import subprocess
                subprocess.Popen(['open',addr])
            return False
        initial=front()
        os.startfile(addr)
        expires=time.monotonic()+5.5
        def verify(seen=None,attempt=0):
            if stop.is_set():return
            try:
                h=front()
                if time.monotonic()>=expires or attempt>=4:
                    finish(False,'无法核对已打开的对话');return
                if (seen and seen!=h) or (not supported(h) and h!=initial):
                    finish(False,'窗口已切换，已停止定位');return
                if not supported(h):
                    tk.after(240,verify);return
                value=safe_link(_copy(tk,h,True,timeout=.60))
                if value==addr and front()==h:
                    events.put(('progress',(stop,'已核对原对话链接')))
                    find(h);return
                tk.after(470,verify,h,attempt+1)
            except Exception:
                finish(False,'读取对话链接失败')
        tk.after(600,verify)
    return True
