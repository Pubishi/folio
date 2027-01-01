"""Read local SKILL.md files as text only. Saved copies share Folio's portable format."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from display import px, FACE, wrap, workarea
from queue import Queue, Empty
from threading import Thread
from typing import Callable
import stat
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import uuid


MB = 1024 * 1024
INK, TEAL, MUTED = "#202B29", "#116858", "#61736B"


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
    text: str
    mtime: float

    @property
    def caption(self):
        when = datetime.fromtimestamp(self.mtime).strftime(" %m-%d %H:%M") if self.group == "副本" else ""
        return f"{self.group} · {self.name}{when}"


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
    return _Skill(path, group, name[:90], desc[:240], text, info.st_mtime)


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
                size += len(item.text)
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
        _,y0,_,y1=workarea(self)
        short=y1-y0 < px(606)
        low=y1-y0 < px(455)
        self.summary_length=35 if short else 110
        self.folder = Path(root)/"Skills"
        self.notify = notify
        self.active = None
        self.items, self.extras, self.ref_items = [], [], []
        self.generation, self.skipped, self.split, self.baseline = 0,0,False,""
        style = ttk.Style(self)
        style.configure("FolioSkill.TFrame",background="white")
        style.configure("FolioSkill.TLabel",background="white",foreground=INK,font=(FACE,11))
        primary_text = TEAL if style.theme_use() in {"vista","xpnative","aqua"} else "white"
        style.configure("FolioSkill.TButton",background=TEAL,foreground=primary_text,padding=px((10,2 if short else 6)),font=(FACE,11))
        style.map("FolioSkill.TButton",background=[("active","#155948")])
        self.configure(style="FolioSkill.TFrame",padding=px((12,3 if short else 12)))
        def pane(p):
            return ttk.Frame(p,style="FolioSkill.TFrame")
        def label(p,text="",**kwargs):
            return ttk.Label(p,style="FolioSkill.TLabel",text=text,**kwargs)
        def action(p,caption,func,primary=False):
            b=ttk.Button(p,text=caption,command=func,width=-1,**({"style":"FolioSkill.TButton"} if primary else {}))
            b.pack(side="right",padx=px((6,0)))
            return b
        def area(p):
            frame=pane(p); frame.pack(fill="both",expand=True)
            scroll=ttk.Scrollbar(frame); scroll.pack(side="right",fill="y")
            field=tk.Text(frame,wrap="word",width=1,height=1,font=(FACE,12),undo=True,maxundo=50,fg=INK,bg="white",
                          highlightthickness=px(1),highlightbackground="#DCE5DF",highlightcolor=TEAL,
                          bd=0,padx=px(10),pady=px(8),spacing2=px(2),spacing3=px(3),exportselection=False,yscrollcommand=scroll.set)
            scroll.config(command=field.yview); field.pack(fill="both",expand=True)
            return field
        bar=pane(self); bar.pack(fill="x",pady=px((0,3 if short else 10)))
        action(bar,"导入文件",self._import,True)
        action(bar,"添加目录",self._extra)
        action(bar,"刷新",self.refresh)
        action(bar,"新建",self._new)
        self.count=label(bar,"正在读取本地说明…",foreground=MUTED)
        self.count.pack(side="left")
        notice="仅本机 Markdown，不含附件，不安装、不执行。" if short else "仅浏览本机可发现的说明。副本只含 Markdown，不含脚本或附件，不安装、不执行，不同步云端。"
        if not low:
            wrap(label(self,notice,foreground=MUTED,justify="left",font=(FACE,10))).pack(side="bottom",fill="x",pady=px((4 if short else 9,0)))
        self.center=pane(self); self.center.pack(fill="both",expand=True)
        self.center.columnconfigure(1,weight=1);self.center.rowconfigure(0,weight=1)
        self.left=pane(self.center); self.left.grid(row=0,column=0,sticky="nsew",padx=px((0,15)))
        label(self.left,"搜索名称、摘要或正文",foreground=MUTED).pack(fill="x")
        filt=pane(self.left);filt.pack(fill="x",pady=px((6,8)))
        self.group=ttk.Combobox(filt,values=("全部","副本","个人","插件","外部"),state="readonly",width=6)
        self.group.current(0);self.group.pack(side="left",padx=px((0,5)))
        self.group.bind("<<ComboboxSelected>>",lambda e:self._filter())
        self.query=tk.StringVar(self)
        ttk.Entry(filt,textvariable=self.query,width=14).pack(fill="x")
        self.query.trace_add("write",lambda *_:self._filter())
        rail=ttk.Scrollbar(self.left); rail.pack(side="right",fill="y")
        self.listing=ttk.Treeview(self.left,show="tree",height=3,selectmode="browse",yscrollcommand=rail.set)
        self.listing.column("#0",width=px(231),minwidth=px(90),stretch=True)
        rail.config(command=self.listing.yview);self.listing.pack(fill="both",expand=True)
        self.listing.bind("<<TreeviewSelect>>",self._select)
        main=pane(self.center);main.grid(row=0,column=1,sticky="nsew")
        top=pane(main);top.pack(fill="x")
        self.compare=action(top,"并排对照",self._compare)
        self.title=label(top,"新建 Skill",font=(FACE,12,"bold"),width=1,foreground=TEAL);self.title.pack(fill="x",expand=True)
        self.meta=label(main,font=(FACE,10),width=1,foreground=MUTED)
        if not low:self.meta.pack(fill="x",pady=px((1,2) if short else (4,6)))
        self.intro=label(main,text="简介取自 description 或正文首段。",width=1,background="#EEF6F2",padding=px(3 if short else 9))
        self.intro.pack(fill="x",pady=px((0,3 if short else 8)))
        if not low:wrap(self.intro,24)
        bottom=pane(main);bottom.pack(fill="x",side="bottom",pady=px((2 if short else 8,0)))
        action(bottom,"保存副本",self._save,True); action(bottom,"导出 .md",self._export)
        action(bottom,"还原",lambda:self._allow() and self._show(self.active))
        self.hint=label(bottom,"编辑不改变原件",foreground=MUTED,width=1);self.hint.pack(fill="x",expand=True)
        self.body=pane(main);self.body.pack(fill="both",expand=True)
        self.body.rowconfigure(0,weight=1);self.body.columnconfigure(0,weight=1,uniform="side")
        first=pane(self.body);first.grid(row=0,column=0,sticky="nsew")
        self.edit=area(first)
        self.edit.bind("<<Modified>>",self._modified)
        self.edit.bind("<Control-s>",lambda _:(self._save(),"break")[1])
        self.other=pane(self.body)
        self.pick=ttk.Combobox(self.other,width=1,state="readonly");self.pick.pack(fill="x",pady=px((0,6)))
        self.pick.bind("<<ComboboxSelected>>",lambda _:self._reference())
        insert=pane(self.other);insert.pack(side="bottom",fill="x",pady=px((8,0)))
        action(insert,"插入选段",self._insert)
        label(insert,"选中右侧文字，插入左侧光标处",foreground=MUTED,width=1).pack(fill="x")
        self.sample=area(self.other);self.sample.configure(state="disabled",background="#F8FAF9")
        self.bind("<Map>",lambda e: self.refresh() if self.generation==0 else None)

    def _modified(self,_):
        if self.edit.edit_modified():
            self.edit.edit_modified(False)
            self.hint.configure(text="草稿 · Ctrl+S 保存副本" if self.has_draft() else "编辑不改变原件")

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
        self.count.configure(text="正在读取本机说明…")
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
        what=self.query.get().strip().casefold()
        self.listing.delete(*self.listing.get_children())
        for idx,item in enumerate(self.items):
            if self.group.get() not in ("全部",item.group):
                continue
            if what and what not in item.name.casefold() and what not in item.text.casefold():
                continue
            iid=str(idx)
            self.listing.insert("","end",iid=iid,text=item.caption)
            if item.path==getattr(self.active,"path",None):
                self.listing.selection_set(iid);self.listing.see(iid)
        n=len(self.listing.get_children())
        self.count.configure(text=f"本机技能  ·  {n} / {len(self.items)}"+(f"   已跳过 {self.skipped} 份" if self.skipped else ""))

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
        self.title.configure(text=item.name if item else "新建 Skill")
        self.meta.configure(text=str(item.path) if item else "粘贴或输入 Markdown")
        limit=self.summary_length
        self.intro.configure(text=(item.summary[:limit]+("…" if len(item.summary)>limit else "")) if item else "简介取自 description 或正文首段。")
        self.baseline=item.text if item else ""
        self.edit.delete("1.0","end");self.edit.insert("1.0",self.baseline)
        self.edit.mark_set("insert","1.0");self.edit.yview_moveto(0);self.edit.edit_reset()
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
        if self.split:
            self.left.grid_remove();self.body.columnconfigure(1,weight=1,uniform="side")
            self.other.grid(row=0,column=1,sticky="nsew",padx=px((10,0)));self._picks()
        else:
            self.other.grid_remove();self.body.columnconfigure(1,weight=0,uniform="")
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
        self.sample.configure(state="normal");self.sample.delete("1.0","end")
        self.sample.insert("1.0",self.ref_items[idx].text if idx>=0 else "请先导入另一份说明文件。")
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
        self.hint.configure(text="编辑不改变原件")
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
