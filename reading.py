"""Window chrome, navigation and reading controls for the desktop app."""
import tkinter as tk
from tkinter import ttk, font

import desktop
import display as ui
from display import FACE as F, px, wrap
from shelf import GREEN, INK, MUTED, BG, SAGE, LINE, Shelf, fit, local_time, mark, vignette

KINDS = ['全部', '收藏', '稍后读', '灵感']


def trim(text, n=34):
    s = ' '.join(text.split())
    return s[:n]+('…' if len(s) > n else '')


def btn(parent, caption, command, primary=False, light=False):
    bg = GREEN if primary else (parent['bg'] if light else '#eaf2ee')
    b = tk.Button(parent, text=caption, command=command, bg=bg,
                  fg='white' if primary else INK, activebackground='#0e5043' if primary else SAGE,
                  activeforeground='white' if primary else GREEN,
                  relief='flat', bd=0, cursor='hand2', highlightthickness=0,
                  font=(F, 10, 'bold' if primary else 'normal'), padx=px(12), pady=px(7))
    b.bind('<Return>', lambda e: b.invoke())
    b.bind('<FocusIn>', lambda e: b.configure(underline=0))
    b.bind('<FocusOut>', lambda e: b.configure(underline=-1))
    return b


def label(p, s='', size=10, fg=INK, bold=False, **kw):
    return tk.Label(p, text=s, font=(F, size, 'bold' if bold else 'normal'),
                    bg=p['bg'], fg=fg, anchor='w', **kw)


def make_text(p, h=4, size=11):
    return tk.Text(p, height=h, width=10, font=(F, size+1), wrap='word', bg='white',
                   fg=INK, relief='flat', padx=px(10), pady=px(8), spacing2=px(5),
                   spacing3=px(4), highlightthickness=px(1), highlightbackground=LINE,
                   highlightcolor=GREEN, selectbackground='#c4e4d6', selectforeground=INK,
                   undo=True)


def rule(parent, **pack):
    tk.Frame(parent, bg=LINE, height=px(1)).pack(fill='x', **pack)


def hint_label(parent, message, size=10):
    return wrap(label(parent, message, size, MUTED, justify='left', wraplength=px(490)))


class LibraryView:
    """The host supplies the storage, clipboard and client actions."""

    def build_views(self, width, height):
        self.short = height < px(525)
        self.low = height < px(390)
        self.focus_mode = False
        self.active_tab = 0
        self.reader = None
        self._resetting = False
        self._header(width)
        foot = tk.Frame(self.w, bg='#f8faf9', padx=px(18), pady=px(2 if self.short else 6))
        foot.pack(fill='x', side='bottom')
        rule(self.w, side='bottom')
        if desktop.WINDOWS:
            exit_app = btn(foot, '退出拾页', self.close, light=True)
            exit_app.configure(fg=MUTED, font=(F, 9), padx=px(5), pady=0)
            exit_app.pack(side='right', padx=px((8, 0)))
        self.status = label(foot, '', 9, MUTED, justify='left')
        self.status.pack(fill='x', expand=True)
        self.frames = [tk.Frame(self.w, bg='white') for _ in range(3)]
        lib = self.frames[0]
        self.rail = tk.Frame(lib, bg=BG, width=px(348))
        self.rail.pack(side='left', fill='y')
        self.rail.pack_propagate(False)
        self.splitter = tk.Frame(lib, bg=LINE, width=px(1))
        self.splitter.pack(side='left', fill='y')
        self.right = tk.Frame(lib, bg='white')
        self.right.pack(fill='both', expand=True)
        self._filters()
        self.shelf = Shelf(self.rail, self.select, self.jump)
        self.shelf.has_clips = bool(self.data.clips)
        self.shelf.pack(fill='both', expand=True)
        self._sizing(width, height)
        lib.bind('<Configure>', lambda e: self._sizing(e.width, e.height))
        for sequence, step in [('<Control-plus>', 1), ('<Control-equal>', 1),
                               ('<Control-minus>', -1), ('<Control-0>', 0)]:
            self.w.bind(sequence, lambda e, step=step: self.zoom(step)
                        if lib.winfo_ismapped() and not self.dlg else None)
        self.w.bind('<Control-f>', lambda e: self.search_focus())
        self.w.bind('<F11>', lambda e: self.toggle_focus())
        self.w.bind('<Escape>', lambda e: self.escape())
        self.tab(0)
        self.refresh()

    def _header(self, width):
        self.header = header = tk.Frame(self.w, bg='white')
        header.pack(fill='x')
        top = tk.Frame(header, bg='white', padx=px(12 if self.short else 18))
        top.pack(fill='x')
        rule(header)
        logo = mark(top, 26 if self.short else 32)
        logo.pack(side='left', padx=px((0, 8)))
        brand = label(top, '拾页', 14 if self.short else 16, GREEN, True)
        brand.pack(side='left', padx=px((0, 12)))
        self.tabs, self.lines = [], []
        for i, name in enumerate(['对话收藏', 'Skill 工作台', '备份与迁移']):
            tab = tk.Frame(top, bg='white')
            tab.pack(side='left', fill='y', padx=px(3))
            line = tk.Frame(tab, bg='white', height=px(3))
            line.pack(side='bottom', fill='x')
            b = btn(tab, name, lambda i=i: self.tab(i), light=True)
            b.pack(fill='y', expand=True, pady=px((3, 0)))
            self.tabs.append(b)
            self.lines.append(line)
        capture = btn(top, '从剪贴板收藏', self.from_clip, True)
        capture.pack(side='right', pady=px(6 if self.short else 13))
        manual = btn(top, '＋ 手动收藏', lambda: self.edit(None), light=True)
        manual.pack(side='right', padx=px(5))
        diag = btn(top, '连接检查', self.inspect, light=True)
        diag.configure(fg=MUTED)
        diag.pack(side='right')
        mode = None

        def resize(w):
            nonlocal mode
            new = 0 if w < px(765) else 1 if w < px(950) else 2
            if mode == new:
                return
            mode = new
            if not mode:
                brand.pack_forget()
            elif not brand.winfo_manager():
                brand.pack(side='left', after=logo, padx=px((0, 12)))
            for b in [*self.tabs, capture, manual, diag]:
                b.configure(padx=px([5, 8, 13][mode]), pady=px(3 if self.short else 7))
            capture.configure(text='剪贴板收藏' if not mode else '从剪贴板收藏')
            manual.configure(text='手动收藏' if not mode else '＋ 手动收藏')
            self.tabs[2].configure(text='备份' if not mode else '备份与迁移')

        resize(width)
        top.bind('<Configure>', lambda e: resize(e.width))

    def _filters(self):
        rail = self.rail
        self.q = tk.StringVar()
        self.group = tk.StringVar(value='全部项目')
        self.kind = '全部'
        pad = px(14)
        block = tk.Frame(rail, bg=BG)
        block.pack(fill='x', padx=pad, pady=px((8, 6) if self.short else (18, 12)))
        title = tk.Frame(block, bg=BG)
        title.pack(fill='x')
        label(title, '收藏夹', 12 if self.short else 14, INK, True).pack(side='left')
        self.n = label(title, '', 9, MUTED)
        self.n.pack(side='left', padx=px(6))
        self.project = ttk.Combobox(title, textvariable=self.group, state='readonly',
                                    font=(F, 10), width=10, takefocus=True)
        self.project.pack(side='right')
        self.project.bind('<<ComboboxSelected>>', lambda e: self.refresh())
        shell = tk.Frame(block, bg='white', highlightthickness=px(1), highlightbackground=LINE)
        shell.pack(fill='x', pady=px(6 if self.short else 12))
        glass = tk.Canvas(shell, width=px(29), height=px(26), bg='white', bd=0, highlightthickness=0)
        glass.pack(side='left')
        glass.create_oval(*px((9, 6, 19, 16)), outline=MUTED, width=max(1, px(1.5)))
        glass.create_line(*px((18, 15, 23, 20)), fill=MUTED, width=max(1, px(1.5)))
        self.box = tk.Entry(shell, textvariable=self.q, font=(F, 10), width=1, bd=0,
                            highlightthickness=0, fg=INK, bg='white', insertbackground=GREEN)
        self.clear_search = btn(shell, 'Ctrl F', self.clear_or_focus, light=True)
        self.clear_search.configure(font=(F, 9), fg=MUTED, padx=px(6), pady=px(3))
        self.clear_search.pack(side='right')
        self.box.pack(side='left', fill='both', expand=True, pady=px(4 if self.short else 8))
        self.placeholder = label(self.box, '搜索标题、原文或笔记', 10, MUTED)
        for widget in (self.placeholder, glass):
            widget.bind('<Button-1>', lambda e: self.box.focus_set())
        self.box.bind('<FocusIn>', lambda e: (self.placeholder.place_forget(),
                                              shell.configure(highlightbackground=GREEN)))
        self.box.bind('<FocusOut>', lambda e: (self._search_hint(),
                                               shell.configure(highlightbackground=LINE)))
        self.box.bind('<Down>', lambda e: self._into_list())
        self.box.bind('<Return>', lambda e: self._into_list())
        bar = tk.Frame(block, bg='#e6ede9', padx=px(3), pady=px(3))
        bar.pack(fill='x')
        self.filters = {}
        for col, kind in enumerate(KINDS):
            bar.columnconfigure(col, weight=1, uniform='kind')
            b = btn(bar, kind, lambda k=kind: self.filter(k), light=True)
            b.configure(padx=0, pady=px(2 if self.short else 4), font=(F, 10))
            b.grid(row=0, column=col, sticky='ew')
            self.filters[kind] = b
        self.q.trace_add('write', lambda *_: None if self._resetting else self.refresh())

    def _into_list(self):
        if self.cur:
            self.shelf.view.focus_set()
        return 'break'

    def _search_hint(self):
        if not self.q.get() and str(self.box.tk.call('focus')) != str(self.box):
            self.placeholder.place(x=0, rely=.5, anchor='w', relwidth=1)
        else:
            self.placeholder.place_forget()
        self.clear_search.configure(text='×' if self.q.get() else 'Ctrl F')

    def clear_or_focus(self):
        self.q.set('')
        self.search_focus()

    def search_focus(self):
        if self.active_tab == 0 and not self.dlg:
            if self.focus_mode:
                self.toggle_focus()
            self.box.focus_set()
            self.box.selection_range(0, 'end')
            return 'break'

    def _sizing(self, w, h):
        rail_width = min(px(348), max(px(260), round(w*.315)))
        self.rail.configure(width=rail_width)
        content = w if self.focus_mode else w-rail_width
        inset = px(14 if content < px(525) else 22 if content < px(670) else 36)
        self.right.configure(padx=max(inset, (content-px(790))//2),
                             pady=px(4 if h < px(355) else 11 if h < px(510) else 22))

    def toggle_focus(self):
        if not self.cur or self.active_tab != 0 or self.dlg:
            return
        self._focus(not self.focus_mode)
        self.reader.focus_set()
        return 'break'

    def _focus(self, value):
        if self.focus_mode == value:
            return
        self.focus_mode = value
        if value:
            self.header.pack_forget()
            self.rail.pack_forget()
            self.splitter.pack_forget()
        else:
            self.header.pack(fill='x', before=self.frames[0])
            self.rail.pack(side='left', fill='y', before=self.right)
            self.splitter.pack(side='left', fill='y', before=self.right)
        if self.cur:
            self.focus_button.configure(text='退出专注' if value else '专注')
        lib = self.frames[0]
        self._sizing(lib.winfo_width(), lib.winfo_height())
        self.say('专注阅读    ·    Esc 返回收藏夹' if value else self.hints[0])

    def escape(self):
        if self.active_tab != 0 or self.dlg:
            return
        if self.focus_mode:
            self.toggle_focus()
        elif self.q.get():
            self.q.set('')
        else:
            self.w.focus_set()
        return 'break'

    def filter(self, kind):
        self.kind = kind
        self.refresh()

    def refresh(self, pick=None, reset=False):
        if reset:
            self._resetting = True
            try:
                self.kind = '全部'
                self.group.set('全部项目')
                self.q.set('')
            finally:
                self._resetting = False
        self._search_hint()
        query = self.q.get().strip().casefold().split()
        for kind, b in self.filters.items():
            active = kind == self.kind
            b.configure(bg='white' if active else '#e6ede9', fg=GREEN if active else MUTED,
                        font=(F, 10, 'bold' if active else 'normal'))
        self.groups = sorted({c['Project'] for c in self.data.clips if c['Project']})
        self.project['values'] = ['全部项目', *self.groups]
        if self.group.get() not in self.groups:
            self.group.set('全部项目')
        group = self.group.get()
        rows = [c for c in self.data.clips if (group == '全部项目' or c['Project'] == group)
                and (self.kind == '全部' or self.kind == c['Kind'])]
        if query:
            def matches(c):
                body = ' '.join(c[k] for k in ('Title', 'Text', 'Note', 'Source', 'Project')).casefold()
                return all(term in body for term in query)
            rows = [c for c in rows if matches(c)]
        if self.kind == '稍后读':
            rows.sort(key=lambda c: c['Read'])
        self.rows = {c['Id']: c for c in rows}
        self.n.configure(text=str(len(rows)))
        wanted = pick or (self.cur or {}).get('Id')
        self.shelf.has_clips = bool(self.data.clips)
        self.shelf.replace(rows, wanted)
        self.select(rows[self.shelf.index] if rows else None)

    def select(self, clip):
        if clip is not None and clip is self.cur:
            self.highlight()
            return
        if not clip and self.focus_mode:
            self._focus(False)
        if not clip and not self.cur and self.right.winfo_children():
            if self.shelf.has_clips == self.empty_filtered:
                return
        self.cur = clip
        self.reader = None
        for child in self.right.winfo_children():
            child.destroy()
        if clip:
            self._article(clip)
            self.highlight()
        else:
            self._welcome()

    def _welcome(self):
        self.empty_filtered = bool(self.data.clips)
        page = ui.scroll_page(self.right)
        group = tk.Frame(page, bg='white')
        group.pack(expand=True, fill='x', pady=px(6))
        if not self.short:
            vignette(group).pack(pady=px((0, 15)))
        title = '没有找到符合条件的收藏' if self.empty_filtered else '收藏第一段对话'
        label(group, title, 15 if self.short else 19, INK, True).pack()
        if self.empty_filtered:
            label(group, '试试其他关键词，或清除当前筛选。', 10, MUTED).pack(pady=px(12))
            btn(group, '清除搜索与筛选', lambda: self.refresh(reset=True), True).pack()
            return
        self.tips = label(group, '在 ChatGPT 或 Dot 桌面窗口选中一段文字。'
                          if desktop.WINDOWS else '复制一段文字，点击顶部的「从剪贴板收藏」。',
                          11, MUTED, justify='center', wraplength=px(345))
        self.tips.pack(pady=px((7, 12 if self.short else 22)))
        if desktop.WINDOWS:
            table = tk.Frame(group, bg='white')
            table.pack()
            self.shortcut_rows = {}
            for action, key in [('收藏选中的文字', 'D'), ('打开拾页查找收藏', 'J'), ('在原对话定位', 'H')]:
                row = tk.Frame(table, bg='white')
                self.shortcut_rows[key] = row
                row.pack(fill='x', pady=px(5 if self.short else 8))
                label(row, action, 10, INK, width=19).pack(side='left')
                for text in ('Ctrl', 'Alt', key):
                    cap = label(row, text, 10, GREEN, True, padx=px(7), pady=px(3))
                    cap.configure(bg='#ebf5ef', anchor='center', width=3 if text != key else 2)
                    cap.pack(side='left', padx=px(2))
            if self.bad:
                self.show_bad()
        if not self.short:
            label(group, '也可以先复制文字，再从剪贴板收藏。', 10, MUTED).pack(pady=px((25, 8)))
            btn(group, '从剪贴板收藏', self.from_clip, True).pack()

    def _article(self, clip):
        p = self.right
        controls = tk.Frame(p, bg='white')
        controls.pack(fill='x')
        self.focus_button = btn(controls, '退出专注' if self.focus_mode else '专注',
                                self.toggle_focus, light=True)
        self.focus_button.pack(side='right')
        edit = btn(controls, '编辑', lambda: self.edit(clip), light=True)
        edit.pack(side='right')
        tk.Frame(controls, width=px(1), height=px(16), bg=LINE).pack(side='right', padx=px(6))
        for text, step in [('A＋', 1), (str(self.read_size), 0), ('A－', -1)]:
            b = btn(controls, text, lambda k=step: self.zoom(k), light=True)
            b.pack(side='right')
            if step == 0:
                self.size_label = b
                b.configure(fg=MUTED, font=(F, 9))
        for b in controls.winfo_children():
            if isinstance(b, tk.Button):
                b.configure(padx=px(5), pady=px(2 if self.short else 5))
        category = label(controls, clip['Kind'], 10, GREEN, True,
                         padx=px(8), pady=px(3))
        category.configure(bg='#e8f4ed')
        category.pack(side='left')
        project = label(controls, '', 10, MUTED)
        project.pack(side='left', padx=px(7), fill='x', expand=True)
        self._fit_label(project, clip['Project'])
        heading = label(p, '', 14 if self.short else 18, INK, True)
        heading.pack(fill='x', pady=px((2, 0) if self.short else (15, 5)))
        self._fit_label(heading, clip['Title'] or clip['Text'])
        if not self.low:
            metadata = tk.Frame(p, bg='white')
            metadata.pack(fill='x', pady=px((1, 5) if self.short else (0, 14)))
            if not clip['Link']:
                link = btn(metadata, '补链接', self.attach, light=True)
                link.configure(padx=px(5), pady=0, fg=GREEN, font=(F, 10, 'bold'))
                link.pack(side='right')
            else:
                label(metadata, '已关联原文', 9, GREEN).pack(side='right')
            meta = label(metadata, '', 9, MUTED)
            meta.pack(fill='x', expand=True)
            date = local_time(clip).strftime('%Y/%m/%d  %H:%M')
            self._fit_label(meta, f"{trim(clip['Source'] or '手动收藏', 18)}    ·    {date}    ·    {len(clip['Text']):,} 字符")
        rule(p)
        buttons = tk.Frame(p, bg='white')
        buttons.pack(side='bottom', fill='x', pady=px((5 if self.short else 13, 0)))
        rule(p, side='bottom')
        action = btn(buttons, '回到原文 ↗' if clip['Link'] else '定位方法', self.jump, True)
        action.pack(side='right')
        copy = btn(buttons, '复制原文', lambda: self.clip(clip['Text']))
        copy.pack(side='left')
        seen = btn(buttons, '标为未读' if clip['Read'] else '标为已读', self.toggle_read, light=True)
        seen.pack(side='left', padx=px(4))
        more = btn(buttons, '更多 ▾', lambda: self.more(more), light=True)
        more.pack(side='left')
        for b in (action, copy, seen, more):
            b.configure(padx=px(7 if self.short else 10), pady=px(3 if self.short else 7))
        if self.low and not clip['Link']:
            extra = btn(buttons, '补链接', self.attach, light=True)
            extra.configure(padx=px(3), pady=0, fg=GREEN)
            extra.pack(side='right', padx=px(3))
        body = tk.Frame(p, bg='white')
        body.pack(fill='both', expand=True, pady=px(3 if self.short else 12))
        self.reader = t = make_text(body, 3, self.read_size-1)
        t.config(highlightthickness=0, padx=0, pady=px(3), spacing2=px(8), spacing3=px(6),
                 undo=False, cursor='xterm', selectbackground='#b8dfcd')
        scroll = ttk.Scrollbar(body, command=t.yview)
        scroll.pack(side='right', fill='y', padx=px((6, 0)))
        t.configure(yscrollcommand=scroll.set)
        t.pack(fill='both', expand=True)
        if clip['Note']:
            t.tag_configure('note', foreground='#745021', background='#fff7e5',
                            lmargin1=px(8), lmargin2=px(8), spacing1=px(5), spacing3=px(5))
            t.insert('end', '笔记   '+clip['Note']+'\n', 'note')
            t.insert('end', '\n')
        t.insert('end', clip['Text'])
        t.tag_configure('match', background='#ffe399', foreground='#3b3323')
        t.tag_raise('sel')
        t.config(state='disabled')
        t.bind('<Control-a>', lambda e: self._select_all(t))

    @staticmethod
    def _select_all(t):
        t.tag_add('sel', '1.0', 'end-1c')
        return 'break'

    @staticmethod
    def _fit_label(widget, text):
        value = ' '.join(text[:250].split())
        face = font.Font(widget, font=widget['font'])
        def resize(event):
            widget.configure(text=fit(value, face, event.width-px(5)))
        widget.bind('<Configure>', resize)
        widget.configure(text=value[:12])

    def highlight(self):
        t = self.reader
        terms = list(dict.fromkeys(self.q.get().strip().split()))
        t.tag_remove('match', '1.0', 'end')
        if not terms:
            return
        # Bound the work on long excerpts and heavily repeated single-character searches.
        remaining = 250
        for term in terms[:16]:
            start = '1.0'
            while remaining:
                pos = t.search(term, start, 'end', exact=True, nocase=True)
                if not pos:
                    break
                start = t.index(f'{pos} + {len(term)} chars')
                t.tag_add('match', pos, start)
                remaining -= 1
        first = t.tag_nextrange('match', '1.0')
        if first:
            t.see(first[0])

    def toggle_read(self):
        if self.cur:
            position = self.reader.yview()[0]
            self.save({**self.cur, 'Read': not self.cur['Read']})
            self.reader.yview_moveto(position)

    def more(self, button):
        c = self.cur
        if not c:
            return
        if hasattr(button, 'choices'):
            menu = button.choices
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty()-menu.winfo_reqheight())
            return
        menu = button.choices = tk.Menu(button, tearoff=False, font=(F, 10))
        menu.add_command(label='复制定位短句', command=lambda: self.clip(c['Anchor']))
        if not c['Link']:
            menu.add_command(label='补链接', command=self.attach)
        menu.add_command(label='恢复默认字号', accelerator='Ctrl+0', command=lambda: self.zoom(0))
        menu.add_separator()
        menu.add_command(label='删除收藏…', command=self.remove)
        menu.update_idletasks()
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty()-menu.winfo_reqheight())
