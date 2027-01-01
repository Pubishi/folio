"""Offline Tk layout checks. Run with python check_ui.py in a desktop session."""
import tkinter as tk
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from tkinter import messagebox, ttk
from unittest.mock import Mock, patch

import desktop
import display as ui
from folio import App, phrase
from portable_data import Store


def children(parent):
    for child in parent.winfo_children():
        yield child
        yield from children(child)


def visible(widget, width, height):
    """Check mapped bounds, including clipping by ancestor panes."""
    assert widget.winfo_ismapped(), f"{widget} is hidden"
    x, y = widget.winfo_rootx(), widget.winfo_rooty()
    w, h = widget.winfo_width(), widget.winfo_height()
    assert w >= ui.px(width) and h >= ui.px(height), (widget, w, h)
    parent = widget.master
    while parent is not None:
        dx, dy = x - parent.winfo_rootx(), y - parent.winfo_rooty()
        assert min(dx, dy) >= -2, (widget, parent, dx, dy)
        assert dx + w <= parent.winfo_width() + 2, (widget, parent, "width")
        assert dy + h <= parent.winfo_height() + 2, (widget, parent, "height")
        if parent is widget.winfo_toplevel():
            break
        parent = parent.master


def verify(app, root, folder, errors):
    def update():
        root.update()
        assert not errors, "\n".join(errors)

    def selected(row):
        update()
        assert app.cur and app.cur["Id"] == row["Id"]
        visible(app.reader, 200, 55)
        assert row["Text"] in app.reader.get("1.0", "end-1c")

    update()
    assert not app.rows and app.cur is None
    visible(app.box, 95, 16)
    visible(app.project, 65, 16)
    visible(app.right, 220, 130)
    sample = "第一行正文。\n" + "这是一段用于验证换行和滚动的长文。" * 80
    a = app.save(dict(Text=sample, Title="灵感记录 " * 15, Project="项目一", Kind="收藏",
                      Link="https://chatgpt.com/c/example1",
                      Note="测试笔记" * 20, Source="ChatGPT", Anchor=phrase(sample)))
    b = app.save(dict(Text="另一段正文", Title="第二条", Project="项目二", Kind="灵感",
                      Note="Review", Source="Dot", Anchor="另一段正文"))
    c = app.save(dict(Text="第三段正文", Title="第三条", Project="项目一", Kind="灵感",
                      Note="Review", Source="Dot", Anchor="第三段正文"))
    selected(c)
    app.q.set("第一行 测试笔记")
    selected(a)
    assert app.reader.tag_ranges("match")
    app.q.set("灵感记录")  # Same article, but this match occurs only in the title.
    selected(a)
    assert not app.reader.tag_ranges("match")
    app.q.set("review")
    app.group.set("项目二")
    app.filter("灵感")
    selected(b)
    assert list(app.rows) == [b["Id"]]
    app.filter("收藏")
    update()
    assert not app.rows and app.cur is None
    assert not app.reader or not app.reader.winfo_exists() or not app.reader.winfo_ismapped()
    app.refresh(a["Id"], reset=True)
    selected(a)
    assert len(app.rows) == 3
    geometry = root.geometry()
    root.geometry(f"{min(root.winfo_width(), ui.px(730))}x{min(root.winfo_height(), ui.px(480))}")
    selected(a)
    visible(app.box, 95, 16)
    visible(app.project, 65, 16)
    visible(app.focus_button, 32, 18)
    root.geometry(geometry)
    selected(a)
    app.zoom(1)
    selected(a)
    assert app.read_size == Store(folder).read_font_size() == 14
    app.zoom(0)
    assert app.read_size == Store(folder).read_font_size() == 13
    width = app.reader.winfo_width()
    app.toggle_focus()
    selected(a)
    assert app.focus_mode and not app.rail.winfo_ismapped()
    assert app.reader.winfo_width() >= width
    app.escape()
    selected(a)
    assert not app.focus_mode and app.rail.winfo_ismapped()
    app.toggle_read()
    selected(a)
    assert app.cur["Read"] and not a["Read"]
    app.edit(app.cur)
    update()
    dialog = app.dlg
    assert dialog.winfo_ismapped()
    actions = [w for w in children(dialog) if isinstance(w, (tk.Button, ttk.Button))]
    for prefix in ("保存", "取消", "试跳原文"):
        visible(next(w for w in actions if prefix in w["text"]), 38, 18)
    trial = next(w for w in actions if w["text"] == "试跳原文")
    assert trial.winfo_width() >= trial.winfo_reqwidth() - 2
    before = app.data.path.read_bytes()
    anchor = next(w for w in children(dialog) if isinstance(w, ttk.Entry) and w.get() == a["Anchor"])
    anchor.delete(0, "end")
    anchor.insert(0, "临时调整的定位短句")
    with patch.object(desktop, "locate", return_value=True) as locate:
        trial.invoke()
        update()
        assert app.dlg is dialog and app.waiting
        pending = app.waiting
        assert locate.call_args.args[1]["Link"] == a["Link"]
        assert locate.call_args.args[1]["Anchor"] == anchor.get()
    if desktop.WINDOWS:
        app.close()
        assert app.dlg is dialog and not app.closing
    dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
    update()
    assert app.dlg is None and not dialog.winfo_exists()
    assert pending.is_set() and not app.waiting and app.jump_timer is None
    assert app.data.path.read_bytes() == before and app.cur["Anchor"] == a["Anchor"]
    app.tab(2)
    update()
    assert app.frames[2].winfo_ismapped() and not app.right.winfo_ismapped()
    app.tab(0)
    selected(a)
    # Jump to both ends of a list longer than the viewport without sending keys.
    for i in range(10):
        app.data.save(dict(Text=f"滚动测试 {i}", Project="项目一"))
    app.refresh(a["Id"])
    update()
    shelf = app.shelf
    visible(shelf.view, 120, 46)
    for step, index in [(-50000, 0), (50000, -1)]:
        shelf.step(step)
        selected(app.data.clips[index])
        offset = shelf.index * shelf.row_h - shelf.view.canvasy(0)
        assert -shelf.row_h < offset < shelf.view.winfo_height(), offset
    assert Store(folder).clips == app.data.clips
    if desktop.WINDOWS:
        current = app.cur
        app.tray = Mock(added=True)
        app.tray.ensure.return_value = True
        app.inspect()
        root.tk.call(root.protocol('WM_DELETE_WINDOW'))
        update()
        assert root.state() == 'withdrawn' and app.checkwin is None
        app.tray.close.assert_not_called()
        app.events.put(('restore', None))
        app.poll()
        selected(current)
        app.hide()
        app.events.put((2, (None, 0)))
        app.poll()
        selected(current)
        app.hide()
        app.tray.ensure.return_value = False
        app.recover_tray()
        selected(current)
        app.tray = None


def scenario(dpi, width, height):
    # Tk needs mapped windows to compute real widget sizes. Keep them invisible.
    init_dialog = tk.Toplevel.__init__

    def invisible(dialog, *args, **kwargs):
        init_dialog(dialog, *args, **kwargs)
        dialog.attributes("-alpha", 0)

    with TemporaryDirectory() as tmp, patch.object(Path, "home", return_value=Path(tmp)), \
            patch.object(ui, "system_dpi", return_value=dpi), \
            patch.object(ui, "workarea", return_value=(0, 0, width, height)), \
            patch.object(tk.Toplevel, "__init__", invisible), \
            patch.object(messagebox, "showerror", side_effect=AssertionError("Unexpected dialog")):
        root = tk.Tk()
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda *exc: errors.extend(traceback.format_exception(*exc))
        try:
            root.overrideredirect(True)
            root.attributes("-alpha", 0)
            root.tk.call("tk", "scaling", dpi / 72)
            app = App(root, Path(tmp), test=True)
            root.deiconify()
            verify(app, root, Path(tmp), errors)
            print(f"PASS {width}x{height} at {dpi / 96:.0%}")
        finally:
            root.destroy()
        assert not errors, "\n".join(errors)


if __name__ == "__main__":
    if desktop.WINDOWS:
        desktop.u.SetProcessDPIAware()
    for profile in [(96, 1280, 840), (120, 1366, 728), (96, 754, 538),
                    (192, 1536, 912), (192, 1366, 728)]:
        scenario(*profile)
