"""拾页 | Folio · desktop edition for Python 3.10+, no third-party libraries."""
import os,queue,re,datetime as dt,tkinter as tk,threading,time
from tkinter import ttk,messagebox
from pathlib import Path
from portable_data import Store,safe_link
import desktop
import display as ui
from display import px, wrap

from reading import LibraryView, btn, label, make_text, trim, KINDS, hint_label, rule
from shelf import GREEN, INK, MUTED

BASE=Path(__file__).resolve().parent
F=ui.FACE

def storage_home():
    system=Path(os.environ.get("LOCALAPPDATA",Path.home()/'.local'/'share'))
    # A remapped per-process profile can vanish after exit and may not support
    # atomic replaces. Keep that profile's data separate from a regular install.
    isolated=desktop.WINDOWS and '#!sandbox.' in str(system).lower()
    if isolated:return BASE/'FolioData'
    return system/'Folio'/'portable-v1'
def phrase(text):
    parts=[p.strip(" *-•>") for p in re.split(r'[\r\n\t|#]+|  +|\*\*|__|\x60',text) if p.strip(" *-•>")]
    return next((p for p in parts if len(p)>=14),max(parts or [text.strip()],key=len))[:30].strip()

class Events(queue.Queue):
    """Coalesce worker and native messages without an idle polling timer."""

    def __init__(self):
        super().__init__()
        self.signal = threading.Event()
        self.stopped = False

    def connect(self, root, poll):
        root.bind('<<FolioEvents>>', lambda _:poll())
        def notify():
            while self.signal.wait():
                self.signal.clear()
                if self.stopped:return
                try:
                    root.event_generate('<<FolioEvents>>', when='tail')
                except (RuntimeError,tk.TclError):
                    return
        threading.Thread(target=notify,daemon=True).start()

    def disconnect(self):
        self.stopped=True
        self.signal.set()

    def put(self, item, block=True, timeout=None):
        super().put(item, block, timeout)
        self.signal.set()

class App(LibraryView):
    def __init__(self,w,folder,test=False):
        self.w=w; self.data=Store(folder);self.events=Events();self.cur=None;self.dlg=None;self.skills=None;self.toast=None;self.bad=[];self.waiting=False
        self.tray=None;self.poll_timer=None;self.jump_timer=None;self.closing=False
        self.ready=[];self.history=[];self.checkwin=None;self.tracebox=None
        self.trials=None
        self.mode_changed=0
        self.web_search=False
        self.sandbox=Path(folder)==BASE/'FolioData'
        w.title('拾页   ·   Folio 0.4.2'+('    [工作区]' if self.sandbox else ''))
        ui.configure(w)
        width,height=ui.size(w,1160,764,730,480)
        self.read_size=self.data.read_font_size()
        self.reader=None
        w.configure(bg='white')
        if desktop.WINDOWS:
            try:w.iconbitmap(str(BASE/'Folio.ico'))
            except tk.TclError:pass
        w.protocol("WM_DELETE_WINDOW",self.hide if desktop.WINDOWS else self.close)
        self.hints = [
            'Ctrl + Alt + D  收藏选区       ·       Ctrl + Alt + J  打开拾页       ·       Ctrl + Alt + H  定位原文'
            if desktop.WINDOWS else '本机保存    ·    复制原文后点「从剪贴板收藏」',
            '仅扫描本机说明文件，保存副本不会修改原文件。',
            '导出文件未加密，请保存在私人位置。']
        self.build_views(width, height)
        if not test:
            if desktop.WINDOWS:
                try:
                    from win_tray import Tray
                    self.tray=Tray(self.events)
                except (OSError,ImportError,AttributeError):
                    self.log('托盘不可用，关闭时将最小化到任务栏')
            threaded=w.tk.call('info','exists','tcl_platform(threaded)')
            if desktop.WINDOWS and threaded and w.tk.getboolean(w.tk.call('set','tcl_platform(threaded)')):
                self.events.connect(w,self.poll)
            else:
                self.poll_timer=w.after(150,self.poll)
            desktop.listen(self.events)
    def zoom(self,step):
        if self.reader and self.reader.winfo_exists():
            self.read_size=min(28,max(10,self.read_size+step)) if step else 13
            self.reader.config(font=(F,self.read_size))
            self.size_label.configure(text=str(self.read_size))
            try:
                self.data.set_font_size(self.read_size)
            except OSError:
                self.say('本次字号已调整，未能保存到本机。')
                return
            self.say(f'正文字号 {self.read_size} 磅    ·    Ctrl + 加减号调整，Ctrl + 0 还原')
    def say(self,s):
        if self.bad and s==self.hints[0]:
            s=self.shortcut_warning()
        if self.trials is not None:
            s='试收藏中，划选不入库  ·  '+s
        self.status.config(text=trim(str(s),112))
    def log(self,s):
        self.history.append(dt.datetime.now().strftime('%H:%M:%S')+'   '+s)
        self.history=self.history[-30:]
        if self.checkwin and self.checkwin.winfo_exists():
            self.tracebox.config(state='normal');self.tracebox.delete('1.0','end')
            self.tracebox.insert('1.0',self.report());self.tracebox.config(state='disabled')
    def report(self):
        return '\n'.join(['快捷键   '+('Ctrl + Alt + '+' / '.join(self.ready) if self.ready else '暂无可用')]+
            (['系统托盘   已就绪，关闭窗口后仍可用快捷键。' if self.tray and self.tray.added else '系统托盘   暂不可用，关闭窗口时会尝试最小化。'] if desktop.WINDOWS else [])+
            (['注册失败   '+' / '.join(self.bad)] if self.bad else [])+
            (['Windows 拒绝注册。请退出受限实例，从桌面打开拾页。'] if any('(5)' in b for b in self.bad) else [])+
            (['其他程序已占用部分快捷键。请检查是否重复启动。'] if any('(1409)' in b for b in self.bad) else [])+
            (['工作区实例，数据在程序目录的 FolioData 文件夹。'] if self.sandbox else [])+
            ['','本次运行的最近操作']+list(reversed(self.history)))
    def inspect(self):
        if self.checkwin and self.checkwin.winfo_exists():
            self.checkwin.deiconify();self.checkwin.lift();return
        d=self.checkwin=tk.Toplevel(self.w);d.title('拾页 · 连接检查');d.configure(bg='white',padx=px(18),pady=px(14))
        ui.size(d,640,530,470,355)
        d.protocol('WM_DELETE_WINDOW',self.close_check)
        d.bind('<Escape>',lambda e:self.close_check())
        label(d,'客户端连接检查',14,GREEN,True).pack(fill='x')
        hint=('打开试收藏后，回到 ChatGPT 或 Dot 选中文字，按 Ctrl + Alt + D。\n选择一条试收藏，再点「试跳原文」，确认原句是否高亮。'
              if 'D' in self.ready else '划选快捷键不可用。先复制文字，再点「从剪贴板收藏」。')
        hint_label(d,hint).pack(fill='x',pady=px(9))
        if 'D' in self.ready:
            tools=tk.Frame(d,bg='white')
            tools.pack(fill='x',pady=px((0,8)))
            self.trial_btn=btn(tools,'开始试收藏',self.toggle_trial)
            self.trial_btn.pack(side='left')
            self.trial_jump=btn(tools,'试跳原文',self.jump_trial,True)
            self.trial_jump.pack(side='right')
            self.trial_jump.configure(state='disabled')
            self.trial_list=ttk.Combobox(tools,state='disabled',width=1)
            self.trial_list.set('仅本次检查有效，不写入收藏夹')
            self.trial_list.pack(fill='x',expand=True,padx=px(8))
        btn(d,'复制诊断摘要',lambda:self.clip(self.report()),True).pack(side='bottom',anchor='e')
        label(d,'只显示本次操作步骤，不含原文、网址或窗口标题。',9,MUTED).pack(side='bottom',fill='x')
        self.tracebox=make_text(d,8,10);self.tracebox.configure(undo=False)
        self.tracebox.pack(fill='both',expand=True,pady=px((0,8)))
        self.tracebox.insert('1.0',self.report());self.tracebox.config(state='disabled')
    def toggle_trial(self):
        self.mode_changed=time.monotonic()
        if self.waiting:
            self.stop_jump()
            self.log('切换试收藏模式，已停止上一次定位')
        if self.trials is None:
            self.trials=[]
            self.trial_btn.configure(text='结束试收藏')
            self.trial_list.set('等待划选，关闭检查窗口即清空')
            self.log('试收藏已开启，临时保留最近 5 条，不写入收藏夹')
        else:
            self.trials=None
            self.trial_btn.configure(text='开始试收藏')
            self.trial_list.configure(state='disabled',values=())
            self.trial_list.set('仅本次检查有效，不写入收藏夹')
            self.trial_jump.configure(state='disabled')
            self.log('已结束试收藏，临时选区已清空')
        self.say(self.hints[self.active_tab])
    def close_check(self):
        if self.trials is not None:self.toggle_trial()
        self.checkwin.destroy()
        self.checkwin=self.tracebox=None
    def record_trial(self,row):
        self.trials.append(dict(row,Anchor=phrase(row['Text'])))
        self.trials=self.trials[-5:]
        names=[]
        for i,clip in enumerate(self.trials,1):
            source='Dot' if clip['Source']=='Dot' else '客户端'
            state='有链接' if clip['Link'] else '无链接'
            names.append(f"{i}   {source}   ·   {len(clip['Text'])} 字符   ·   {state}")
        self.trial_list.configure(state='readonly',values=names)
        self.trial_list.current(len(names)-1)
        self.trial_jump.configure(state='normal')
        self.log('试收藏已接收   '+names[-1])
        self.popup('试收藏成功，未写入收藏夹。'+('已关联对话。' if row['Link'] else '未取得链接，请在原对话定位。'))
    def jump_trial(self,here=None):
        if not self.trials or self.trial_list.current()<0:
            self.say('请先试收藏一段文字。');return
        self.jump(here,trial=self.trials[self.trial_list.current()])
    def clip(self,s):
        self.w.clipboard_clear();self.w.clipboard_append(s);self.w.update_idletasks();self.say('已复制')
    def tab(self,i):
        self.active_tab = i
        if self.focus_mode:
            self._focus(False)
        for j, b in enumerate(self.tabs):
            b.config(fg=GREEN if i==j else MUTED, font=(F,10,'bold' if i==j else 'normal'))
            self.lines[j].configure(bg=GREEN if i==j else 'white')
            self.frames[j].pack_forget()
        p=self.frames[i];p.pack(fill='both',expand=True)
        if i==1 and self.skills is None:
            from portable_skills import Skills
            self.skills=Skills(p,self.data.root,self.say);self.skills.pack(fill='both',expand=True)
        if i==2:self.backup(p)
        self.say(self.hints[i])
        if self.bad:self.show_bad()
    def shortcut_warning(self):
        return '快捷键未注册   Ctrl + Alt + '+' / '.join(self.bad)+'   ·   请查看「连接检查」'
    def show_bad(self):
        self.say(self.shortcut_warning())
        if hasattr(self,'shortcut_rows'):
            for key,row in self.shortcut_rows.items():
                if any(failure.startswith(key+' ') for failure in self.bad) and row.winfo_exists():
                    row.pack_forget()
        if not self.cur and hasattr(self,'tips') and self.tips.winfo_exists():
            self.tips.config(text='当前有快捷键不可用。先复制文字，再点「从剪贴板收藏」。\n\n如需关联原文，在原对话按 Ctrl + Alt + L 复制链接，再回来点「补链接」。')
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
        def cancel():
            self.stop_jump()
            self.dlg=None;d.destroy()
        d.protocol("WM_DELETE_WINDOW",cancel);d.bind('<Escape>',lambda e:cancel())
        actions=tk.Frame(d,bg='white');actions.pack(side='bottom',fill='x',pady=px((11,0)))
        label(actions,'Ctrl + Enter 保存',9,MUTED).pack(side='left')
        form=ui.scroll_page(d)
        def entry(title,key):
            wrap(label(form,title,9,MUTED)).pack(fill='x',pady=px((7,3)))
            x=ttk.Entry(form);x.pack(fill='x',ipady=px(3));x.insert(0,c.get(key,''));return x
        label(form,'编辑收藏' if old else '手动收藏',15,INK,True).pack(fill='x',pady=px((0,8)))
        label(form,'原文',10,GREEN,True).pack(fill='x')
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
        def preview():
            url=safe_link(link.get())
            term=anchor.get().strip() or phrase(text.get('1.0','end-1c').strip())
            if not url or not term or len(term)>180:
                messagebox.showinfo('试跳原文','请填写原对话链接和一段连续的原文或定位短句。',parent=d)
                return
            self.jump(trial=dict(Link=url,Anchor=term))
        btn(actions,'保存收藏',commit,True).pack(side='right')
        btn(actions,'取消',cancel,light=True).pack(side='right',padx=px(8))
        btn(actions,'试跳原文',preview,light=True).pack(side='right')
        d.bind('<Control-Return>',lambda e:commit());d.grab_set();text.focus_set()

    def backup(self,host):
        from tkinter import filedialog
        for child in host.winfo_children():child.destroy()
        p=ui.scroll_page(host);p.configure(padx=px(28),pady=px(18))
        label(p,'备份与迁移',18,INK,True).pack(fill='x')
        hint_label(p,'收藏和笔记保存在这台电脑上。导出文件未加密，请通过可信渠道转移。').pack(fill='x',pady=px((6,20)))
        g=tk.Frame(p,padx=px(19),pady=px(18),bg='#eef6f0');g.pack(fill='x')
        n=sum(1 for _ in self.data.skills.glob('*.md'))
        label(g,f'迁移到新设备      {len(self.data.clips)} 条收藏  ·  {n} 份 Skill 副本',12,GREEN,True).pack(fill='x')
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
        label(p,'离线阅读',13,INK,True).pack(fill='x',pady=px((20,6)))
        wrap(label(p,'离线阅读版支持搜索和筛选。在支持 JavaScript 的浏览器打开；原对话仍需要相应的账号和设备权限。',10,MUTED,wraplength=px(720),justify='left')).pack(fill='x')
        btn(p,'导出离线网页',lambda:saveas('html')).pack(anchor='w',pady=px(12))
        rule(p,pady=px(6))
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
    def hide(self):
        if self.dlg:
            self.restore()
            return
        if self.checkwin:self.close_check()
        if self.toast and self.toast.winfo_exists():self.toast.destroy()
        if self.tray and self.tray.ensure():
            self.w.withdraw()
        else:
            self.say('托盘不可用，已最小化。可从任务栏打开拾页。')
            self.w.iconify()
    def restore(self):
        if self.closing:return
        if self.w.state() in ('withdrawn','iconic'):self.w.deiconify()
        target=self.dlg or self.w
        target.lift()
        target.focus_force()
    def recover_tray(self):
        if self.tray and not self.tray.ensure() and self.w.state()=='withdrawn':
            self.restore()
    def reveal(self):
        self.restore()
        if not self.dlg:
            self.tab(0);self.search_focus()
    def fallback(self,s):
        try:self.clip(s)
        except tk.TclError:
            self.popup('不能访问系统剪贴板，请手动查找原文。');return
        self.popup('已复制定位短句。请切回原对话，按 Ctrl + F 后粘贴。' if desktop.WINDOWS else '请在原对话中查找已复制的短句。')
    def stop_jump(self):
        if self.jump_timer is not None:
            self.w.after_cancel(self.jump_timer)
            self.jump_timer=None
        if self.waiting:self.waiting.set()
        self.waiting=False
    def timeout(self,ticket):
        if self.waiting is not ticket:return
        self.jump_timer=None
        self.stop_jump()
        self.log('查找超时，已恢复快捷键')
        self.popup('定位超时。已停止自动查找，可复制短句手动定位。')
    def jump(self,here=None,trial=None):
        if self.waiting:return
        c=trial if trial is not None else self.cur
        if not c:self.popup('请在拾页中先选中需要定位的收藏。');return
        if here is None and not c['Link']:
            self.log('未保存链接，需切回原对话')
            if 'H' not in self.ready:
                self.fallback(c['Anchor']);return
            self.clip(c['Anchor']);self.popup('没有链接，已复制短句。切回原对话按 Ctrl + Alt + H，或手动查找短句。');return
        ticket=threading.Event()
        web=c['Link'].lower().startswith('https:')
        self.web_search=desktop.WINDOWS and web and not (here and desktop.supported(here))
        self.log('请求定位当前对话' if here else ('打开网页，等待核对对话地址' if web else '请求打开客户端对话'))
        try:
            if desktop.locate(self.w,c,self.events,here,ticket):
                self.waiting=ticket
                self.jump_timer=self.w.after(40500 if self.web_search else 3700 if here else 9600,self.timeout,ticket)
                self.say('正在查找定位短句…')
                return
        except Exception:
            ticket.set();self.waiting=False;self.log('启动定位失败')
        if self.web_search:self.popup('未能启动定位。请确认浏览器已打开原对话，并检查定位短句。')
        else:self.fallback(c['Anchor'])
    def poll(self):
        try:
            while not self.events.empty():
                op,payload=self.events.get_nowait()
                if op=='restore':
                    self.restore();continue
                if op=='exit':
                    self.close()
                    if self.closing:return
                    continue
                if op=='explorer':
                    self.w.after(350,self.recover_tray);continue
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
                    self.stop_jump()
                    if ok:self.popup(why)
                    elif '窗口已切换' in why or '对话已切换' in why:self.popup(why)
                    elif self.web_search:self.popup(why+'。可编辑定位短句，或从「更多」复制短句手动查找。')
                    else:self.fallback(term)
                    continue
                if self.dlg:
                    if op==2:self.restore()
                    continue
                payload,pressed=payload
                if op in (1,3) and pressed<self.mode_changed:continue
                if self.waiting:
                    self.stop_jump();self.log('新操作已取消上一次定位')
                if op==2:self.reveal()
                elif op==3:
                    if self.trials is not None:self.jump_trial(payload)
                    else:self.jump(payload)
                elif op==1:
                    self.log('收到收藏快捷键')
                    try:row=desktop.capture(self.w,payload)
                    except ValueError as e:self.log(str(e));raise
                    self.log('取得新选区  ·  '+('识别为 Dot 窗口' if row['Source']=='Dot' else '客户端窗口'))
                    self.log('取得客户端链接' if row['Link'].startswith('codex:') else '取得网页链接' if row['Link'] else '未取得可识别的对话链接')
                    if self.trials is not None:
                        self.record_trial(row);continue
                    c=next((x for x in self.data.clips if all(x[k]==row[k] for k in ['Text','Source','Link'])),None)
                    if c:self.refresh(c['Id'],True);msg='已在收藏夹'
                    else:c=self.save(dict(row,Title=trim(row['Text']),Anchor=phrase(row['Text'])),True);msg='已收藏'
                    self.log(msg);self.popup(msg+('   ·   已保存对话链接' if row['Link'] else '   ·   未取得链接'),c)
        except Exception as e:self.popup(str(e))
        finally:
            if self.poll_timer is not None and not self.closing:
                self.poll_timer=self.w.after(150,self.poll)
            elif not self.events.empty() and not self.closing:
                self.events.signal.set()
    def close(self):
        if self.closing:return
        if self.dlg:
            self.restore()
            self.say('请先保存或取消编辑，再退出拾页。')
            return
        if self.skills and self.skills.has_draft():
            self.restore()
            self.tab(1)
            if not messagebox.askyesno('退出拾页','还有未保存的 Skill 草稿，确定放弃并退出？',parent=self.w,default='no'):return
        self.closing=True
        self.stop_jump()
        self.events.disconnect()
        if self.poll_timer is not None:self.w.after_cancel(self.poll_timer)
        if self.tray:self.tray.close()
        self.w.destroy()

def main():
    if desktop.WINDOWS:
        try:desktop.u.SetProcessDPIAware()
        except Exception:pass
    root=tk.Tk();root.withdraw()
    if not desktop.unique():
        try:
            from win_tray import show_existing
            if show_existing():
                root.destroy()
                return
        except (OSError,ImportError,AttributeError):pass
        messagebox.showinfo('拾页','拾页已打开。请按 Ctrl + Alt + J。');root.destroy();return
    folder=storage_home()
    try:
        app=App(root,folder)
        root.deiconify()
        root.mainloop()
    except Exception as e:messagebox.showerror('拾页启动失败',str(e),parent=root)
if __name__=='__main__':main()
