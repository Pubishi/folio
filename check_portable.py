"""Offline checks. No user clipboard, live navigation or global keystrokes."""
from folio import *
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from unittest.mock import patch
import time
import desktop as d

def check_tray(app):
    import win_tray as tray
    from unittest.mock import Mock

    # Exercise the menu without adding a real icon or activating any application.
    icon=object.__new__(tray.Tray)
    icon.events=app.events
    icon.window=42
    icon.data=tray._IconData(window=42,icon=1)
    icon.added=False
    with patch.object(tray,'_notify',side_effect=[1,0,1]) as notify:
        assert icon.ensure() and icon.ensure()
        assert [c.args[0] for c in notify.call_args_list]==[0,1,0]
    icon._dispatch(42,tray._ICON,1,0x202)
    assert app.events.get_nowait()[0]=='restore'
    with patch.object(tray.u,'GetCursorPos',return_value=True),patch.object(tray,'_menu',return_value=1), \
            patch.object(tray,'_append'),patch.object(tray,'_foreground'),patch.object(tray,'_post'), \
            patch.object(tray,'_track',side_effect=[0,1,2]),patch.object(tray,'_free_menu') as free:
        for i in range(3):icon._dispatch(42,tray._ICON,1,0x205)
        assert free.call_count==3
        assert [app.events.get_nowait()[0] for _ in range(2)]==['restore','exit']
    app.tray=Mock()
    app.tray.ensure.return_value=False
    with patch.object(app.w,'iconify') as minimise:
        app.hide()
        minimise.assert_called_once()
    app.tray=None
    print('PASS simulated tray activation, menu, restart and taskbar fallback')

def check_web_jump(app):
    import web_jump as web

    link='https://chatgpt.com/c/example1'
    term='仅用于离线定位测试的短句'
    clip=dict(Link=link,Anchor=term)
    assert web.same_chat(link+'/#section',link)
    for wrong in (link+'2','https://chatgpt.com.example.org/c/example1',
                  'https://chatgpt.com/c/example2','codex://threads/example1'):
        assert not web.same_chat(wrong,link)
    viewport=(120,140,1200,800)
    assert web.next_percent(50.,20.,1.)==75.
    assert web.next_percent(10.,20.,-1.)==0.
    assert web.next_percent(90.,20.,1.)==100.
    assert web.in_view(viewport,(320,400,200,24))
    for rect in ((),(320,140,200,24),(320,870,200,24),(1340,400,200,24),(320,400,0,24)):
        assert not web.in_view(viewport,rect)

    with patch.object(d,'front',return_value=100),patch.object(d,'process_name',return_value='msedge.exe'), \
            patch.object(os,'startfile') as launch,patch.object(d,'_chord') as key, \
            patch.object(web,'locate',return_value=(True,'已定位')) as locate:
        events=queue.Queue()
        assert d.locate(app.w,clip,events)
        op,(_,ok,anchor,_)=events.get(timeout=2)
        assert op=='located' and ok and anchor==term
        launch.assert_called_once_with(link)
        assert locate.call_args.args[:2]==(link,term)
        assert d.locate(app.w,clip,events,here=100)
        assert events.get(timeout=2)[1][1]
        launch.assert_called_once_with(link)
        key.assert_not_called()
    print('PASS simulated web launch, same-tab retry, URL and visible bounds')

    # No COM, clipboard or browser access, even if an address or focus guard regresses.
    with patch.object(web,'automation',side_effect=lambda:nullcontext(object())), \
            patch.object(web.Handles,'document',return_value=object()), \
            patch.object(web.Handles,'pattern',return_value=None) as pattern, \
            patch.object(d,'_method',side_effect=AssertionError('Unexpected COM call')), \
            patch.object(d,'front',return_value=100) as front,patch.object(web,'browser',return_value=True), \
            patch.object(web,'matches',return_value=False) as matches:
        stop=threading.Event()
        def simulate():
            with patch.object(stop,'wait',side_effect=[False,False,True]):
                return web.locate(link,term,42,stop,lambda msg:None,here=100)
        assert not simulate()[0]
        pattern.assert_not_called()
        matches.side_effect=[True,False]
        ok,why=simulate()
        assert not ok and '对话已切换' in why
        front.return_value=101
        ok,why=simulate()
        assert not ok and '窗口已切换' in why
        front.reset_mock()
        stop.set()
        assert not web.locate(link,term,42,stop,lambda msg:None)[0]
        front.assert_not_called()
    with patch.object(d,'locate',return_value=True),patch.object(app,'clip') as copy, \
            patch.object(app,'popup') as notify,patch.object(app.w,'after'):
        app.jump(trial=clip)
        assert app.waiting
        app.events.put(('located',(app.waiting,False,term,'短句重复')))
        app.poll()
        assert not app.waiting and '短句重复' in notify.call_args.args[0]
        assert term not in app.report() and link not in app.report()
        copy.assert_not_called()
    for opts in [dict(return_value=False),dict(side_effect=OSError())]:
        with patch.object(d,'locate',**opts),patch.object(app,'clip') as copy,patch.object(app,'popup'):
            app.jump(trial=clip)
            assert not app.waiting
            copy.assert_not_called()
    print('PASS simulated wrong chat, tab and window changes, cancellation, clipboard protection')

def smoke():
    if d.WINDOWS:
        d.u.SetProcessDPIAware()
    with TemporaryDirectory() as tmp:
        folder=Path(tmp);w=tk.Tk();w.withdraw()
        alias=folder/'dot-name.txt'
        assert d.source_label('ChatGPT', alias)=='ChatGPT'
        assert d.source_label('Dot · ChatGPT', alias)=='Dot'
        alias.write_text('Sample', encoding='utf-8-sig')
        assert d.source_label('SAMPLE - ChatGPT', alias)=='Dot'
        assert d.source_label('Sampled', alias)=='Sampled'
        print('PASS local display name')
        errs=[]
        w.report_callback_exception=lambda t,e,tb:errs.append(str(e))
        app=App(w,folder,test=True)
        w.update()
        print('PASS empty startup',len(app.data.clips))
        s='测试7\n这个摘录里有足够独特的文字，便于确认定位行为。🙂'
        a=app.save({'Text':s,'Title':'测试标题','Kind':'收藏','Project':'笔记','Link':'codex://threads/example1','Anchor':phrase(s)})
        b=app.save({'Text':'不重复的摘录','Title':'另一个标题','Source':'Dot','Note':'我的笔记','Kind':'灵感','Project':'测试项目','Anchor':'不重复'})
        w.update();assert app.cur['Id']==b['Id']
        assert app.read_size==13
        app.zoom(1);assert app.read_size==14 and Store(folder).read_font_size()==14
        app.zoom(0);assert Store(folder).read_font_size()==13
        if d.WINDOWS:
            assert px(100)==round(100*max(1.,ui.system_dpi(w)/96))
        print('PASS DPI, zoom, reset, preference reload')
        app.q.set("测试标题");w.update();assert app.cur['Id']==a['Id']
        app.q.set('');app.filter('灵感');w.update();assert app.cur['Id']==b['Id']
        app.save({**app.cur,'Read':True});w.update();assert app.cur['Read']
        demo=folder/'.agents'/'skills'/'example'
        demo.mkdir(parents=True)
        (demo/'SKILL.md').write_text('# Sample\nTemporary example',encoding='utf-8')
        with patch.object(Path,'home',return_value=folder):
            app.tab(2);w.update();app.tab(0);w.update();app.tab(1)
            # The withdrawn test window does not receive a Map event.
            app.skills.refresh()
            for _ in range(70):
                w.update();time.sleep(.05)
                if app.skills.items:break
            assert len(app.skills.items)==1
        from portable_skills import _read
        sample=folder/'sample.md'
        mixed='# Local\n'+('临时样例 📘 Test text.\n'*200)
        sample.write_text(mixed,encoding='utf-8')
        packed=_read(sample,'副本')
        assert isinstance(packed.content,bytes) and packed.text==mixed
        skills=app.skills
        skills.items.append(packed)
        skills.query.set('test text')
        assert len(skills.listing.get_children())==1
        skills.query.set('')
        skills._compare();w.update()
        assert skills.sample.get('1.0','end-1c')==mixed
        skills._compare();w.update()
        assert not skills.ref_items and not skills.sample.get('1.0','end-1c')
        assert not skills.pick.get() and not skills.has_draft()
        print('PASS compressed Skill search, original content and comparison cleanup')
        app.tab(0);w.update()
        assert not errs,errs
        print('PASS query, filters, reading state, tabs, local skill scan')
        assert app.data.clips[0]['Source']=='Dot'
        app.data.export_zip(folder/'迁移.zip')
        app.data.export_html(folder/'阅览.html',BASE/'Reader.html')
        other=Store(folder/'other')
        other.import_zip(folder/'迁移.zip');other.import_zip(folder/'迁移.zip')
        assert other.clips==app.data.clips
        assert '/*CLIPS*/[]' not in (folder/'阅览.html').read_text(encoding='utf-8')
        with patch.object(w,'clipboard_get',return_value='来自剪贴板的段落'):
            app.from_clip();app.from_clip();assert len(app.data.clips)==3 and app.cur['Text']=='来自剪贴板的段落'
        with patch.object(w,'clipboard_get',return_value='codex://threads/example2'):
            app.attach();assert app.cur['Link']=='codex://threads/example2'
        print('PASS clipboard action, duplicate selection, attach URL')
        original=tk.Toplevel
        def hidden(*args,**kwargs):
            t=original(*args,**kwargs);t.withdraw();return t
        with patch.object(tk,'Toplevel',hidden):
            app.edit(app.cur)
            assert app.dlg is not None;w.update()
            app.dlg.grab_release();app.dlg.destroy();app.dlg=None
        print('PASS edit dialog')
        before = app.data.path.read_bytes()
        app.ready=['D','J','H']
        with patch.object(tk,'Toplevel',hidden),patch.object(app,'popup'):
            app.inspect();app.toggle_trial()
            assert not w.tk.getboolean(app.tracebox.cget('undo'))
            for i in range(50):app.log('测试'+str(i))
            assert len(app.history)==30
            for i in range(6):
                app.record_trial(dict(Text=s+str(i),Source='Dot',Link=a['Link']))
            assert len(app.trials)==5 and app.trial_list.current()==4
            assert '测试7' not in app.report() and a['Link'] not in app.report()
            with patch.object(app,'jump') as jump:
                app.trial_list.current(0);app.jump_trial()
                assert jump.call_args.kwargs['trial']['Text']==s+'1'
            pending=threading.Event();app.waiting=pending
            app.events.put((1,(101,time.monotonic()-1)))
            app.close_check()
            assert pending.is_set() and not app.waiting
            with patch.object(d,'capture') as capture:
                app.poll()
                capture.assert_not_called()
            assert app.trials is None and before==app.data.path.read_bytes()
        app.ready=[];app.bad=['D (5)','J (1409)']
        app.toggle_focus();app.escape()
        assert '未注册' in app.status['text'] and 'Windows 拒绝' in app.report() and '占用' in app.report()
        app.bad=[]
        print('PASS temporary captures, private diagnostics, shortcut failure on focus exit')
        print('PASS reader, ZIP, de-dup, cold reload')
        if d.WINDOWS:
            check_tray(app)
            check_web_jump(app)
            assert d.C.sizeof(d.INPUT) in (28,40)
            with patch.object(d,'front',return_value=100),patch.object(d,'supported',return_value=True),patch.object(d,'wndtext',return_value=0),patch.object(d,'_copy',side_effect=[s,'codex://threads/example1','some text','']):
                assert d.capture(w,100)['Link']==a['Link'];assert not d.capture(w,100)['Link']
            class Clock:
                def after(self,_ms,func,*args):
                    func(*args)
            fake=Clock()
            with patch.object(os,'startfile') as launch,patch.object(d,'front',return_value=100),patch.object(d,'supported',return_value=True),patch.object(d,'_copy',return_value='codex://threads/different'),patch.object(d,'_chord') as keystroke:
                assert d.locate(fake,a,app.events)
                result=app.events.get_nowait()
                assert result[0]=='located' and result[1][1] is False
                launch.assert_called_once_with(a['Link']);keystroke.assert_not_called()
            print('PASS simulated link, unavailable link, wrong-target guard')
            with patch.object(os,'startfile'),patch.object(d,'front',return_value=100),patch.object(d,'supported',return_value=True),patch.object(d,'_copy',side_effect=['','codex://threads/different',a['Link']]) as fetch,patch.object(d,'_chord',return_value=True) as key,patch.object(d,'_try_find',return_value=True):
                assert d.locate(fake,a,app.events)
                assert fetch.call_count==3 and key.call_count==1
                assert app.events.get(timeout=1)[0]=='progress'
                assert app.events.get(timeout=1)[0]=='progress'
                assert app.events.get(timeout=1)[1][1] is True
            print('PASS delayed thread readiness and verified match')
            assert d._find_field('在页面中查找','','') and d._find_field('Find in page','','')
            assert not d._find_field('搜索聊天','','') and not d._find_field('Find','composer','')
            assert not d._find_field('Search','','')
            with patch.object(d,'_chord',return_value=True),patch.object(d,'supported',return_value=True),patch.object(d,'front',return_value=100),patch.object(d,'getowner',return_value=123),patch.object(d,'_pid',return_value=11),patch.object(d,'seq',side_effect=[1,2,3,3,3]),patch.object(w,'clipboard_get',side_effect=['stale','fresh']):
                assert d._copy(w,100)=='fresh'
            with patch.object(d,'_chord',return_value=True),patch.object(d,'supported',return_value=True),patch.object(d,'front',return_value=100),patch.object(d,'getowner',return_value=123),patch.object(d,'_pid',side_effect=lambda hwnd:hwnd),patch.object(d,'seq',side_effect=range(20)),patch.object(w,'clipboard_get') as get:
                assert d._copy(w,100,timeout=.055)==''
                get.assert_not_called()
            print('PASS clipboard changing during read')
            ticket=threading.Event();app.waiting=ticket
            with patch.object(app,'popup'),patch.object(app,'fallback') as fallback:
                app.timeout(ticket);assert not app.waiting and ticket.is_set()
                app.events.put(('located',(ticket,False,'late','late')))
                app.poll();fallback.assert_not_called()
                assert 'late' not in app.report() and '超时' in app.report()
                assert '不重复的摘录' not in app.report() and 'codex://' not in app.report()
            print('PASS timeout and stale callback, no private text in report')
        app.close()
        assert not errs,errs
        print("PASS complete")
if __name__=='__main__':smoke()
