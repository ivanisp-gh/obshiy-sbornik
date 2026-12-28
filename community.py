"""Community, revision management and administrative views."""
import hashlib
import io
import sqlite3
import time
import zipfile
import tempfile
from pathlib import Path
from fastapi import Request, Response
import study
import math_editor

SCHEMA="""
CREATE TABLE IF NOT EXISTS collections(uid INTEGER, mid INTEGER, label TEXT, PRIMARY KEY(uid,mid,label));
CREATE TABLE IF NOT EXISTS snapshots(id INTEGER PRIMARY KEY,mid INTEGER,uid INTEGER,body TEXT,created INTEGER);
CREATE TABLE IF NOT EXISTS suggestions(id INTEGER PRIMARY KEY,mid INTEGER,uid INTEGER,base TEXT,body TEXT);
CREATE TABLE IF NOT EXISTS flags(id INTEGER PRIMARY KEY,mid INTEGER,uid INTEGER,reason TEXT, UNIQUE(mid,uid));
CREATE TABLE IF NOT EXISTS bans(uid INTEGER PRIMARY KEY,until INTEGER);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,uid INTEGER,action TEXT,target INTEGER,created INTEGER);
CREATE TABLE IF NOT EXISTS inbox(id INTEGER PRIMARY KEY,uid INTEGER,mid INTEGER,body TEXT,seen INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS hits(sid INTEGER PRIMARY KEY,total INTEGER);
CREATE TABLE IF NOT EXISTS bios(uid INTEGER PRIMARY KEY,body TEXT);
"""
def digest(body):
    return hashlib.sha256(body.encode()).hexdigest()

def log(c,uid,action,target):
    c.execute('INSERT INTO events(uid,action,target,created) VALUES(?,?,?,?)',(uid,action,target,int(time.time())))

def notify(c,uid,mid,text):
    if uid:
        c.execute('INSERT INTO inbox(uid,mid,body) VALUES(?,?,?)',(uid,mid,text))

def install(a):
    app,db,user,page,esc=a.app,a.db,a.user,a.page,a.esc
    error,redirect,post=a.error,a.redirect,a.post_form
    def link(mid,title):
        return f'<a href="/materials/{mid}">{esc(title)}</a>'
    def box(req,heading,body,notes=False):
        return page(req,f'<section class="editor hub"><h2>{heading}</h2>{body}</section>',heading,notes=notes)
    def row(content):
        return f'<div class="strip">{content}</div>'
    def field(name,value):
        return f'<input type="hidden" name="{name}" value="{esc(str(value))}">'
    def form(req,action,mid,label,fields=''):
        return post(req,f'/work/{action}/{mid}',fields,label,'secondary')
    def owner(u,m):
        return a.staff(u) or u['id']==m['author']
    def board(c):
        return c.execute("""SELECT u.id,u.name,count(DISTINCT m.id) AS n,
            COALESCE(sum(CASE WHEN v.user_id!=u.id THEN v.value ELSE 0 END),0) AS score
            FROM users u LEFT JOIN materials m ON m.author=u.id AND m.deleted IS NULL
            LEFT JOIN votes v ON v.material_id=m.id
            GROUP BY u.id ORDER BY score DESC,n DESC,u.id""").fetchall()
    def badge(r):
        return ' · '.join([f'{r["score"]} балл.','Автор' if r['n'] else 'Читатель']+
            (['Наставник'] if r['score']>=5 else [])+(['Коллекционер знаний'] if r['n']>=5 else []))

    @app.get('/authors')
    def authors(request:Request):
        with db() as c:
            body=''.join(row(f'<a href="/people/{i}">{esc(name)}</a> · {n} тем · {score} балл.') for i,name,n,score in board(c) if n)
        return box(request,'Авторы','<p>Репутация складывается из оценок других студентов. Лайк даёт один балл, дизлайк снимает один.</p>'+(body or 'Здесь появятся авторы первых публикаций.'))

    @app.get('/people/{uid}')
    def profile(request:Request,uid:int):
        u=user(request)
        with db() as c:
            r=next((x for x in board(c) if x['id']==uid),None)
            if not r:
                return error(request,'Профиль не найден',404)
            bio=c.execute('SELECT body FROM bios WHERE uid=?',(uid,)).fetchone()
            text=esc(bio[0]) if bio else ''
            body=f'<p class="tagline">{badge(r)}</p><p>{text}</p>'
            if u and u['id']==uid:
                body+=form(request,'bio',uid,'Сохранить',f'<label>О себе · видно всем<textarea name="text" maxlength="400">{text}</textarea></label>')
            body+='<h3>Публикации</h3>'+''.join(row(link(*m)) for m in c.execute('SELECT id,title FROM materials WHERE author=? AND deleted IS NULL ORDER BY created DESC',(uid,)))
        return box(request,esc(r['name']),body)

    @app.get('/desk')
    def desk(request:Request):
        u=user(request)
        if not u:
            return redirect('/login')
        uid=u['id']
        with db() as c:
            body=f'<a href="/people/{uid}">Мой публичный профиль ↗</a><h3>Уведомления</h3>'
            messages=c.execute('SELECT i.mid,m.title,i.body,i.seen FROM inbox i JOIN materials m ON m.id=i.mid WHERE i.uid=? AND m.deleted IS NULL ORDER BY i.id DESC LIMIT 50',(uid,)).fetchall()
            body+=''.join(row(('● ' if not seen else '')+esc(txt)+' · '+link(mid,t)) for mid,t,txt,seen in messages) or '<p>Новых сообщений нет.</p>'
            if messages:
                body+=form(request,'read',uid,'Отметить прочитанными')
            body+='<h3>Мои папки</h3>'
            last=''
            for mid,t,label in c.execute('SELECT mid,title,label FROM collections JOIN materials ON materials.id=mid WHERE uid=? AND deleted IS NULL ORDER BY label,title',(uid,)):
                if label!=last:
                    body+=f'<h4>{esc(label)}</h4>'
                    last=label
                body+=row(link(mid,t)+form(request,'unfile',mid,'Убрать из папки',field('label',label)))
            if not last:
                body+='<p>Откройте конспект и выберите «В папку».</p>'
        return box(request,'Мой стол',body)

    def home(u):
        if not u:
            return ''
        with db() as c:
            latest=c.execute('SELECT m.id,m.title FROM visits v JOIN materials m ON v.material_id=m.id WHERE v.user_id=? AND m.deleted IS NULL ORDER BY viewed DESC LIMIT 1',(u['id'],)).fetchone()
            n=c.execute('SELECT count(*) FROM inbox WHERE uid=? AND seen=0',(u['id'],)).fetchone()[0]
        return row(f'<a href="/desk">Мой стол · {n} новых уведомлений</a>'+('Продолжить чтение → '+link(*latest) if latest else ''))

    def tools(req,m,u):
        mid=m['id']
        body=f'<div class="reader-tools"><button id="focus-mode">Режим чтения</button><button id="small">А−</button><button id="big">А+</button><button id="print">Сохранить PDF</button><a href="/versions/{mid}">История версий</a></div><div id="outline"></div>'
        if u:
            with db() as c:
                options=''.join(f'<option value="{esc(x[0])}">' for x in c.execute('SELECT DISTINCT label FROM collections WHERE uid=?',(u['id'],)))
            label='Редактировать' if owner(u,m) else 'Предложить правку'
            body+=f'<div class="reader-tools"><a href="/revise/{mid}">{label}</a><details><summary>В папку</summary>'+form(req,'file',mid,'Добавить',f'<input name="label" list="folders" placeholder="Название папки" required maxlength="60"><datalist id="folders">{options}</datalist>')+'</details><details><summary>Сообщить о проблеме</summary>'+form(req,'flag',mid,'Отправить','<select name="reason"><option>Непонятно</option><option>Ошибка</option><option>Нарушение</option></select><input name="text" placeholder="Уточнение" maxlength="400">')+'</details></div>'
        return body

    def aids(m):
        terms,summary,quiz=study.analyze(m['content'])
        v=study.vector(m['title']+' '+m['content'])
        with db() as c:
            results=sorted(((study.similarity(v,study.vector(t+' '+b)),i,t) for i,t,b in c.execute('SELECT id,title,content FROM materials WHERE deleted IS NULL AND id!=?',(m['id'],))),reverse=True)
        body='<details class="study"><summary>Кратко · термины и самопроверка</summary><p>'+esc(' · '.join(terms))+'</p>'
        body+=''.join(f'<p>{esc(s)}</p>' for s in summary)
        if quiz:
            body+='<h4>Какие слова пропущены?</h4>'+''.join(f'<details><summary>{esc(q)}</summary>{esc(ans)}</details>' for q,ans in quiz)
        if not summary:
            body+='<p>Для выжимки нужно больше связного текста.</p>'
        body+='</details>'
        related=''.join(row(link(i,t)) for score,i,t in results[:3] if score>.14)
        return body+('<h3>Похожие материалы</h3>'+related if related else '')

    @app.get('/revise/{mid}')
    def revise(request:Request,mid:int):
        u=user(request)
        if not u:
            return redirect('/login')
        with db() as c:
            m=c.execute('SELECT * FROM materials WHERE id=? AND deleted IS NULL',(mid,)).fetchone()
        if not m:
            return error(request,'Материал недоступен',404)
        label='Сохранить версию' if owner(u,m) else 'Отправить на рассмотрение'
        fields=field('base',digest(m['content']))+math_editor.tools()+f'<textarea id="note-text" name="content" maxlength="100000">{esc(m["content"])}</textarea>'+math_editor.END
        return box(request,'Правка конспекта',link(mid,m['title'])+form(request,'save',mid,label,fields),'edit')

    @app.get('/versions/{mid}')
    def versions(request:Request,mid:int):
        u=user(request)
        with db() as c:
            m=c.execute('SELECT * FROM materials WHERE id=? AND deleted IS NULL',(mid,)).fetchone()
            if not m:
                return error(request,'Материал недоступен',404)
            body=link(mid,m['title'])
            if u and owner(u,m):
                body+='<h3>Предложенные правки</h3>'
                for i,text,name in c.execute('SELECT s.id,s.body,u.name FROM suggestions s JOIN users u ON u.id=s.uid WHERE mid=?',(mid,)):
                    fields=field('item',i)
                    body+=f'<details><summary>{esc(name)}</summary><div class="preview">{esc(text)}</div>'+form(request,'accept',mid,'Принять',fields)+form(request,'reject',mid,'Отклонить',fields)+'</details>'
            body+='<h3>Предыдущие тексты</h3>'
            for i,text,ts in c.execute('SELECT id,body,created FROM snapshots WHERE mid=? ORDER BY id DESC',(mid,)):
                action=form(request,'restore',mid,'Восстановить',field('item',i)+field('base',digest(m['content']))) if u and owner(u,m) else ''
                body+=f'<details><summary>{a.stamp(ts)}</summary><div class="preview">{esc(text)}</div>{action}</details>'
        return box(request,'История версий',body,True)

    @app.post('/classify')
    async def classify(request:Request):
        f=await request.form()
        denied=a.guard(request,f)
        if denied:
            return denied
        with db() as c:
            return study.classify(c,str(f.get('text',''))[:10000])

    @app.get('/control')
    def control(request:Request):
        u=user(request)
        if not a.staff(u):
            return error(request,'Нет доступа',403)
        with db() as c:
            body='<a href="/manage">Заявки, роли и корзина ↗</a>'
            for table,title,where in [('users','Студентов',''),('materials','Тем',' WHERE deleted IS NULL'),('comments','Комментариев','')]:
                body+=row(f'{title} · {c.execute("SELECT count(*) FROM "+table+where).fetchone()[0]}')
            body+='<h3>Просмотры по предметам</h3>'
            for title,n in c.execute('SELECT title,coalesce(total,0) FROM subjects LEFT JOIN hits ON sid=id ORDER BY total DESC'):
                body+=row(esc(title)+f'<b>{n}</b>')
            body+='<h3>Жалобы</h3>'
            for i,mid,t,reason in c.execute('SELECT f.id,mid,title,reason FROM flags f JOIN materials m ON m.id=mid'):
                body+=row(link(mid,t)+esc(reason)+form(request,'close',i,'Закрыть'))
            body+='<h3>Правки на рассмотрении</h3>'
            for mid,t in c.execute('SELECT DISTINCT mid,title FROM suggestions JOIN materials ON materials.id=mid WHERE deleted IS NULL'):
                body+=row(f'<a href="/versions/{mid}">{esc(t)}</a>')
            if u['role']=='owner':
                body+='<h3>Доступ</h3>'
                for i,name,until in c.execute("SELECT id,name,until FROM users LEFT JOIN bans ON uid=id WHERE role!='owner'"):
                    state='Без срока' if until==-1 else a.stamp(until) if until and until>time.time() else 'Активен'
                    body+=row(esc(name)+' · '+state+form(request,'ban',i,'Применить','<select name="days"><option value="0">Разблокировать</option><option value="1">На сутки</option><option value="7">На неделю</option><option value="-1">Бессрочно</option></select>'))
                body+='<h3>Резервная копия</h3><p>База и вложения содержат персональные данные. Храните архив в защищённом месте.</p>'+form(request,'backup',0,'Скачать ZIP')
            body+='<h3>Последние действия</h3>'
            labels={'grant':'Назначение','revoke':'Снятие роли','decision':'Решение по заявке','rename':'Название','delete':'Удаление','restore':'Восстановление','remove':'Удаление комментария','close':'Закрытие жалобы','ban':'Доступ','accept':'Принятие правки','save':'Правка','reject':'Отказ'}
            for name,act,target,ts in c.execute('SELECT name,action,target,created FROM events JOIN users ON users.id=uid ORDER BY events.id DESC LIMIT 100'):
                body+=row(f'{a.stamp(ts)} · {esc(name)} · {esc(labels.get(act,act))} № {target}')
        return box(request,'Управление сборником',body)

    @app.post('/work/{action}/{mid}')
    async def work(request:Request,action:str,mid:int):
        f=await request.form()
        denied=a.guard(request,f)
        if denied:
            return denied
        text=str(f.get('text','')).strip()[:400]
        label=str(f.get('label','')).strip()[:60]
        item=str(f.get('item',''))
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            u=user(request)
            if not u:
                return redirect('/login')
            uid=u['id']
            if action=='bio':
                c.execute('INSERT OR REPLACE INTO bios VALUES(?,?)',(uid,text))
                return redirect(f'/people/{uid}')
            if action=='read':
                c.execute('UPDATE inbox SET seen=1 WHERE uid=?',(uid,))
                return redirect('/desk')
            if action in ('ban','backup','close'):
                if not a.staff(u) or (action!='close' and u['role']!='owner'):
                    return error(request,'Нет доступа',403)
                if action=='ban':
                    days={'0':0,'1':1,'7':7,'-1':-1}.get(f.get('days'))
                    if days is None or not c.execute("SELECT 1 FROM users WHERE id=? AND role!='owner'",(mid,)).fetchone():
                        return error(request,'Недопустимый выбор')
                    c.execute('DELETE FROM bans WHERE uid=?',(mid,))
                    if days:
                        c.execute('INSERT INTO bans VALUES(?,?)',(mid,-1 if days<0 else int(time.time())+days*86400))
                        c.execute('DELETE FROM sessions WHERE user_id=?',(mid,))
                    log(c,uid,'Доступ · '+str(days)+' дн.',mid)
                elif action=='close':
                    c.execute('DELETE FROM flags WHERE id=?',(mid,))
                    log(c,uid,action,mid)
                else:
                    log(c,uid,'Резервная копия',0)
                    c.commit()
                    out=io.BytesIO()
                    with tempfile.TemporaryDirectory() as d, zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
                        path=Path(d)/'library.sqlite3'
                        dest=sqlite3.connect(path)
                        try:
                            c.backup(dest)
                            dest.executescript('DELETE FROM sessions; DELETE FROM auth_attempts; VACUUM;')
                        finally:
                            dest.close()
                        z.write(path,'data/library.sqlite3')
                        for file in (a.DATA/'uploads').glob('*'):
                            if file.is_file() and not file.is_symlink():
                                z.write(file,'data/uploads/'+file.name)
                    return Response(out.getvalue(),media_type='application/zip',headers={'Content-Disposition':'attachment; filename=backup.zip','Cache-Control':'no-store'})
                return redirect('/control')
            m=c.execute('SELECT * FROM materials WHERE id=? AND deleted IS NULL',(mid,)).fetchone()
            if not m:
                return error(request,'Материал недоступен',404)
            if action in ('file','unfile') and label:
                sql='INSERT OR IGNORE INTO collections VALUES(?,?,?)' if action=='file' else 'DELETE FROM collections WHERE uid=? AND mid=? AND label=?'
                c.execute(sql,(uid,mid,label))
                return redirect('/desk')
            if action=='flag':
                reason=str(f.get('reason',''))[:40]+' · '+text
                c.execute('INSERT OR REPLACE INTO flags(mid,uid,reason) VALUES(?,?,?)',(mid,uid,reason))
                return redirect(f'/materials/{mid}','Сообщение передано модератору.')
            if action not in ('accept','reject','restore','save'):
                return error(request,'Неизвестная операция')
            if action!='save' and not owner(u,m):
                return error(request,'Нет доступа',403)
            base=f.get('base')
            body=str(f.get('content',''))
            if action in ('accept','reject'):
                suggestion=c.execute('SELECT * FROM suggestions WHERE id=? AND mid=?',(item,mid)).fetchone()
                if not suggestion:
                    return error(request,'Предложение не найдено',404)
                base,body=suggestion['base'],suggestion['body']
            if action=='restore':
                old=c.execute('SELECT body FROM snapshots WHERE id=? AND mid=?',(item,mid)).fetchone()
                if not old:
                    return error(request,'Версия не найдена',404)
                body=old[0]
            if action!='reject':
                if base!=digest(m['content']):
                    return error(request,'Текст уже изменён. Сверьте его с новой версией.',409)
                if not body.strip() or len(body)>100000:
                    return error(request,'Допустимо от 1 до 100 000 символов.')
                if not owner(u,m):
                    c.execute('INSERT INTO suggestions(mid,uid,base,body) VALUES(?,?,?,?)',(mid,uid,base,body))
                    notify(c,m['author'],mid,'Предложена правка')
                    return redirect(f'/materials/{mid}','Правка отправлена на рассмотрение.')
                c.execute('INSERT INTO snapshots(mid,uid,body,created) VALUES(?,?,?,?)',(mid,uid,m['content'],int(time.time())))
                c.execute('UPDATE materials SET content=? WHERE id=?',(body,mid))
            if action in ('accept','reject'):
                c.execute('DELETE FROM suggestions WHERE id=?',(item,))
                notify(c,suggestion['uid'],mid,'Правка принята' if action=='accept' else 'Правка отклонена')
            if a.staff(u):
                log(c,uid,action,mid)
        return redirect(f'/materials/{mid}','Решение сохранено.')

    @app.get('/sw.js')
    def service_worker():
        return a.FileResponse(a.ROOT/'static/sw.js',media_type='application/javascript')

    return home,tools,aids
