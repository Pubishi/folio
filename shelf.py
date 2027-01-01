"""Folio's drawn library list. Paint only visible rows, even for large archives."""
import datetime as dt
import tkinter as tk
from tkinter import font, ttk

from display import FACE, px

GREEN = '#106856'
INK = '#1d332e'
MUTED = '#546d65'
BG = '#f4f7f5'
SAGE = '#ddefe6'
LINE = '#dce5e0'


def rounded(canvas, box, radius, fill, outline=''):
    x, y, r, b = box
    d = radius
    points = [x+d, y, r-d, y, r, y, r, y+d, r, b-d, r, b,
              r-d, b, x+d, b, x, b, x, b-d, x, y+d, x, y]
    return canvas.create_polygon(points, smooth=True, splinesteps=12, fill=fill, outline=outline)


def mark(parent, size=32):
    c = tk.Canvas(parent, width=px(size), height=px(size), background=parent['bg'],
                  borderwidth=0, highlightthickness=0)
    u = lambda *v: tuple(round(px(size)*x/32) for x in v)
    rounded(c, u(0, 0, 32, 32), px(8), GREEN)
    rounded(c, u(7, 8, 21, 25), px(2), '#84c9af')
    rounded(c, u(10, 6, 25, 23), px(2), 'white')
    c.create_polygon(*u(18, 6, 22, 6, 22, 15, 20, 13, 18, 15), fill='#e29b49')
    c.create_line(*u(13, 18, 21, 18), fill=GREEN, width=max(1, px(1)))
    return c


def vignette(parent):
    """Small bookmark illustration, in the same coordinate space as the UI."""
    c = tk.Canvas(parent, width=px(176), height=px(103), background='white',
                  borderwidth=0, highlightthickness=0)

    def line(coords, color, width=1):
        c.create_line(*px(coords), fill=color, capstyle='round', width=px(width))

    c.create_oval(*px((24, 86, 153, 98)), fill='#edf4f0', outline='')
    c.create_polygon(*px((45, 24, 87, 13, 106, 79, 64, 89)),
                     fill='#b3dbc9', outline='#78b19a', width=px(1))
    c.create_polygon(*px((84, 22, 133, 32, 120, 87, 72, 78)),
                     fill='#e5f2eb', outline='#9ac3b1', width=px(1))
    rounded(c, px((62, 11, 119, 90)), px(7), GREEN)
    rounded(c, px((66, 10, 122, 86)), px(6), 'white', GREEN)
    rounded(c, px((66, 11, 73, 85)), px(3), '#ddefe6')
    for y, end in ((32, 94), (42, 110), (51, 107), (60, 99), (70, 105)):
        line((80, y, end, y), '#93bdae' if y != 32 else GREEN, 2)
    c.create_polygon(*px((101, 10, 114, 10, 114, 33, 107.5, 28, 101, 33)), fill='#e8a351')
    for x, y, d, color in ((33, 45, 7, GREEN), (143, 15, 5, '#e8a351'), (136, 62, 4, '#81b4a2')):
        line((x-d, y, x+d, y), color, 2)
        line((x, y-d, x, y+d), color, 2)
    return c


def fit(text, face, width):
    """Elide by rendered width instead of counting Chinese or Latin characters."""
    if not text or width <= 0:
        return ''
    if face.measure(text) <= width:
        return text
    lo, hi = 0, len(text)
    room = width - face.measure('…')
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if face.measure(text[:mid]) <= room:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + '…'


def local_time(clip):
    return dt.datetime.fromisoformat(clip['Created'][:26] + '+00:00').astimezone()


def excerpt(clip):
    title = ' '.join(clip['Title'][:180].split())
    raw = ' '.join(clip['Text'][:400].split())
    note = ' '.join(clip['Note'][:160].split())
    if note:
        return title or raw, '笔记  ·  ' + note
    if not title or raw.startswith(title.rstrip('…')):
        # Avoid showing the first line twice for automatically generated titles.
        return '', raw
    return title, raw


class Shelf(tk.Frame):
    def __init__(self, parent, select, jump):
        super().__init__(parent, bg=BG)
        self.select, self.jump = select, jump
        self.rows, self.ids = [], {}
        self.has_clips = False
        self.index = self.hover = -1
        self.row_h = px(96)
        self.title_font = font.Font(self, family=FACE, size=11, weight='bold')
        self.small = font.Font(self, family=FACE, size=9)
        self.normal = font.Font(self, family=FACE, size=10)
        self.view = c = tk.Canvas(self, width=1, height=1, bg=BG, borderwidth=0,
                                  highlightthickness=0, takefocus=True, cursor='arrow')
        self.scroll = ttk.Scrollbar(self, orient='vertical', command=self.yview)
        c.pack(side='left', expand=True, fill='both')
        c.configure(yscrollcommand=self.scroll.set, yscrollincrement=px(12))
        c.bind('<Configure>', lambda e: self.layout())
        c.bind('<Motion>', self.motion)
        c.bind('<Leave>', lambda e: self.set_hover(-1))
        c.bind('<Button-1>', self.clicked)
        c.bind('<Double-Button-1>', self.open_item)
        c.bind('<Return>', lambda e: self.jump() if self.rows else None)
        c.bind('<MouseWheel>', lambda e: self.wheel(-1 if e.delta > 0 else 1))
        for button, direction in ((4, -1), (5, 1)):
            c.bind(f'<Button-{button}>', lambda e, d=direction: self.wheel(d))
        for key, delta in [('Down', 1), ('Up', -1), ('Prior', -5), ('Next', 5),
                           ('Home', -50000), ('End', 50000)]:
            c.bind('<'+key+'>', lambda e, n=delta: self.step(n))
        for key in ('<FocusIn>', '<FocusOut>'):
            c.bind(key, lambda e: self.paint())

    def wheel(self, direction):
        self.yview('scroll', direction * 5, 'units')
        return 'break'

    def yview(self, *args):
        self.view.yview(*args)
        self.hover = -1
        self.paint()

    def replace(self, rows, selected):
        self.rows = rows
        self.ids = {c['Id']: i for i, c in enumerate(rows)}
        self.index = self.ids.get(selected, 0 if rows else -1)
        self.hover = -1
        self.layout()

    def layout(self):
        height = max(1, self.view.winfo_height())
        total = len(self.rows) * self.row_h
        if height < total and not self.scroll.winfo_manager():
            self.scroll.pack(side='right', fill='y')
        elif height >= total:
            self.scroll.pack_forget()
        self.view.configure(scrollregion=(0, 0, 1, total))
        self.ensure_visible()
        self.paint()

    def ensure_visible(self):
        c = self.view
        if self.index < 0 or c.winfo_height() <= 1:
            return
        top = self.index * self.row_h
        start = c.canvasy(0)
        total = len(self.rows) * self.row_h
        if top < start or c.winfo_height() < self.row_h:
            c.yview_moveto(top / total)
        elif top + self.row_h > start + c.winfo_height():
            c.yview_moveto((top + self.row_h - c.winfo_height() + px(6)) / total)

    def step(self, n):
        self.choose(self.index+n)
        return 'break'

    def choose(self, index):
        if not self.rows:
            return
        index = min(len(self.rows)-1, max(0, index))
        self.index = index
        self.ensure_visible()
        self.paint()
        self.select(self.rows[index])

    def row_at(self, event):
        i = int(self.view.canvasy(event.y) // self.row_h)
        return i if 0 <= i < len(self.rows) else -1

    def clicked(self, event):
        self.view.focus_set()
        i = self.row_at(event)
        if i >= 0:
            self.choose(i)

    def open_item(self, event):
        if self.row_at(event) >= 0:
            self.clicked(event)
            self.jump()

    def motion(self, event):
        self.set_hover(self.row_at(event))

    def set_hover(self, i):
        if self.hover != i:
            self.hover = i
            self.view.configure(cursor='hand2' if i >= 0 else 'arrow')
            self.paint()

    def paint(self):
        c = self.view
        c.delete('all')
        w, h = c.winfo_width(), c.winfo_height()
        if w < px(80):
            return
        if not self.rows:
            c.create_text(w//2, min(h//2, px(62)), anchor='center', font=self.normal,
                          text='暂无匹配结果' if self.has_clips else '收藏的内容会显示在这里', fill=MUTED)
            return
        first = max(0, int(c.canvasy(0)//self.row_h))
        for index in range(first, min(len(self.rows), first+h//self.row_h+2)):
            clip = self.rows[index]
            y = index * self.row_h
            active = index == self.index
            if active or index == self.hover:
                rounded(c, (px(8), y+px(2), w-px(8), y+self.row_h-px(2)), px(10),
                        SAGE if active else '#eaf1ed',
                        GREEN if active and str(c.tk.call('focus')) == str(c) else '')
            elif index+1 != self.index:
                c.create_line(px(20), y+self.row_h, w-px(20), y+self.row_h, fill=LINE)
            x, room = px(22), w-px(44)
            label, body = excerpt(clip)
            headline = fit(label or body, self.title_font, room)
            if not label:
                body = body[len(headline.rstrip('…')):].lstrip()
            c.create_text(x, y+px(22), anchor='w', text=headline, fill=INK, font=self.title_font)
            if body:
                c.create_text(x, y+px(47), anchor='w', text=fit(body, self.normal, room),
                              fill=MUTED, font=self.normal)
            kind = clip['Kind']
            color = {'收藏': GREEN, '稍后读': '#855711', '灵感': '#67519c'}[kind]
            cy = y+px(72)
            if clip['Read']:
                c.create_text(x, cy, anchor='w', text='已读', fill=MUTED, font=self.small)
                x += self.small.measure('已读')+px(9)
            else:
                c.create_oval(x, cy-px(3), x+px(6), cy+px(3), fill=color, outline='')
                x += px(11)
            c.create_text(x, cy, anchor='w', text=kind, fill=color, font=self.small)
            x += self.small.measure(kind)+px(12)
            local = local_time(clip)
            date = local.strftime('%m/%d' if local.year == dt.date.today().year else '%Y/%m/%d')
            right = w-px(22)
            title = clip['Project'] or clip['Source'] or '手动收藏'
            c.create_text(x, cy, anchor='w', text=fit(title[:80], self.small,
                          right-x-self.small.measure(date)-px(8)), fill=MUTED, font=self.small)
            c.create_text(right, cy, anchor='e', text=date, fill=MUTED, font=self.small)
