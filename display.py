"""Tk point fonts, device-independent layout and work-area bounds."""
import ctypes
import sys
import tkinter as tk
from tkinter import ttk


FACE = 'Microsoft YaHei UI' if sys.platform == 'win32' else 'Helvetica'
_scale = 1.0


def px(value):
    """Convert layout units at 96 dpi to Tk device pixels. Font sizes stay in points."""
    if isinstance(value, (list, tuple)):
        return tuple(px(v) for v in value)
    return round(_scale * value)


def system_dpi(root):
    if sys.platform == 'win32':
        try:
            return ctypes.windll.user32.GetDpiForSystem() or 96
        except (AttributeError, OSError):
            pass
    return round(float(root.tk.call('tk', 'scaling')) * 72)


def configure(root):
    global _scale
    dpi = system_dpi(root)
    if sys.platform == 'win32':
        # "tk scaling" is pixels per typographical point, NOT the Windows scale factor.
        root.tk.call('tk', 'scaling', dpi / 72)
    _scale = max(1., dpi / 96) if sys.platform != 'darwin' else 1.
    root.option_add('*Font', (FACE, 11))
    root.option_add('*TCombobox*Listbox.font', (FACE, 11))
    style = ttk.Style(root)
    style.configure('.', font=(FACE, 11))
    style.configure('TEntry', font=(FACE, 11))
    style.configure('TCombobox', font=(FACE, 11))
    style.configure('Treeview', font=(FACE, 11), rowheight=px(33))
    if 'clam' in style.theme_names() and sys.platform == 'win32':
        style.theme_use('clam')
        style.configure('.', font=(FACE, 10), background='white', foreground='#1d332e')
        for control in ('TEntry', 'TCombobox'):
            style.configure(control, font=(FACE, 10), padding=px((6, 4)),
                            fieldbackground='white', background='white',
                            lightcolor='white', darkcolor='white', bordercolor='#d5dfda',
                            arrowcolor='#546d65', arrowsize=px(13))
            style.map(control, bordercolor=[('focus', '#177561'), ('active', '#82aa9b')],
                      fieldbackground=[('readonly', 'white')], background=[('readonly', 'white')],
                      foreground=[('readonly', '#1d332e')], selectbackground=[('readonly', 'white')],
                      selectforeground=[('readonly', '#1d332e')])
        style.configure('TScrollbar', gripcount=0, arrowsize=px(11), borderwidth=0,
                        background='#d0ddd6', troughcolor='#f6f9f7', arrowcolor='#71877e',
                        bordercolor='#f6f9f7', darkcolor='#d0ddd6', lightcolor='#d0ddd6')
        style.map('TScrollbar', background=[('active', '#a3bfb1')])
        style.configure('Treeview', font=(FACE, 10), rowheight=px(33))


def workarea(root):
    if sys.platform == 'win32':
        try:
            rect = (ctypes.c_long * 4)()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return tuple(rect)
        except (AttributeError, OSError):
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def size(win, width, height, min_width, min_height):
    x0, y0, x1, y1 = workarea(win)
    # Leave room for the native title bar and frame, including on short laptop displays.
    width = min(px(width), max(1, x1 - x0 - px(24)))
    height = min(px(height), max(1, y1 - y0 - px(58)))
    win.minsize(min(width, px(min_width)), min(height, px(min_height)))
    x = x0 + (x1 - x0 - width) // 2
    y = y0 + max(0, (y1 - y0 - height - px(37)) // 2)
    win.geometry(f'{width}x{height}+{x}+{y}')
    return width, height


def wrap(label, gap=8):
    def resize(event):
        limit = max(px(120), event.width - px(gap))
        if str(label.cget('wraplength')) != str(limit):
            label.configure(wraplength=limit)
    label.bind('<Configure>', resize, add='+')
    return label


def scroll_page(parent):
    """Make form sections reachable on displays too short for all fields at once."""
    holder = tk.Frame(parent, bg='white')
    holder.pack(fill='both', expand=True)
    canvas = tk.Canvas(holder, bg='white', bd=0, highlightthickness=0,
                       width=1, height=1, yscrollincrement=px(6))
    scroll = ttk.Scrollbar(holder, orient='vertical', command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    canvas.pack(fill='both', expand=True, side='left')
    page = tk.Frame(canvas, bg='white')
    child = canvas.create_window((0,0), window=page, anchor='nw')

    def layout(event=None):
        height = max(page.winfo_reqheight(), canvas.winfo_height())
        width = canvas.winfo_width()
        canvas.itemconfigure(child, width=width, height=height)
        canvas.configure(scrollregion=(0,0,width,height))
        if height > canvas.winfo_height():
            if not scroll.winfo_manager():
                scroll.pack(side='right', fill='y', before=canvas)
        else:
            scroll.pack_forget()
            canvas.yview_moveto(0)

    def wheel(event):
        if not str(event.widget).startswith(str(holder)) or isinstance(event.widget, tk.Text):
            return
        canvas.yview_scroll(-5 if event.delta > 0 else 5, 'units')

    def ensure_visible(event):
        if not str(event.widget).startswith(str(page)+'.'):
            return
        y = event.widget.winfo_rooty() - canvas.winfo_rooty()
        overflow = y + event.widget.winfo_height() - canvas.winfo_height()
        if y < 0 or overflow > 0:
            offset = y-px(22) if y<0 else overflow+px(5)
            canvas.yview_moveto((canvas.canvasy(0)+offset)/max(1,page.winfo_height()))

    canvas.bind('<Configure>', layout)
    page.bind('<Configure>', layout)
    top = parent.winfo_toplevel()
    handlers = [(event,top.bind(event, action, add='+')) for event,action in
                (('<MouseWheel>',wheel), ('<FocusIn>',ensure_visible))]
    def clean(event):
        if event.widget is holder:
            for trigger,token in handlers:
                top.unbind(trigger,token)
    holder.bind('<Destroy>',clean)
    return page
