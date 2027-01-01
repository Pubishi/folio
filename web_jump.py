"""Local, user-initiated navigation inside a verified ChatGPT browser document."""
import ctypes as C
import time
import uuid
from contextlib import ExitStack, contextmanager

import desktop as win
from portable_data import safe_link

P = C.c_void_p
INT = C.c_int
VALUE = (10002, 'a94cd8b1-0844-4cd6-9d2d-640537ab39e9')
TEXT = (10014, '32eba289-3583-42c9-9c59-3b6d9a1e9b6a')
SCROLL = (10004, '88f4d42a-e881-459d-a77c-73bbbb7e02dc')


def browser(hwnd):
    return win.process_name(hwnd) in ('msedge.exe', 'chrome.exe')


def same_chat(url, expected):
    current = safe_link(url)
    return (current.lower().startswith('https://') and
            current.partition('#')[0].rstrip('/') == expected.partition('#')[0].rstrip('/'))


def guid(s):
    return (C.c_ubyte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)


class Variant(C.Structure):
    _fields_ = [('vt', C.c_ushort), ('reserved', C.c_ushort * 3),
                ('number', INT), ('rest', C.c_byte * (2 * C.sizeof(P) - 4))]


@contextmanager
def automation():
    obj = P()
    win.ole.CoInitializeEx(None, 0)
    try:
        win.ole.CoCreateInstance(C.byref(guid('ff48dba4-60ef-4201-aa87-54103eef594e')),
                                 None, 1, C.byref(guid('30cbe57d-d9d0-452a-ab13-7ac5ac4825ee')),
                                 C.byref(obj))
        if not obj:
            raise OSError('UI Automation unavailable')
        yield obj
    finally:
        win._release(obj)
        win.ole.CoUninitialize()


class Handles(ExitStack):
    """Release each UIA interface on the thread that acquired it."""
    def get(self, obj, index, types=(), args=()):
        out = P()
        if obj and win._method(obj, index, *types, P)(obj, *args, C.byref(out)) == 0 and out:
            self.callback(win._release, out)
            return out

    def pattern(self, obj, spec):
        return self.get(obj, 14, (INT, P), (spec[0], C.byref(guid(spec[1]))))

    def document(self, ui, hwnd):
        window = self.get(ui, 6, (P,), (hwnd,))  # ElementFromHandle
        value = Variant(vt=3, number=50030)  # VT_I4, UIA_DocumentControlTypeId
        condition = self.get(ui, 23, (INT, Variant), (30003, value))
        if window and condition:
            # The first outer Document, never traverse frames looking for a matching URL.
            return self.get(window, 5, (INT, P), (4, condition))


def matches(doc, addr):
    if not doc or win._field(doc, 30022) is not False:
        return False
    with Handles() as handles:
        value = handles.pattern(doc, VALUE)
        raw = P()
        if value and win._method(value, 4, P)(value, C.byref(raw)) == 0 and raw:
            try:
                url = C.wstring_at(raw)
            finally:
                win.bind(C.WinDLL('oleaut32'), 'SysFreeString', None, P)(raw)
            if url:
                return same_chat(url, addr)
    return same_chat(win._field(doc, 30045) or win._field(doc, 30093), addr)


def find_text(handles, content, term, backward=False):
    lib = C.WinDLL('oleaut32')
    string = win.bind(lib, 'SysAllocString', P, C.c_wchar_p)(term)
    if not string:
        raise MemoryError()
    try:
        return handles.get(content, 8, (P, INT, INT), (string, backward, 0))
    finally:
        win.bind(lib, 'SysFreeString', None, P)(string)


def same_range(a, b):
    result = INT()
    return bool(a and b and not win._method(a, 4, P, P)(a, b, C.byref(result)) and result.value)


def exact(hit, term):
    """A recycled range can still compare equal while pointing at different text."""
    raw = P()
    limit = len(term.encode('utf-16-le')) // 2 + 1
    if not hit or win._method(hit, 12, INT, P)(hit, limit, C.byref(raw)) or not raw:
        return False
    try:
        return C.wstring_at(raw) == term
    finally:
        win.bind(C.WinDLL('oleaut32'), 'SysFreeString', None, P)(raw)


def rectangles(array):
    lib = C.WinDLL('oleaut32')
    size = INT()
    data = P()
    if not array or win.bind(lib, 'SafeArrayGetUBound', INT, P, INT, P)(array, 1, C.byref(size)):
        return ()
    if not 3 <= size.value < 4096 or win.bind(lib, 'SafeArrayAccessData', INT, P, P)(array, C.byref(data)):
        return ()
    try:
        return tuple((C.c_double * (size.value + 1)).from_address(data.value))
    finally:
        win.bind(lib, 'SafeArrayUnaccessData', INT, P)(array)


def bounds(element):
    value = (C.c_ulonglong * 3)()
    try:
        if win._method(element, 10, INT, P)(element, 30001, C.byref(value)) or value[0] & 65535 != 0x2005:
            return ()
        return rectangles(value[1])
    finally:
        win.bstrfree(C.byref(value))


def positions(hit):
    boxes = P()
    try:
        return () if win._method(hit, 10, P)(hit, C.byref(boxes)) else rectangles(boxes)
    finally:
        if boxes:
            win.bind(C.WinDLL('oleaut32'), 'SafeArrayDestroy', INT, P)(boxes)


def in_view(view, rect):
    if len(view) != 4 or len(rect) < 4:
        return False
    x, y, width, height = view
    left, top, w, h = rect[:4]
    return (w > 0 and h > 0 and x < left + w and left < x + width and
            y + height * .08 < top + h / 2 < y + height * .84)


def visible(doc, hit):
    return in_view(bounds(doc), positions(hit))


def next_percent(offset, size, screens):
    """Move in viewport units even as the web page grows or recycles messages."""
    return max(0., min(100., offset + screens * 100 * size / (100 - size)))


def timeline(handles, ui, hit):
    """Find the chat scroll pane from a message, excluding edits and navigation."""
    walker = handles.get(ui, 16)
    node = handles.get(hit, 11)
    for _ in range(48):
        if not node:
            break
        kind = win._field(node, 30003)
        if kind in (50000, 50004, 50030) or win._field(node, 30101) == 'navigation':
            break
        if win._field(node, 30058) or (kind in (50026, 50033, 50025) and
                                     win._field(node, 30005) in ('对话', '對話', 'Conversation')):
            view = bounds(node)
            if len(view) == 4 and view[3] > 120:
                return node
        node = handles.get(walker, 3, (P,), (node,))


def scroll_by(handles, pane, valid, delta):
    scroll = handles.pattern(pane, SCROLL)
    offset, size = C.c_double(), C.c_double()
    if (not scroll or win._method(scroll, 6, P)(scroll, C.byref(offset)) or
            win._method(scroll, 8, P)(scroll, C.byref(size)) or
            not 0 < size.value < 100):
        return False
    percent = next_percent(offset.value, size.value, delta)
    if abs(percent - offset.value) < .001:
        return False
    return valid() and not win._method(scroll, 4, C.c_double, C.c_double)(scroll, -1., percent)


def reveal(handles, pane, hit, valid):
    view = bounds(pane) if pane else ()
    target = positions(hit)
    if len(target) < 4 or target[3] <= 0:
        node = handles.get(hit, 11)
        target = bounds(node) if node else ()
    if len(view) == 4 and view[3] > 0 and len(target) >= 4 and target[3] > 0:
        delta = (target[1] - view[1]) / view[3] - .35
        if scroll_by(handles, pane, valid, delta):
            return
    # Leave room above the match for a sticky header.
    padded = handles.get(hit, 3)  # Clone
    if padded:
        moved = INT()
        if win._method(padded, 14, INT, INT, INT, P)(padded, 0, 3, -4, C.byref(moved)):
            padded = None
    if valid():
        win._method(padded or hit, 19, INT)(padded or hit, True)


def selected(handles, pattern, doc, term):
    ranges = handles.get(pattern, 5)
    count = INT()
    if not ranges or win._method(ranges, 3, P)(ranges, C.byref(count)) or count.value != 1:
        return False
    current = handles.get(ranges, 4, (INT,), (0,))
    # The browser may expose the selected endpoints on a text run instead
    # of its parent. Compare what the user sees, not the provider objects.
    return exact(current, term) and visible(doc, current)


def earlier(handles, content):
    for label in ('正在加载更早的消息', 'Loading earlier messages', 'Loading older messages',
                  '正在載入較早的訊息'):
        marker = find_text(handles, content, label)
        if marker:
            return marker


def conversation(handles, ui, content):
    marker = earlier(handles, content)
    for label in ('你说：', 'ChatGPT 说：', 'You said:', 'ChatGPT said:'):
        if marker:
            break
        marker = find_text(handles, content, label)
    return timeline(handles, ui, marker) if marker else None


def precise_range(handles, ui, pane, pattern, hit, term, valid):
    # Chromium can count embedded controls differently in FindText and Select.
    # In that case resolve offsets relative to the individual static text node.
    if exact(hit, term):
        return hit
    value = Variant(vt=3, number=50020)  # UIA_TextControlTypeId
    condition = handles.get(ui, 23, (INT, Variant), (30003, value))
    nodes = handles.get(pane, 6, (INT, P), (4, condition)) if condition else None
    count = INT()
    if not nodes or win._method(nodes, 3, P)(nodes, C.byref(count)):
        return None
    for i in range(min(count.value, 2400)):
        if i % 32 == 0 and not valid():
            break
        with Handles() as row:
            node = row.get(nodes, 4, (INT,), (i,))
            if not node or term not in (win._field(node, 30005) or ''):
                continue
            segment = row.get(pattern, 4, (P,), (node,))
            if segment:
                local = find_text(handles, segment, term)
                if exact(local, term):
                    return local


def locate(addr, term, initial, stop, progress, here=None):
    """Only inspect rendered messages locally. Never type into the page or build a text URL."""
    if not safe_link(addr) or not addr.lower().startswith('https:') or not term:
        return False, '未识别的对话地址或短句'
    deadline = time.monotonic() + 38
    seen, verified, previous = here, None, ''
    pages = attempts = idle = 0
    pane = None
    forward = False
    changed = (False, '窗口已切换，已停止定位')
    with automation() as ui, Handles() as retained:
        while not stop.wait(.09 if pages else .16) and time.monotonic() < deadline:
            h = win.front()
            if not seen and (not h or h == initial and not here):
                continue
            if seen and seen != h or not browser(h):
                return changed
            seen = h
            with Handles() as handles:
                doc = handles.document(ui, h)
                if not matches(doc, addr):
                    if verified is not None:
                        return False, '对话已切换，已停止定位'
                    if here:
                        return False, '未能核对当前网页的对话地址'
                    if not previous:
                        previous = '等待浏览器提供当前对话地址'
                        progress(previous)
                    continue
                if verified is None:
                    verified = time.monotonic()
                    progress('已核对网页对话，等待正文加载')
                if not here and time.monotonic() - verified < 1:
                    continue
                def valid():
                    return (not stop.is_set() and win.front() == h and
                            matches(doc, addr) and not stop.is_set() and win.front() == h)
                pattern = handles.pattern(doc, TEXT)
                content = handles.get(pattern, 7)
                if not content:
                    continue
                if not pane:
                    pane = conversation(retained, ui, content)
                # RangeFromChild restricts matches to messages, not chat titles or drafts.
                body = handles.get(pattern, 4, (P,), (pane,)) if pane else None
                hit = find_text(handles, body, term) if body else None
                if not hit:
                    if pane and body and pages < 150:
                        # Removing the loading marker does not mean the first
                        # message is on screen. Finish scrolling up before
                        # checking the messages the browser had unloaded.
                        moved = scroll_by(handles, pane, valid, 1.8 if forward else -2.2)
                        pages += 1
                        idle = 0 if moved else idle+1
                        if not forward and idle >= 2 and not earlier(handles, content):
                            forward, idle = True, 0
                        elif forward and idle >= 4 and time.monotonic() - verified >= 6:
                            return False, '页面中的定位短句尚未匹配'
                        if pages == 1 or pages % 5 == 0:
                            progress(('复查已加载的消息' if forward else '加载更早的消息')+'  ·  '+str(pages))
                        stop.wait(.09 if moved else .23)
                    elif time.monotonic() - verified >= 6:
                        return False, '页面中的定位短句尚未匹配'
                    continue
                if not same_range(hit, find_text(handles, body, term, True)):
                    return False, '短句重复，请在编辑中换一段独特原文'
                if not valid():
                    return changed
                if attempts >= 9:
                    return False, '浏览器未能确认显示原句'
                attempts += 1
                hit = precise_range(handles, ui, pane, pattern, hit, term, valid)
                if not hit:
                    progress('页面文字已变化，重新匹配')
                    stop.wait(.25)
                    continue
                if not visible(doc, hit):
                    progress('调整原句在阅读区的位置')
                    reveal(handles, pane, hit, valid)
                    stop.wait(.52)
                    continue  # Reacquire the range after layout changes, before selecting.
                if not valid() or not exact(hit, term) or win._method(hit, 16)(hit):
                    continue
                # A new tab may restore its own scroll position several seconds
                # after displaying the messages. Highlight immediately, then
                # check through the initial layout pass. Same-tab retries are fast.
                settle = max(time.monotonic() + 1.25, verified + (0 if here else 13))
                while time.monotonic() < settle:
                    if stop.wait(.45) or not valid():
                        return changed
                    if not exact(hit, term) or not visible(doc, hit):
                        progress('复查时原句位置已变化')
                        pane = None
                        break
                else:
                    if selected(handles, pattern, doc, term):
                        return True, '已滚动到原句并选中。'
                    if attempts >= 3:
                        return False, '已定位到原句，请目视确认高亮'
                    progress('已定位到原句，重新核对高亮')
    return False, '未能自动定位网页原句' if verified is not None else '未能核对网页对话地址'
