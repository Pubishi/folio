"""Read local SKILL.md files as text only. Saved copies share Folio's portable format."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from display import px, FACE, wrap
from shelf import fit
from queue import Queue, Empty
from threading import Thread
from typing import Callable
import stat
from sys import getsizeof
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font
import uuid
import zlib


MB = 1024 * 1024
INK, TEAL, MUTED = "#1D332E", "#106856", "#546D65"
RAIL, SELECT, BORDER = "#F4F7F5", "#DDEFE6", "#DCE5E0"


def _regular(path):
    attrs = path.lstat()
    if stat.S_ISLNK(attrs.st_mode) or getattr(attrs, "st_file_attributes", 0) & 0x400:
        raise ValueError("跳过链接")
    return attrs


@dataclass
class _Skill:
    path: Path
    group: str
    name: str
    summary: str
    content: str | bytes
    mtime: float
    length: int

    @property
    def text(self):
        if isinstance(self.content, str):
            return self.content
        return zlib.decompress(self.content).decode("utf-8")

    @property
    def list_title(self):
        when = datetime.fromtimestamp(self.mtime).strftime(" %m-%d %H:%M") if self.group == "副本" else ""
        return self.name + when

    @property
    def caption(self):
        return f"{self.group} · {self.list_title}"


def _read(path, group):
    info = _regular(path)
    if not stat.S_ISREG(info.st_mode) or path.suffix.lower() != ".md" or info.st_size > MB:
        raise ValueError("请选择 1 MiB 以内的 Markdown 普通文件")
    text = path.read_text(encoding="utf-8-sig")
    if not text.strip() or "\0" in text:
        raise ValueError("文件为空或不是纯文本")
    lines = text.splitlines()
    name, desc, start = "", "", 0
    if lines[0].strip() == "---":
        end = next((i for i,s in enumerate(lines[1:260],1) if s.strip()=="---"), 0)
        if end:
            start = end+1
            for i in range(1,end):
                line = lines[i]
                key, sep, value = line.partition(":")
                if not sep:
                    continue
                if key == "name":
                    name = value.strip().strip("'\"")
                if key == "description":
                    desc = value.strip().strip("'\"")
                    if desc.startswith((">", "|")):
                        desc = ""
                    for addition in lines[i+1:end]:
                        if addition and not addition[0].isspace() or len(desc) > 300:
                            break
                        desc += " "+addition.strip()
    for s in lines[start:]:
        if not s.strip():
            continue
        if s.startswith("#"):
            name = name or s.lstrip("# ").strip()
        elif not desc.strip():
            desc = s.strip()
        if name and desc.strip():
            break
    desc = " ".join(desc.split()) or "没有可提取的简介"
    name = name or (path.parent.name if group != "副本" else desc[:32])
    # Keep the full searchable snapshot without holding every source as Unicode.
    content = text
    if len(text) >= 1024:
        packed = zlib.compress(text.encode("utf-8"), level=1)
        if getsizeof(packed) < getsizeof(text):
            content = packed
    return _Skill(path, group, name[:90], desc[:240], content, info.st_mtime, len(text))


def _files(base, copies):
    todo = [(base,0)]
    for _ in range(3500):
        if not todo:
            return
        folder, depth = todo.pop()
        try:
            _regular(folder)
            if copies:
                yield from folder.glob("*.md")
            elif (folder / "SKILL.md").is_file():
                yield folder / "SKILL.md"
            elif depth < 9:
                for sub in folder.iterdir():
                    if sub.name not in {".git", ".venv", "node_modules"} and sub.is_dir() and len(todo)<3500:
                        todo.append((sub,depth+1))
        except (OSError, ValueError):
            continue


def _scan(folder, extras):
    home = Path.home()
    places = [(folder,"副本"), (home/".agents"/"skills","个人"), (home/".codex"/"skills","个人"),
              *((f,"外部") for f in extras), (home/".codex"/"plugins"/"cache","插件")]
    seen, items, skipped = set(), [], 0
    for base, group in places:
        count, size = 0, 0
        for path in _files(base, group=="副本"):
            if path in seen:
                continue
            seen.add(path)
            if count>=2048 or size >= (64 if group=="副本" else 16)*MB:
                skipped += 1
                break
            try:
                item = _read(path,group)
                items.append(item)
                size += item.length
                count += 1
            except (OSError,ValueError):
                skipped += 1
    items.sort(key=lambda s: ("副本 个人 外部 插件".index(s.group), -s.mtime if s.group=="副本" else 0, s.name.casefold()))
    return items,skipped


def _write(path, text):
    if path.suffix.lower() != ".md" or not text.strip() or "\0" in text or len(text.encode())>MB:
        raise ValueError("请使用非空的 Markdown 文本，上限 1 MiB")
    with path.open("x", encoding="utf-8", newline="") as stream:
        stream.write(text)


class Skills(ttk.Frame):
    def __init__(self,parent,root: Path,notify: Callable[[str],None]):
        super().__init__(parent)
        self.folder = Path(root)/"Skills"
        self.notify = notify
        self.active = None
        self.items, self.extras, self.ref_items = [], [], []
        self.generation, self.skipped, self.split, self.baseline = 0,0,False,""
        self.compact = self.low = None

        def label(p,text="",size=10,color=INK,bold=False,**kwargs):
            return tk.Label(p,bg=p["bg"],text=text,anchor="w",padx=0,pady=0,fg=color,
                            font=(FACE,size,"bold" if bold else "normal"),**kwargs)

        def action(p,caption,func,primary=False,side="right",quiet=False):
            color=TEAL if primary else p["bg"] if quiet else "#EAF2ED"
            b=tk.Button(p,text=caption,command=func,bg=color,fg="white" if primary else TEAL,
                        bd=0,relief="flat",padx=px(8),pady=px(5),cursor="hand2",
                        font=(FACE,10,"bold" if primary else "normal"),highlightthickness=0,
                        activeforeground=TEAL,activebackground=SELECT)
            b.pack(side=side,padx=px((4,0) if side=="right" else (0,4)))
            return b

        def area(p):
            frame=tk.Frame(p,bg=BORDER,padx=px(1),pady=px(1))
            frame.pack(fill="both",expand=True)
            scroll=ttk.Scrollbar(frame)
            scroll.pack(side="right",fill="y")
            field=tk.Text(frame,wrap="word",width=1,height=1,font=(FACE,12),undo=True,maxundo=50,
                          fg=INK,bg="white",selectforeground=INK,selectbackground=SELECT,
                          inactiveselectbackground=SELECT,insertbackground=TEAL,
                          bd=0,highlightthickness=0,padx=px(14),pady=px(10),spacing2=px(4),
                          spacing3=px(5),exportselection=False,yscrollcommand=scroll.set)
            field.bind("<FocusIn>",lambda _:frame.configure(bg=TEAL))
            field.bind("<FocusOut>",lambda _:frame.configure(bg=BORDER))
            scroll.config(command=field.yview)
            field.pack(fill="both",expand=True)
            return field

        self.columnconfigure(1,weight=1)
        self.rowconfigure(0,weight=1)
        self.left=tk.Frame(self,bg=RAIL,width=px(348))
        self.left.grid(row=0,column=0,sticky="nsew")
        self.left.pack_propagate(False)
        tk.Frame(self.left,bg=BORDER,width=px(1)).pack(side="right",fill="y")
        rail=tk.Frame(self.left,bg=RAIL,padx=px(12),pady=px(9))
        rail.pack(fill="both",expand=True)
        bar=tk.Frame(rail,bg=RAIL)
        bar.pack(fill="x")
        label(bar,"本机 Skill",13,INK,True).pack(side="left")
        action(bar,"刷新",self.refresh,quiet=True)
        self.count=label(bar,"读取中…",10,MUTED)
        self.count.pack(side="left",padx=px(9))
        filt=tk.Frame(rail,bg=RAIL)
        filt.pack(fill="x",pady=px((6,10)))
        self.group=ttk.Combobox(filt,values=("全部","副本","个人","插件","外部"),state="readonly",width=5)
        self.group.current(0)
        self.group.pack(side="left",padx=px((0,6)),ipady=px(3))
        self.group.bind("<<ComboboxSelected>>",lambda _:self._filter())
        self.query=tk.StringVar(self)
        self.search=ttk.Entry(filt,textvariable=self.query,width=1)
        self.search.pack(fill="x",ipady=px(3))
        self.prompt=tk.Label(self.search,text="搜索 Skill   Ctrl+F",font=(FACE,10),
                             bg="white",fg=MUTED,bd=0,cursor="xterm")
        self.prompt.place(x=px(6),rely=.5,anchor="w")
        self.prompt.bind("<Button-1>",self._focus_search)
        self.search.bind("<FocusIn>",lambda _:self.prompt.place_forget())
        self.search.bind("<FocusOut>",lambda _:self._prompt())
        self.search.bind("<Escape>",lambda _:self.query.set(""))
        self.search.bind("<Return>",self._first)
        self.search.bind("<Down>",self._first)
        self.query.trace_add("write",lambda *_:self._filter())
        tools=tk.Frame(rail,bg=RAIL)
        tools.pack(side="bottom",fill="x",pady=px((8,0)))
        action(tools,"导入文件",self._import,True)
        action(tools,"添加目录",self._extra)
        action(tools,"新建",self._new,side="left")

        style=ttk.Style(self)
        style.layout("Skills.Treeview",[("Treeview.treearea",{"sticky":"nswe"})])
        style.configure("Skills.Treeview",font=(FACE,11),background=RAIL,fieldbackground=RAIL,
                        rowheight=px(40),foreground=INK)
        style.map("Skills.Treeview",background=[("selected",SELECT)],foreground=[("selected",TEAL)])
        listbox=tk.Frame(rail,bg=RAIL)
        listbox.pack(fill="both",expand=True)
        scrollbar=ttk.Scrollbar(listbox)
        def scroll(first,last):
            if float(first)<=0 and float(last)>=1:
                scrollbar.pack_forget()
            elif not scrollbar.winfo_manager():
                scrollbar.pack(side="right",fill="y",before=self.listing)
            scrollbar.set(first,last)
        self.listing=ttk.Treeview(listbox,columns=("group","name"),show="",height=1,
                                  style="Skills.Treeview",selectmode="browse",yscrollcommand=scroll)
        self.listing.column("group",width=px(52),stretch=False,anchor="center")
        self.listing.column("name",width=px(90),minwidth=px(45))
        scrollbar.configure(command=self.listing.yview)
        self.listing.pack(fill="both",expand=True)
        self.listing.bind("<<TreeviewSelect>>",self._select)
        self.empty=tk.Frame(listbox,bg=RAIL)
        self.empty_label=label(self.empty,"",10,MUTED,justify="center")
        self.empty_label.pack(pady=px(4))
        self.reset_filter=action(self.empty,"清除筛选",self._clear_filter)

        self.main=main=tk.Frame(self,bg="white")
        main.grid(row=0,column=1,sticky="nsew")
        top=tk.Frame(main,bg="white")
        top.pack(fill="x")
        self.compare=action(top,"并排对照",self._compare)
        self.title=label(top,"新建 Skill",15,INK,True,width=1)
        self.title.pack(fill="x",expand=True)
        self.details=tk.Frame(main,bg="white")
        self.details.pack(fill="x")
        self.meta=label(self.details,"",10,MUTED,width=1)
        self.meta.pack(fill="x",pady=px((3,8)))
        self.title_face=font.Font(self,font=self.title["font"])
        self.meta_face=font.Font(self,font=self.meta["font"])
        self.title.bind("<Configure>",self._heading)
        self.meta.bind("<Configure>",self._heading)
        self.intro=wrap(tk.Label(self.details,bg="#EFF7F2",fg=TEAL,anchor="w",justify="left",
                           font=(FACE,11),width=1,padx=px(10),pady=px(7)),24)
        self.intro.pack(fill="x",pady=px((0,12)))
        self.bottom=bottom=tk.Frame(main,bg="white")
        bottom.pack(fill="x",side="bottom")
        action(bottom,"保存副本",self._save,True)
        action(bottom,"导出 .md",self._export)
        action(bottom,"还原",lambda:self._allow() and self._show(self.active),quiet=True)
        self.hint=label(bottom,"",10,MUTED,width=1)
        self.hint.pack(fill="x",expand=True)

        self.body=tk.Frame(main,bg="white")
        self.body.pack(fill="both",expand=True)
        self.body.rowconfigure(0,weight=1)
        self.body.columnconfigure(0,weight=1,uniform="side")
        first=tk.Frame(self.body,bg="white")
        first.grid(row=0,column=0,sticky="nsew")
        self.edit_bar=tk.Frame(first,bg="white",height=px(42))
        self.edit_bar.pack_propagate(False)
        label(self.edit_bar,"编辑区",10,TEAL,True).pack(side="left")
        label(self.edit_bar,"在正文中放置插入光标",10,MUTED).pack(side="left",padx=px(10))
        self.edit=area(first)
        self.edit.bind("<<Modified>>",self._modified)
        self.edit.bind("<Control-f>",self._focus_search)
        self.other=tk.Frame(self.body,bg="white")
        self.read_bar=tk.Frame(self.other,bg="white",height=px(42))
        self.read_bar.pack(fill="x")
        self.read_bar.pack_propagate(False)
        label(self.read_bar,"只读",10,MUTED).pack(side="left",padx=px((0,6)))
        self.insert=action(self.read_bar,"插入选段",self._insert)
        self.pick=ttk.Combobox(self.read_bar,width=1,state="readonly")
        self.pick.pack(fill="x",expand=True,ipady=px(2))
        self.pick.bind("<<ComboboxSelected>>",lambda _:self._reference())
        self.sample=area(self.other)
        self.sample.configure(state="disabled",background="#F8FAF9",undo=False)
        self._show(None)
        self.bind("<Map>",lambda _:self.refresh() if self.generation==0 else None)
        self.bind("<Configure>",self._layout)
        topwin=self.winfo_toplevel()
        bindings=[(key,topwin.bind(key,func,add="+")) for key,func in
                  (("<Control-f>",self._focus_search),("<Control-s>",self._save_key))]
        def cleanup(event):
            if event.widget is self:
                for key,binding in bindings:
                    topwin.unbind(key,binding)
        self.bind("<Destroy>",cleanup)

    def _layout(self,event):
        width=min(px(348),max(px(260),round(.315*event.width)))
        self.left.configure(width=width)
        compact=event.height<px(425)
        low=event.height<px(300)
        gap=px(12 if event.width<px(900) else 24)
        self.main.configure(padx=gap,pady=px(6 if compact else 16))
        if (compact,low)!=(self.compact,self.low):
            self.compact,self.low=compact,low
            self.bottom.pack_configure(pady=px((4 if compact else 12,0)))
            self._details()

    def _heading(self,event=None):
        item=self.active
        heading=item.name if item else "新建 Skill"
        self.title.configure(text=fit(heading,self.title_face,self.title.winfo_width()-px(6)))
        if item:
            # Keep the file and its parent visible when the base path is long.
            prefix=f"{item.group}    /    "
            room=self.meta.winfo_width()-self.meta_face.measure(prefix)-px(4)
            self.meta.configure(text=prefix+fit(str(item.path)[::-1],self.meta_face,room)[::-1])
        else:
            self.meta.configure(text="Markdown    /    UTF-8    /    最大 1 MiB")

    def _details(self):
        self._heading()
        if self.split or self.low:
            self.details.pack_forget()
            return
        if not self.details.winfo_manager():
            self.details.pack(fill="x",before=self.body)
        if self.compact:
            self.meta.pack_forget()
        elif not self.meta.winfo_manager():
            self.meta.pack(fill="x",pady=px((3,8)),before=self.intro)
        limit=32 if self.compact else 100
        summary=self.active.summary if self.active else "在下方粘贴说明，或从左侧导入 Markdown 文件。"
        self.intro.configure(text=summary[:limit]+("…" if len(summary)>limit else ""))

    def _save_key(self,_):
        if self.winfo_ismapped():
            self._save()
            return "break"

    def _focus_search(self,_):
        if self.winfo_ismapped() and not self.split:
            self.search.focus_set()
            self.search.selection_range(0,"end")
            return "break"

    def _prompt(self):
        if self.query.get() or self.search.focus_get() is self.search:
            self.prompt.place_forget()
        else:
            self.prompt.place(x=px(6),rely=.5,anchor="w")

    def _first(self,_):
        ids=self.listing.get_children()
        if ids:
            self.listing.focus_set()
            self.listing.focus(ids[0])
            self.listing.selection_set(ids[0])
            self.listing.see(ids[0])
        return "break"

    def _clear_filter(self):
        self.group.set("全部")
        self.query.set("")
        self.search.focus_set()

    def _draft_status(self):
        draft=self.has_draft()
        self.hint.configure(text="未保存  ·  Ctrl+S" if draft else "仅编辑副本",fg="#916018" if draft else MUTED)

    def _modified(self,_):
        if self.edit.edit_modified():
            self.edit.edit_modified(False)
            self._draft_status()

    def _text(self):
        return self.edit.get("1.0","end-1c")

    def has_draft(self):
        return self._text()!=self.baseline

    def _allow(self):
        return not self.has_draft() or messagebox.askyesno("Skill 草稿","有未保存的修改，确认放弃？",parent=self,default="no")

    def refresh(self):
        self._reload(None)

    def _reload(self,preferred):
        self.generation+=1
        ticket=self.generation
        q=Queue()
        self.count.configure(text="读取中…")
        def scan(extras):
            try:
                q.put(_scan(self.folder,extras))
            except Exception as exc:
                q.put(exc)
        def done():
            if ticket!=self.generation:
                return
            try:
                result=q.get_nowait()
            except Empty:
                self.after(45,done)
                return
            if isinstance(result,Exception):
                self.count.configure(text="未能刷新");self.notify(str(result));return
            self.items,self.skipped=result
            if self.skipped and self.winfo_ismapped():
                self.notify(f"读取本机 Skill 时已跳过 {self.skipped} 份")
            if not self.has_draft():
                path=preferred or getattr(self.active,"path",None)
                target=next((s for s in self.items if s.path==path),None)
                self._show(target or next((s for s in self.items if self.group.get() in ("全部",s.group)),None))
            elif self.split:
                self._picks()
            self._filter()
        Thread(target=scan,args=(tuple(self.extras),),daemon=True).start()
        self.after(45,done)

    def _filter(self):
        self._prompt()
        what=self.query.get().strip().casefold()
        self.listing.delete(*self.listing.get_children())
        for idx,item in enumerate(self.items):
            if self.group.get() not in ("全部",item.group):
                continue
            if what and what not in item.name.casefold() and what not in item.text.casefold():
                continue
            iid=str(idx)
            self.listing.insert("","end",iid=iid,values=(item.group,item.list_title))
            if item.path==getattr(self.active,"path",None):
                self.listing.focus(iid)
                self.listing.selection_set(iid)
                self.listing.see(iid)
        n=len(self.listing.get_children())
        count=f"{n} / {len(self.items)}" if n!=len(self.items) else f"{n} 份"
        self.count.configure(text=count)
        if n:
            self.empty.place_forget()
        else:
            self.empty.place(relx=.5,rely=.35,anchor="center")
            if self.items:
                self.empty_label.configure(text="没有匹配的 Skill")
                self.reset_filter.pack()
            else:
                self.empty_label.configure(text="未找到本机 Skill\n可导入文件或添加目录")
                self.reset_filter.pack_forget()

    def _select(self,_):
        ids=self.listing.selection()
        if ids:
            item=self.items[int(ids[0])]
            if item.path!=getattr(self.active,"path",None):
                if self._allow():
                    self._show(item)
                else:
                    self._filter()

    def _show(self,item):
        self.active=item
        self._details()
        self.baseline=item.text if item else ""
        self.edit.delete("1.0","end");self.edit.insert("1.0",self.baseline)
        self.edit.mark_set("insert","1.0");self.edit.yview_moveto(0);self.edit.edit_reset()
        self._draft_status()
        if self.split:
            self._picks()

    def _new(self):
        if self._allow():
            self.listing.selection_remove(*self.listing.selection());self._show(None)
            self.edit.insert("1.0","---\nname: my-skill\ndescription: 简述用途与使用时机\n---\n\n# 工作步骤\n\n")
            self.edit.focus_set()

    def _extra(self):
        path=filedialog.askdirectory(parent=self,title="选择包含 SKILL.md 的目录（仅本次会话）")
        if path and self._allow():
            self.extras.append(Path(path));self.group.set("外部");self.query.set("")
            self._show(None);self.refresh()

    def _compare(self):
        self.split=not self.split
        self.compare.configure(text="结束对照" if self.split else "并排对照")
        self._details()
        if self.split:
            self.left.grid_remove()
            self.edit_bar.pack(fill="x",before=self.edit.master)
            self.body.columnconfigure(1,weight=1,uniform="side")
            self.other.grid(row=0,column=1,sticky="nsew",padx=px((10,0)));self._picks()
        else:
            self.edit_bar.pack_forget()
            self.other.grid_remove();self.body.columnconfigure(1,weight=0,uniform="")
            self.ref_items=[]
            self.pick.set("")
            self.pick.configure(values=())
            self.sample.configure(state="normal")
            self.sample.delete("1.0","end")
            self.sample.configure(state="disabled")
            self.left.grid()

    def _picks(self):
        self.ref_items=[s for s in self.items if s.path!=getattr(self.active,"path",None)]
        self.pick.set("")
        self.pick.configure(values=[f"{i+1}. {s.caption}" for i,s in enumerate(self.ref_items)])
        if self.ref_items:
            self.pick.current(0)
        self._reference()

    def _reference(self):
        idx=self.pick.current()
        self.insert.configure(state="normal" if idx>=0 else "disabled")
        self.sample.configure(state="normal");self.sample.delete("1.0","end")
        self.sample.insert("1.0",self.ref_items[idx].text if idx>=0 else "结束对照后，请先从左侧导入另一份说明文件。")
        self.sample.yview_moveto(0);self.sample.edit_reset();self.sample.configure(state="disabled")

    def _insert(self):
        if not self.sample.tag_ranges("sel"):
            self.notify("请先在右侧选中要插入的内容");return
        self.edit.insert("insert",self.sample.get("sel.first","sel.last"))
        self.edit.see("insert");self.edit.focus_set()
        self.notify("已插入选段，检查后保存副本")

    def _import(self):
        file=filedialog.askopenfilename(parent=self,title="导入为本地副本",filetypes=[("Markdown","*.md")])
        if file and self._allow():
            try:
                self._store(_read(Path(file),"副本").text)
            except (OSError,ValueError) as exc:
                self.notify(f"未导入 · {exc}")

    def _store(self,text):
        self.folder.mkdir(parents=True,exist_ok=True)
        _regular(self.folder)
        files=list(self.folder.glob("*.md"))
        if len(files)>=2048 or sum(p.lstat().st_size for p in files)+len(text.encode())>64*MB:
            raise ValueError("已达迁移上限，请先导出 Markdown")
        dest=self.folder/(uuid.uuid4().hex+".md")
        _write(dest,text)
        self.baseline=self._text();self.group.set("全部");self.query.set("")
        self._draft_status()
        self._reload(dest);self.notify("已保存副本 · 原件未变")

    def _save(self):
        try:
            self._store(self._text())
        except (OSError,ValueError) as exc:
            self.notify(f"未保存 · {exc}")

    def _export(self):
        file=filedialog.asksaveasfilename(parent=self,title="导出为新的 Markdown 文件",defaultextension=".md",
                                          initialfile="Skill-"+datetime.now().strftime("%Y%m%d-%H%M%S")+".md",
                                          filetypes=[("Markdown","*.md")])
        if file:
            try:
                _write(Path(file),self._text());self.notify("已导出 Markdown")
            except FileExistsError:
                self.notify("文件已存在，请换一个名字以保留原件")
            except (OSError,ValueError) as exc:
                self.notify(f"未导出 · {exc}")
