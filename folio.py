"""拾页 | Folio · desktop edition for Python 3.10+, no third-party libraries."""
import sys,os,queue,re,datetime as dt,tkinter as tk,threading
from tkinter import ttk,messagebox,filedialog
from pathlib import Path
from portable_data import Store,safe_link
import desktop
import display as ui
from display import px, wrap

BASE=Path(__file__).resolve().parent
GREEN='#106856'; INK='#213630'; SAGE='#dfefe7'; MUTED='#5d746b'; BG='#f5f8f6'
F=ui.FACE
KINDS=['全部','收藏','稍后读','灵感']
def storage_home():
    system=Path(os.environ.get("LOCALAPPDATA",Path.home()/'.local'/'share'))
    # A remapped per-process profile can vanish after exit and may not support
    # atomic replaces. Keep that profile's data separate from a regular install.
    isolated=desktop.WINDOWS and '#!sandbox.' in str(system).lower()
    if isolated:return BASE/'FolioData'
    return system/'Folio'/'portable-v1'
def trim(text,n=34):
    s=' '.join(text.split())
    return s[:n]+('…' if len(s)>n else '')
def phrase(text):
    parts=[p.strip(" *-•>") for p in re.split(r'[\r\n\t|#]+|  +|\*\*|__|\x60',text) if p.strip(" *-•>")]
    return next((p for p in parts if len(p)>=14),max(parts or [text.strip()],key=len))[:30].strip()

def btn(parent,caption,command,primary=False,light=False):
    return tk.Button(parent,text=caption,command=command,bg=GREEN if primary else (parent['bg'] if light else '#eef3ef'),fg='white' if primary else INK,activebackground=SAGE,activeforeground=GREEN,relief='flat',bd=0,cursor='hand2',font=(F,11),padx=px(11),pady=px(7))
def label(p,s='',size=10,fg=INK,bold=False,**kw):
    return tk.Label(p,text=s,font=(F,size+1,'bold' if bold else 'normal'),bg=p['bg'],fg=fg,anchor='w',**kw)
def make_text(p,h=4,size=11):
    return tk.Text(p,height=h,width=10,font=(F,size+1),wrap='word',bg='white',fg=INK,relief='flat',padx=px(9),pady=px(7),spacing2=px(5),spacing3=px(4),highlightthickness=px(1),highlightbackground='#dae3de',highlightcolor=GREEN,undo=True)

class App:
    def __init__(self,w,folder,test=False):
        self.w=w; self.data=Store(folder);self.events=queue.Queue();self.cur=None;self.dlg=None;self.skills=None;self.toast=None;self.bad=[];self.waiting=False
        self.ready=[];self.history=[];self.checkwin=None;self.tracebox=None
        self.sandbox=Path(folder)==BASE/'FolioData'
        w.title('拾页   ·   Folio 0.3'+('    [工作区]' if self.sandbox else ''))
        ui.configure(w)
        width,height=ui.size(w,1120,770,770,535)
        self.short=height<px(535)
        self.low=height<px(390)
        self.read_size=self.data.read_font_size()
        self.reader=None
        w.configure(bg='white')
        if desktop.WINDOWS:
            try:w.iconbitmap(str(BASE/'Folio.ico'))
            except tk.TclError:pass
        w.protocol("WM_DELETE_WINDOW",self.close)
        top=tk.Frame(w,bg='white',padx=px(14),pady=px(3 if self.short else 10));top.pack(fill='x')
        brand=label(top,'拾页',17,GREEN,True);brand.pack(side='left')
        wordmark=label(top,' FOLIO',10,MUTED,True);wordmark.pack(side='left',padx=px((1,22)))
        self.tabs=[]
        for i,n in enumerate(['对话收藏','Skill 工作台','备份与迁移']):
            b=btn(top,n,lambda i=i:self.tab(i),light=True);b.pack(side='left',padx=px(2));self.tabs.append(b)
        capture=btn(top,'从剪贴板收藏',self.from_clip,True);capture.pack(side='right')
        manual=btn(top,'手动收藏',lambda:self.edit(None),light=True);manual.pack(side='right',padx=px(2))
        diag=btn(top,'连接检查',self.inspect,light=True);diag.pack(side='right')
        def resize_top(available):
            narrow=available<px(900)
            tiny=available<px(735)
            if narrow: wordmark.pack_forget()
            elif not wordmark.winfo_manager(): wordmark.pack(side='left',padx=px((1,22)),after=brand)
            for button in self.tabs+[capture,manual,diag]:
                button.configure(padx=px(5 if tiny else 7 if narrow else 11),pady=px(3 if self.short else 7))
            brand.configure(text='拾页' if not tiny else '',font=(F,15 if narrow else 18,'bold'))
            capture.configure(text='剪贴板收藏' if tiny else '从剪贴板收藏')
            diag.configure(text='检查' if tiny else '连接检查')
        resize_top(width)
        top.bind('<Configure>',lambda event:resize_top(event.width))
        tk.Frame(w,bg='#e0e8e3',height=px(1)).pack(fill='x')
        foot=tk.Frame(w,bg=BG,padx=px(15),pady=px(2 if self.short else 6));foot.pack(fill='x',side='bottom')
        self.status=wrap(label(foot,'',9,MUTED,justify='left'));self.status.pack(fill='x',expand=True)
        self.frames=[tk.Frame(w,bg='white') for i in range(3)]
        lib=self.frames[0]
        rail=tk.Frame(lib,bg=BG,width=px(350),padx=px(10),pady=px(6 if self.short else 14));rail.pack(side='left',fill='y');rail.pack_propagate(False)
        self.q=tk.StringVar();self.group=tk.StringVar(value='全部项目');self.kind='全部'
        label(rail,'搜索原文、标题或笔记',9,MUTED).pack(fill='x',pady=px((0,4)))
        self.box=ttk.Entry(rail,textvariable=self.q);self.box.pack(fill='x',ipady=px(5))
        r=tk.Frame(rail,bg=BG);r.pack(fill='x',pady=px(10));self.filters={}
        for k in KINDS:
            b=btn(r,k,lambda k=k:self.filter(k),light=True);b.config(padx=px(6));b.pack(side='left',expand=True,fill='x');self.filters[k]=b
        bar=tk.Frame(rail,bg=BG);bar.pack(fill='x')
        self.n=label(bar,'',9,MUTED);self.n.pack(side='right',padx=px(5))
        self.project=ttk.Combobox(bar,textvariable=self.group,state='readonly',width=18)
        self.project.pack(fill='x',expand=True,ipady=px(3));self.project.bind('<<ComboboxSelected>>',lambda e:self.refresh())
        self.q.trace_add('write',lambda *_:self.refresh())
        style=ttk.Style(w);style.configure('Clips.Treeview',rowheight=px(49),font=(F,11),background=BG,fieldbackground=BG,foreground=INK,borderwidth=0)
        style.map('Clips.Treeview',background=[('selected',SAGE)],foreground=[('selected',GREEN)])
        self.tree=ttk.Treeview(rail,columns=('what','title'),show='',selectmode='browse',style='Clips.Treeview')
        for key,n in [('what',76),('title',220)]:self.tree.column(key,width=px(n),stretch=(key=='title'))
        scroll=ttk.Scrollbar(rail,command=self.tree.yview);scroll.pack(fill='y',side='right',pady=px((10,0)))
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(fill='both',expand=True,pady=px((10,0)))
        self.tree.bind('<<TreeviewSelect>>',lambda e:self.select())
        self.tree.bind('<Double-1>',lambda e:self.jump() if self.tree.identify_row(e.y) else None)
        self.right=tk.Frame(lib,bg='white',padx=px(27),pady=px(22));self.right.pack(fill='both',expand=True)
        def size_lib(wide,high):
            rail.configure(width=min(px(350), max(px(250),round(.335*wide))))
            self.right.configure(padx=px(10 if wide<px(880) else 24),pady=px(4 if self.short else 10 if high<px(535) else 18))
        size_lib(width,height)
        lib.bind('<Configure>',lambda e:size_lib(e.width,e.height))
        for sequence,step in [('<Control-plus>',1),('<Control-equal>',1),('<Control-minus>',-1),('<Control-0>',0)]:
            self.w.bind(sequence,lambda e,step=step:self.zoom(step) if lib.winfo_ismapped() and not self.dlg else None)
        self.w.bind('<Control-f>',lambda e:self.box.focus_set() if lib.winfo_ismapped() and not self.dlg else None)
        self.tab(0);self.refresh()
        if not test:
            desktop.listen(self.events);w.after(80,self.poll)
    def zoom(self,step):
        if self.reader and self.reader.winfo_exists():
            self.read_size=min(28,max(10,self.read_size+step)) if step else 13
            self.reader.config(font=(F,self.read_size))
            try:
                self.data.set_font_size(self.read_size)
            except OSError:
                self.say('本次字号已调整，未能保存到本机。')
                return
            self.say(f'正文字号 {self.read_size} 磅    ·    Ctrl + 加减号调整，Ctrl + 0 还原')
    def say(self,s):self.status.config(text=trim(str(s),112))
    def log(self,s):
        self.history.append(dt.datetime.now().strftime('%H:%M:%S')+'   '+s)
        self.history=self.history[-30:]
        if self.checkwin and self.checkwin.winfo_exists():
            self.tracebox.config(state='normal');self.tracebox.delete('1.0','end')
            self.tracebox.insert('1.0',self.report());self.tracebox.config(state='disabled')
    def report(self):
        return '\n'.join(['快捷键   Ctrl + Alt + '+(' / '.join(self.ready) or '暂无可用')]+
            (['注册失败   '+' / '.join(self.bad)] if self.bad else [])+
            (['工作区实例，数据在程序目录的 FolioData 文件夹。'] if self.sandbox else [])+
            ['','本次运行的最近操作']+list(reversed(self.history)))
    def inspect(self):
        if self.checkwin and self.checkwin.winfo_exists():self.checkwin.lift();return
        d=self.checkwin=tk.Toplevel(self.w);d.title('拾页 · 连接检查');d.configure(bg='white',padx=px(18),pady=px(14))
        ui.size(d,600,490,455,325)
        label(d,'客户端连接检查',14,GREEN,True).pack(fill='x')
        wrap(label(d,'在 ChatGPT 或 Dot 里划选一段文字，按 Ctrl + Alt + D。\n打开拾页点「回到原文」，最后确认原文是否高亮。',10,MUTED,justify='left')).pack(fill='x',pady=px(9))
        btn(d,'复制诊断摘要',lambda:self.clip(self.report()),True).pack(side='bottom',anchor='e')
        label(d,'只显示本次操作步骤，不含原文、网址或窗口标题。',9,MUTED).pack(side='bottom',fill='x')
        self.tracebox=make_text(d,8,10);self.tracebox.pack(fill='both',expand=True,pady=px((0,8)))
        self.tracebox.insert('1.0',self.report());self.tracebox.config(state='disabled')
    def clip(self,s):
        self.w.clipboard_clear();self.w.clipboard_append(s);self.w.update_idletasks();self.say('已复制')
    def tab(self,i):
        for j,b in enumerate(self.tabs):
            b.config(fg=GREEN if i==j else INK,bg=SAGE if i==j else 'white');self.frames[j].pack_forget()
        p=self.frames[i];p.pack(fill='both',expand=True)
        if i==1 and self.skills is None:
            from portable_skills import Skills
            self.skills=Skills(p,self.data.root,self.say);self.skills.pack(fill='both',expand=True)
        if i==2:self.backup(p)
        self.say(['Ctrl + Alt + D  收藏选区      ·      Ctrl + Alt + J  打开拾页      ·      Ctrl + Alt + H  定位所选收藏' if desktop.WINDOWS else '本机保存    ·    在本平台请复制后手动收藏','使用本地副本，原文件保持不变','明文保存，请妥善保管备份'][i])
        if self.bad:self.show_bad()
    def show_bad(self):
        self.say('快捷键未注册   Ctrl + Alt + '+' / '.join(self.bad)+'   ·   复制原文后点「从剪贴板收藏」')
        if not self.cur and hasattr(self,'tips') and self.tips.winfo_exists():
            self.tips.config(text='当前有快捷键不可用。先复制文字，再点「从剪贴板收藏」。\n\n如需关联原文，在原对话按 Ctrl + Alt + L 复制链接，再回来点「补链接」。')
    def filter(self,k):self.kind=k;self.refresh()
    def refresh(self,pick=None,reset=False):
        if reset:
            self.kind='全部';self.group.set('全部项目')
            if self.q.get():self.q.set('')
        q=self.q.get().strip().casefold().split()
        for k,b in self.filters.items():b.config(bg=SAGE if k==self.kind else BG,fg=GREEN if k==self.kind else MUTED)
        self.groups=sorted({c['Project'] for c in self.data.clips if c['Project']})
        self.project['values']=['全部项目',*self.groups]
        if self.group.get() not in self.groups:self.group.set('全部项目')
        group=self.group.get()
        rows=[c for c in self.data.clips if (group=='全部项目' or c['Project']==group) and (self.kind=='全部' or self.kind==c['Kind']) and all(t in ' '.join(c[x] for x in ['Title','Text','Note','Source','Project']).casefold() for t in q)]
        if self.kind=='稍后读':rows.sort(key=lambda c:c['Read'])
        self.rows={c['Id']:c for c in rows}
        self.tree.delete(*self.tree.get_children())
        for c in rows:
            self.tree.insert('','end',iid=c['Id'],values=(('✓ ' if c['Read'] else '')+c['Kind'],trim(c['Title'] or c['Text'],16)))
        self.n.config(text=f'{len(rows)} 条')
        wanted=pick or (self.cur or {}).get('Id')
        if rows:
            target=wanted if wanted in self.rows else rows[0]['Id']
            self.tree.selection_set(target);self.tree.see(target)
        self.select()
    def select(self):
        ids=self.tree.selection();c=self.rows.get(ids[0]) if ids else None
        if c is not None and c is self.cur:return
        self.cur=c
        p=self.right
        for child in p.winfo_children():child.destroy()
        if not c:
            p=ui.scroll_page(p)
            label(p,'快速开始',10,GREEN,True).pack(fill='x',pady=px((28,8)))
            label(p,'收藏一段，随时回来读。' if not self.data.clips else '没有匹配的收藏',18,INK,True).pack(fill='x')
            tips='在 ChatGPT 或 Dot 的桌面窗口里选中文字，按 Ctrl + Alt + D。\\n\\n没取得链接时，原文仍会保留。选中这条收藏，切回原对话，再按 Ctrl + Alt + H 定位。\\n\\n快捷键使用系统剪贴板。使用期间保持拾页运行，可以最小化。' if desktop.WINDOWS else '复制一段原文后点「手动收藏」。导入 Windows 的 ZIP 可继续整理资料。全局快捷键仅限 Windows。'
            self.tips=wrap(label(p,tips.replace('\\n','\n'),11,MUTED,justify='left',wraplength=px(505)))
            self.tips.pack(fill='x',pady=px(22))
            if self.bad:self.show_bad()
            btn(p,'从剪贴板收藏',self.from_clip,True).pack(anchor='w')
            return
        bar=tk.Frame(p,bg='white');bar.pack(fill='x')
        btn(bar,'编辑',lambda:self.edit(c),light=True).pack(side='right')
        for sign,step in [('A＋',1),('A－',-1)]:
            b=btn(bar,sign,lambda k=step:self.zoom(k),light=True)
            b.configure(padx=px(6),fg=GREEN)
            b.pack(side='right')
        heading=c['Title'] or c['Text']
        label(bar,trim(heading,20) if self.short else c['Kind']+'    /    '+trim(c['Project'] or '未分组',25),10,GREEN,True).pack(fill='x',expand=True)
        if not self.short:
            head=label(p,trim(heading,40),16,INK,True,justify='left',wraplength=px(485));head.pack(fill='x',pady=px((8,5)))
            wrap(head)
        date=dt.datetime.strptime(c['Created'][:-2],'%Y-%m-%dT%H:%M:%S.%f').replace(tzinfo=dt.timezone.utc).astimezone().strftime('%Y.%m.%d   %H:%M')
        if not self.low:
            label(p,date+'      '+trim(c['Source'] or '手动收藏',35),9,MUTED).pack(fill='x',pady=px((0,3 if self.short else 14)))
        buttons=tk.Frame(p,bg='white');buttons.pack(side='bottom',fill='x',pady=px((4 if self.short else 14,0)))
        btn(buttons,'回到原文 ↗' if c['Link'] else '定位方法',self.jump,True).pack(side='right')
        btn(buttons,'复制原文',lambda:self.clip(c['Text'])).pack(side='left')
        btn(buttons,'标为未读' if c['Read'] else '标为已读',lambda:self.save({**c,'Read':not c['Read']})).pack(side='left',padx=px(6))
        btn(buttons,'删除',self.remove,light=True).pack(side='left')
        def fit_actions(e):
            for child in buttons.winfo_children():
                child.configure(padx=px(4 if e.width<px(400) else 9))
        buttons.bind('<Configure>',fit_actions)
        box=tk.Frame(p,bg=BG,padx=px(9),pady=px(2 if self.short else 7));box.pack(side='bottom',fill='x',pady=px((3 if self.short else 10,0)))
        btn(box,'复制短句',lambda:self.clip(c['Anchor'])).pack(side='right')
        if not c['Link']:btn(box,'补链接',self.attach,light=True).pack(side='right')
        label(box,'对话链接已保存' if c['Link'] else '无链接 · 请切回原对话定位',9,GREEN,True).pack(fill='x')
        label(box,trim(c['Anchor'],31),9,MUTED).pack(fill='x')
        if self.short:
            for row in (bar,buttons,box):
                for widget in row.winfo_children():
                    if isinstance(widget,tk.Button):widget.configure(pady=px(2),padx=px(4))
        self.reader=t=make_text(p,4,self.read_size-1);t.config(highlightthickness=px(0),padx=px(0),spacing2=px(7),spacing3=px(6))
        sb=ttk.Scrollbar(p,command=t.yview);sb.pack(side='right',fill='y');t.configure(yscrollcommand=sb.set)
        t.pack(fill='both',expand=True)
        if c['Note']:t.tag_config('note',foreground='#906632',background='#fff8e9');t.insert('end','笔记  ·  '+c['Note']+'\n\n','note')
        t.insert('end',c['Text']);t.config(state='disabled')
    def from_clip(self):
        try:
            text=self.w.clipboard_get().strip()
            if not text:raise ValueError('没有可收藏的文字')
            if len(text)>200000:raise ValueError('每段最多 20 万字符，请分段收藏。')
            if safe_link(text):
                if self.cur and not self.cur['Link'] and messagebox.askyesno('补上链接','把剪贴板里的对话地址关联到当前收藏？',parent=self.w):self.attach()
                else:self.say('已识别对话地址。请先复制一段原文并收藏，再补链接。')
                return
            self.tab(0)
            row=dict(Text=text,Source='剪贴板',Title=trim(text),Anchor=phrase(text),Kind=self.kind if self.kind!='全部' else '收藏',Project=self.group.get() if self.group.get()!='全部项目' else '')
            current=next((x for x in self.data.clips if x['Text']==text and x['Project']==row['Project'] and x['Source']=='剪贴板'),None)
            if current:self.refresh(current['Id'],True);self.say('这个项目中已有同一条摘录。');return
            self.save(row,True)
            self.log('剪贴板选文已保存到本地')
            self.say('已收藏。可在原对话按 Ctrl + Alt + L，再点「补链接」。')
        except tk.TclError:self.say('请先复制一段纯文本。')
        except Exception as exc:messagebox.showerror('收藏未完成',str(exc),parent=self.w)
    def attach(self):
        if not self.cur:return
        try:url=safe_link(self.w.clipboard_get())
        except tk.TclError:url=''
        if not url:
            messagebox.showinfo('补链接','在原对话中按 Ctrl + Alt + L 复制对话链接，再点「补链接」。不支持的对话可以只保留原文。',parent=self.w);return
        self.save({**self.cur,'Link':url});self.log('已补充原对话链接');self.say('已关联对话链接')
    def save(self,c,reset=False):
        saved=self.data.save(c);self.refresh(saved['Id'],reset);self.say('已保存到本机');return saved
    def remove(self):
        if self.cur and messagebox.askyesno('删除收藏','确定删除此条收藏和笔记？原对话不会被删除。',parent=self.w):
            self.data.remove(self.cur['Id']);self.refresh()
    def edit(self,old):
        if self.dlg:return
        c=old or {};d=tk.Toplevel(self.w);self.dlg=d;d.title('编辑收藏' if old else '手动收藏');d.transient(self.w);d.configure(bg='white',padx=px(20),pady=px(15))
        ui.size(d,630,710,470,415)
        def cancel():self.dlg=None;d.destroy()
        d.protocol("WM_DELETE_WINDOW",cancel);d.bind('<Escape>',lambda e:cancel())
        actions=tk.Frame(d,bg='white');actions.pack(side='bottom',fill='x',pady=px((11,0)))
        form=ui.scroll_page(d)
        def entry(title,key):
            wrap(label(form,title,9,MUTED)).pack(fill='x',pady=px((7,3)))
            x=ttk.Entry(form);x.pack(fill='x',ipady=px(3));x.insert(0,c.get(key,''));return x
        label(form,'原文',10,INK,True).pack(fill='x')
        text=make_text(form,4,11);text.pack(fill='both',expand=True,pady=px((3,0)));text.insert('1.0',c.get('Text',''))
        title=entry('标题   ·   留空自动生成','Title')
        row=tk.Frame(form,bg='white');row.pack(fill='x',pady=px((9,0)))
        def combo(caption,items,value,col,weight):
            row.columnconfigure(col,weight=weight,uniform='combo')
            label(row,caption,9,MUTED).grid(row=0,column=col,sticky='ew',pady=px((0,3)))
            cb=ttk.Combobox(row,values=items,width=1);cb.set(value)
            cb.grid(row=1,column=col,sticky='ew',padx=px((0,4)),ipady=px(3))
            return cb
        kind=combo('标记',KINDS[1:],c.get('Kind',self.kind if self.kind!='全部' else '收藏'),0,3);kind.config(state='readonly')
        proj=combo('项目',self.groups,c.get('Project',self.group.get() if self.group.get()!='全部项目' else ''),1,5)
        src=combo('来源',['ChatGPT','Dot','手动收藏'],c.get('Source','ChatGPT'),2,5)
        link=entry('原对话链接   ·   可选，在客户端按 Ctrl + Alt + L 复制','Link')
        anchor=entry('定位短句   ·   可填一段独特的连续原文，留空自动提取','Anchor')
        label(form,'笔记',9,MUTED).pack(fill='x',pady=px((8,2)));notes=make_text(form,2,11);notes.pack(fill='x');notes.insert('1.0',c.get('Note',''))
        def commit():
            try:
                raw=text.get('1.0','end-1c').strip();url=link.get().strip()
                if url and not safe_link(url):raise ValueError('只接受现有私人对话地址。未识别的链接可暂时留空。')
                if len(anchor.get().strip())>180:raise ValueError('请使用短于 180 字的定位文字。')
                self.save(dict(c,Title=title.get().strip() or trim(raw),Text=raw,Link=url,Kind=kind.get(),Note=notes.get('1.0','end-1c').strip(),Project=proj.get().strip(),Source=src.get().strip(),Anchor=anchor.get().strip() or phrase(raw)),True)
                self.tab(0);cancel()
            except Exception as e:messagebox.showerror('无法保存',str(e),parent=d)
        btn(actions,'保存收藏',commit,True).pack(side='right')
        btn(actions,'取消',cancel,light=True).pack(side='right',padx=px(8))
        d.bind('<Control-Return>',lambda e:commit());d.grab_set();text.focus_set()

    def backup(self,host):
        for child in host.winfo_children():child.destroy()
        p=ui.scroll_page(host);p.configure(padx=px(28),pady=px(18))
        label(p,'备份与迁移',18,INK,True).pack(fill='x')
        label(p,'仅保存在本机，导出文件未加密。请通过可信渠道转移到其他设备。',10,MUTED).pack(fill='x',pady=px((6,20)))
        g=tk.Frame(p,padx=px(19),pady=px(18),bg='#eef6f0');g.pack(fill='x')
        n=sum(1 for _ in self.data.skills.glob('*.md'))
        label(g,f'换电脑    ·    {len(self.data.clips)} 条收藏，{n} 份 Skill 副本',12,GREEN,True).pack(fill='x')
        wrap(label(g,'ZIP 包含选文、笔记、原对话链接、项目和保存的 Skill 文本副本。导入时去重，有冲突的内容分别保留。不会自动同步删除、聊天记录或插件。',10,MUTED,wraplength=px(685),justify='left')).pack(fill='x',pady=px(10))
        act=tk.Frame(g,bg=g['bg']);act.pack(fill='x')
        def saveas(ext):
            path=filedialog.asksaveasfilename(defaultextension='.'+ext,initialfile=dt.datetime.now().strftime('Folio-%Y%m%d-%H%M.')+ext,filetypes=[('Folio','*.'+ext)])
            if path:
                try:
                    if ext=='zip':self.data.export_zip(path)
                    else:self.data.export_html(path,BASE/'Reader.html')
                    self.say('已导出到 '+path)
                except Exception as exc:messagebox.showerror('无法导出',str(exc))
        def load():
            path=filedialog.askopenfilename(filetypes=[('拾页迁移包','*.zip')])
            if path:
                try:
                    msg=self.data.import_zip(path);self.refresh(reset=True)
                    if self.skills:self.skills.refresh()
                    self.tab(2);messagebox.showinfo('合并完成',msg)
                except Exception as exc:messagebox.showerror('无法导入',str(exc))
        btn(act,'导出迁移包',lambda:saveas('zip'),True).pack(side='left')
        btn(act,'导入并合并',load).pack(side='left',padx=px(10))
        label(p,'手机与其他设备',13,INK,True).pack(fill='x',pady=px((20,6)))
        wrap(label(p,'离线阅读版支持搜索和筛选。在支持 JavaScript 的浏览器打开；原对话仍需要相应的账号和设备权限。',10,MUTED,wraplength=px(720),justify='left')).pack(fill='x')
        btn(p,'导出离线网页',lambda:saveas('html')).pack(anchor='w',pady=px(12))
        label(p,'本机数据位置',11,GREEN,True).pack(fill='x',pady=px((7,5)))
        wrap(label(p,str(self.data.root),9,MUTED,wraplength=px(700),justify='left')).pack(fill='x')
    def popup(self,s,c=None):
        self.say(s)
        if self.toast and self.toast.winfo_exists():self.toast.destroy()
        t=tk.Toplevel(self.w);self.toast=t;t.withdraw();t.overrideredirect(True);t.attributes('-topmost',True);t.configure(bg='#edf6ef',padx=px(17),pady=px(14),highlightthickness=px(1),highlightbackground='#afd4c4')
        label(t,s,10,GREEN,True,wraplength=px(310),justify='left').pack(fill='x')
        if c:
            label(t,trim(c['Text'],38),10,INK,wraplength=px(308),justify='left').pack(fill='x',pady=px((7,10)))
            bar=tk.Frame(t,bg=t['bg']);bar.pack(fill='x')
            def mark(k):
                t.destroy();current=next((v for v in self.data.clips if v['Id']==c['Id']),None)
                if not current:return
                if k=='编辑':self.reveal();self.edit(current)
                else:self.save({**current,'Kind':k,'Read':False},True);self.say('已标记为'+k)
            for n in ('稍后读','灵感','编辑'):btn(bar,n,lambda n=n:mark(n),light=True).pack(side='left',padx=px(2))
        t.update_idletasks()
        x0,y0,x1,y1=ui.workarea(t)
        width=min(px(374),x1-x0);height=min(t.winfo_reqheight()+px(5),y1-y0)
        t.geometry(f'{width}x{height}+{max(x0,x1-width-px(20))}+{max(y0,y1-height-px(20))}')
        t.deiconify();t.after(6700,t.destroy)
    def reveal(self):
        self.w.deiconify();self.w.lift();self.tab(0);self.box.focus_set()
    def fallback(self,s):
        try:self.clip(s)
        except tk.TclError:
            self.popup('不能访问系统剪贴板，请手动查找原文。');return
        self.popup('已复制定位短句。请切回原对话，按 Ctrl + F 后粘贴。' if desktop.WINDOWS else '请在原对话中查找已复制的短句。')
    def timeout(self,ticket):
        if self.waiting is not ticket:return
        ticket.set();self.waiting=False
        self.log('查找超时，已恢复快捷键')
        self.popup('定位超时。已停止自动查找，可复制短句手动定位。')
    def jump(self,here=None):
        if self.waiting:return
        c=self.cur
        if not c:self.popup('请在拾页中先选中需要定位的收藏。');return
        if here is None and not c['Link']:
            self.log('未保存链接，需切回原对话')
            if 'H' not in self.ready:
                self.fallback(c['Anchor']);return
            self.clip(c['Anchor']);self.popup('没有链接，已复制短句。切回原对话按 Ctrl + Alt + H，或手动查找短句。');return
        ticket=threading.Event()
        self.log('请求定位当前对话' if here else ('打开网页版链接，需手动查找' if c['Link'].startswith('https:') else '请求打开客户端对话'))
        try:
            if desktop.locate(self.w,c,self.events,here,ticket):
                self.waiting=ticket
                self.w.after(3700 if here else 9600,self.timeout,ticket)
                self.say('正在查找定位短句…')
            else:self.fallback(c['Anchor'])
        except Exception:
            ticket.set();self.waiting=False;self.log('启动定位失败')
            self.fallback(c['Anchor'])
    def poll(self):
        try:
            while not self.events.empty():
                op,payload=self.events.get_nowait()
                if op=='ready':
                    self.ready.append(payload);self.log('已注册快捷键 '+payload);continue
                if op=='bad':
                    self.bad.append(payload);self.show_bad();self.log('未注册快捷键 '+payload);continue
                if op=='progress':
                    if self.waiting is payload[0]:self.log(payload[1])
                    continue
                if op=='located':
                    ticket,ok,term,why=payload
                    if self.waiting is not ticket:continue
                    self.log(why)
                    self.waiting=False
                    if ok:self.popup('已填入查找框，请确认高亮。重复内容可按 Ctrl + G 切换。')
                    elif '窗口已切换' in why:self.popup(why)
                    else:self.fallback(term)
                    continue
                if self.dlg:continue
                if self.waiting:
                    self.waiting.set();self.waiting=False;self.log('新操作已取消上一次定位')
                if op==2:self.reveal()
                elif op==3:self.jump(payload)
                elif op==1:
                    self.log('收到收藏快捷键')
                    try:row=desktop.capture(self.w,payload)
                    except ValueError as e:self.log(str(e));raise
                    self.log('取得新选区  ·  '+('识别为 Dot 窗口' if row['Source']=='Dot' else '客户端窗口'))
                    self.log('取得客户端链接' if row['Link'].startswith('codex:') else '取得网页链接' if row['Link'] else '未取得可识别的对话链接')
                    c=next((x for x in self.data.clips if all(x[k]==row[k] for k in ['Text','Source','Link'])),None)
                    if c:self.refresh(c['Id'],True);msg='已在收藏夹'
                    else:c=self.save(dict(row,Title=trim(row['Text']),Anchor=phrase(row['Text'])),True);msg='已收藏'
                    self.log(msg);self.popup(msg+('   ·   已保存对话链接' if row['Link'] else '   ·   未取得链接'),c)
        except Exception as e:self.popup(str(e))
        finally:self.w.after(85,self.poll)
    def close(self):
        if self.skills and self.skills.has_draft() and not messagebox.askyesno('关闭拾页','还有未保存的 Skill 草稿，确定放弃并退出？'):return
        if self.waiting:self.waiting.set()
        self.w.destroy()

def main():
    if desktop.WINDOWS:
        try:desktop.u.SetProcessDPIAware()
        except Exception:pass
    root=tk.Tk();root.withdraw()
    if not desktop.unique():
        messagebox.showinfo('拾页','拾页已打开。请按 Ctrl + Alt + J。');root.destroy();return
    folder=storage_home()
    try:
        app=App(root,folder)
        root.deiconify()
        root.mainloop()
    except Exception as e:messagebox.showerror('拾页启动失败',str(e),parent=root)
if __name__=='__main__':main()
