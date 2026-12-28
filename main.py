"""Общий сборник. Python 3.11+, FastAPI, SQLite. Local web application."""
import asyncio, sys, study, community
import math_editor
import hashlib
import hmac
import html
import os
import re
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import urlencode
from ai_backend import ai_prepare, ai_status

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('DATA_DIR', str(ROOT / 'data')))
DATA.mkdir(parents=True, exist_ok=True)
DB = DATA / 'library.sqlite3'
MAX_UPLOAD = 10 * 1024 * 1024
def icon(name):
    return f'<i aria-hidden="true" style="--image:url(/static/{name}.svg)"></i>'


CATEGORIES = ['Точные науки','IT и технологии','Гуманитарные','Экономика']

DEFAULT_SUBJECTS = [
    ('Программирование на языке Python','IT и технологии'),
    ('Фундаментальная информатика','IT и технологии'),
    ('Общественный проект «Обучение служением»','Гуманитарные'),
    ('Иностранный язык (Английский)','Гуманитарные'),
    ('Математический анализ','Точные науки'),
    ('Линейная алгебра','Точные науки'),
    ('Аналитическая геометрия','Точные науки'),
    ('Дискретная математика','Точные науки'),
    ('Инструменты промышленной разработки','IT и технологии'),
]

@contextmanager
def db():
    conn = sqlite3.connect(DB, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL, password TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), expires INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS subjects(id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL, category TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, updated INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS materials(id INTEGER PRIMARY KEY, subject_id INTEGER NOT NULL REFERENCES subjects(id), title TEXT NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL, url TEXT NOT NULL DEFAULT '', file_path TEXT, original_name TEXT, author INTEGER REFERENCES users(id), created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS votes(
            user_id INTEGER NOT NULL REFERENCES users(id), material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
            value INTEGER NOT NULL CHECK(value IN (-1,1)), PRIMARY KEY(user_id,material_id));
        CREATE INDEX IF NOT EXISTS votes_by_topic ON votes(material_id);
        CREATE TABLE IF NOT EXISTS bookmarks(
            user_id INTEGER NOT NULL REFERENCES users(id), material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
            PRIMARY KEY(user_id,material_id));
        CREATE TABLE IF NOT EXISTS visits(
            user_id INTEGER NOT NULL REFERENCES users(id), material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
            viewed INTEGER NOT NULL, PRIMARY KEY(user_id,material_id));
        CREATE TABLE IF NOT EXISTS comments(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id),
            material_id INTEGER NOT NULL REFERENCES materials(id) ON DELETE CASCADE,
            body TEXT NOT NULL, created INTEGER NOT NULL, nonce TEXT NOT NULL, UNIQUE(user_id,nonce));
        CREATE INDEX IF NOT EXISTS comments_by_topic ON comments(material_id);
        CREATE TABLE IF NOT EXISTS favorites(user_id INTEGER REFERENCES users(id), subject_id INTEGER REFERENCES subjects(id), PRIMARY KEY(user_id,subject_id));
        CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY, subject_id INTEGER REFERENCES subjects(id), user_id INTEGER REFERENCES users(id), title TEXT, description TEXT, category TEXT, version INTEGER, created INTEGER);
        CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), subject_id INTEGER REFERENCES subjects(id), title TEXT, description TEXT, category TEXT, version INTEGER, mode TEXT, created INTEGER);
        CREATE TABLE IF NOT EXISTS training_pairs(typo TEXT, corrected TEXT, PRIMARY KEY(typo,corrected));
        CREATE TABLE IF NOT EXISTS ai_calls(user_id INTEGER REFERENCES users(id), created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS auth_attempts(identifier TEXT, created INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS material_drafts(
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            subject_id INTEGER NOT NULL REFERENCES subjects(id), title TEXT NOT NULL,
            kind TEXT NOT NULL, content TEXT NOT NULL, original_title TEXT NOT NULL,
            original_content TEXT NOT NULL, file_path TEXT, original_name TEXT,
            mode TEXT NOT NULL, created INTEGER NOT NULL, state TEXT NOT NULL);

        ''')
        c.executescript(community.SCHEMA)
        c.execute('BEGIN IMMEDIATE')
        if 'role' not in {row['name'] for row in c.execute('PRAGMA table_info(users)')}:
            c.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','moderator','owner'))")
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_owner ON users(role) WHERE role='owner'")
        if 'deleted' not in {row['name'] for row in c.execute('PRAGMA table_info(materials)')}:
            c.execute('ALTER TABLE materials ADD COLUMN deleted INTEGER')
        c.execute('''CREATE TABLE IF NOT EXISTS proposals(
            id INTEGER PRIMARY KEY, author INTEGER NOT NULL REFERENCES users(id),
            title TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            subject_id INTEGER REFERENCES subjects(id))''')
        c.execute('CREATE TABLE IF NOT EXISTS app_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        if not c.execute("SELECT 1 FROM app_meta WHERE key='user_catalog_v2'").fetchone():
            # Only bundled, anonymous starter records are removed. User uploads have an author.
            legacy_titles = [
                'Пределы и непрерывность','Линейная алгебра: базовые понятия','Открытый курс математического анализа',
                'Python: коллекции','Сложность алгоритмов','Официальный учебник Python',
                'Законы Ньютона','Формулы кинематики','University Physics',
                'Разделы философии','Как читать философский текст','Stanford Encyclopedia of Philosophy',
                'Спрос и предложение','Базовые показатели','Principles of Economics',
                'Структура академического абзаца','Условные предложения','British Council: Learn English',
            ]
            for title in legacy_titles:
                c.execute('DELETE FROM materials WHERE author IS NULL AND title=? AND file_path IS NULL',(title,))
            for old,new in [('Высшая математика','Математический анализ'),('Программирование','Программирование на языке Python'),('Английский язык','Иностранный язык (Английский)')]:
                if not c.execute('SELECT 1 FROM subjects WHERE title=?',(new,)).fetchone():
                    c.execute("UPDATE subjects SET title=?,description='' WHERE title=? AND version=1",(new,old))
            for old in ['Физика','Философия','Экономика']:
                row=c.execute('SELECT id FROM subjects WHERE title=? AND version=1',(old,)).fetchone()
                if row and not c.execute('SELECT 1 FROM materials WHERE subject_id=?',(row['id'],)).fetchone() and not c.execute('SELECT 1 FROM revisions WHERE subject_id=?',(row['id'],)).fetchone() and not c.execute('SELECT 1 FROM drafts WHERE subject_id=?',(row['id'],)).fetchone():
                    c.execute('DELETE FROM favorites WHERE subject_id=?',(row['id'],))
                    c.execute('DELETE FROM subjects WHERE id=?',(row['id'],))
            for title,category in DEFAULT_SUBJECTS:
                if not c.execute('SELECT 1 FROM subjects WHERE title=?',(title,)).fetchone():
                    c.execute("INSERT INTO subjects(title,description,category,updated) VALUES(?,'',?,?)",(title,category,int(time.time())))
            c.execute("INSERT INTO app_meta VALUES('user_catalog_v2','1')")
    from seed_materials import seed_lessons
    seed_lessons(DB)

@asynccontextmanager
async def lifespan(app):
    init_db()
    yield

app = FastAPI(title='Общий сборник', lifespan=lifespan)
app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')

def esc(value):
    return html.escape(str(value or ''), quote=True)

def user(request):
    token = request.cookies.get('session','')
    with db() as c:
        return c.execute('SELECT users.* FROM sessions JOIN users ON users.id=sessions.user_id WHERE token=? AND expires>?',(hashlib.sha256(token.encode()).hexdigest(),int(time.time()))).fetchone()

def csrf(request):
    if hasattr(request.state,'csrf_token'):
        return request.state.csrf_token
    token = request.cookies.get('csrf','')
    request.state.csrf_token = token if re.fullmatch(r'[a-f0-9]{64}',token) else secrets.token_hex(32)
    return request.state.csrf_token

def hidden(token):
    return f'<input type="hidden" name="csrf" value="{esc(token)}">'

def check_csrf(request, form):
    expected = request.cookies.get('csrf','')
    supplied = str(form.get('csrf',''))
    return bool(expected) and hmac.compare_digest(expected, supplied) and (not request.headers.get('origin') or request.headers.get('origin') == str(request.base_url).rstrip('/'))

def redirect(path='/', message=''):
    return RedirectResponse(path + ('&' if '?' in path else '?') + urlencode({'message':message}) if message else path, status_code=303)

def page(request, content, title='Дисциплины', active='catalog', status=200, notes=False):
    u = user(request)
    token = csrf(request)
    links = [('catalog', '/', 'Дисциплины'), ('recent', '/?view=recent', 'Новые материалы'),
             ('favorites', '/?view=saved', 'Избранное'), ('history','/?view=history','История')]
    dark = request.cookies.get('theme') == 'dark'
    target = request.url.path + ('?' + request.url.query if request.url.query else '')
    switch = f'''<form method="post" action="/theme">{hidden(token)}
        <input type="hidden" name="target" value="{esc(target)}">
        <button class="theme" name="theme" value="{'light' if dark else 'dark'}"
        aria-label="{'Светлая' if dark else 'Тёмная'} тема">{icon('sun' if dark else 'moon')}</button></form>'''
    if staff(u):
        links.append(('manage', '/manage', 'Модерация'))
    nav = ''.join(f'<a href="{url}" class="{"active" if key == active else ""}">{label}</a>'
                  for key, url, label in links)
    login = '/account' if u else '/login'
    name = esc(u['name']) if u else 'Войти'
    message = request.query_params.get('message', '')
    notice = f'<div class="notice" role="status">{esc(message)}</div>' if message else ''
    sidebar = '<a href="/authors">Рейтинг авторов</a>'
    if u:
        sidebar += f'<a href="/desk">Папки и уведомления</a><a href="/people/{u["id"]}">Мой профиль</a>'
    if staff(u):
        sidebar += '<a href="/control">Управление</a>'
    markup = f"""<!doctype html><html lang="ru" class="{'dark' if dark else 'light'}"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>{esc(title)} — Общий сборник</title><link rel="stylesheet" href="/static/style.css">{math_editor.ASSETS if notes else ""}{math_editor.EDITOR_ASSETS if notes=="edit" else ""}<link rel="stylesheet" href="/static/plus.css"><link rel="manifest" href="/static/app.webmanifest"><script defer src="/static/plus.js"></script></head><body data-user="{u['id'] if u else 0}">
    <header><div class="wrap bar"><button class="drawer" aria-label="Меню">☰</button><dialog id="menu"><button class="drawer">Закрыть ×</button>{nav}{sidebar}<label>Цвет интерфейса<select id="accent"><option value="">Терракота</option><option value="sea">Бирюзовый</option><option value="iris">Индиго</option></select></label></dialog><a class="brand" href="/">{icon('book-open')}Общий сборник</a>
    <nav>{nav}</nav>{switch}<a class="login" href="{login}">{icon('user-round')}<span>{name}</span></a></div></header>
    <main class="wrap">{notice}{content}</main><footer class="wrap"><span>© 2026 Общий сборник</span>
    <a href="/proposals">Предложить предмет</a><a href="/about">Как это работает</a></footer></body></html>"""
    response = HTMLResponse(markup,status_code=status)
    response.set_cookie('csrf',token,httponly=True,samesite='lax',secure=request.url.scheme=='https',max_age=604800)
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'; script-src 'self'"
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    response.headers['Cache-Control']='no-store'
    return response

def error(request, message, status=400):
    return page(request,f'<div class="editor"><h2>Не удалось выполнить действие</h2><p>{esc(message)}</p><a class="secondary" href="/">Вернуться к дисциплинам</a></div>', 'Проверьте данные',status=status)

def guard(request, form):
    if not check_csrf(request,form):
        return error(request,'Обновите страницу и повторите отправку формы.',403)
    if not user(request):
        return redirect('/login', 'Войдите, чтобы дополнять сборник.')
    return None

def options(selected):
    return ''.join(f'<option {"selected" if x==selected else ""}>{x}</option>' for x in CATEGORIES)

@app.get('/')
def index(request: Request, q: str='', category: str='', sort: str='', view: str='catalog'):
    u = user(request)
    if view in ('favorites','saved','history') and not u:
        return redirect('/login','Войдите, чтобы открыть личную библиотеку.')
    if view in ('recent','history','saved'):
        title = {'recent':'Новые материалы','history':'История просмотров','saved':'Избранное'}[view]
        extra = ''
        if view == 'history':
            clear = post_form(request,'/history/clear','','Подтвердить очистку','danger')
            extra = f'<details class="clear"><summary>Очистить историю</summary>{clear}</details>'
        heading = f'<div class="section-heading"><h2>{title}</h2>{extra}</div>'
        if view == 'saved':
            heading += favorites_tabs(view)
        return page(request, heading + material_list(request,view,q,sort), title,
                    'favorites' if view == 'saved' else view)
    with db() as c:
        rows = c.execute('''SELECT s.*,COUNT(m.id) AS total FROM subjects s LEFT JOIN materials m
                            ON m.subject_id=s.id AND m.deleted IS NULL GROUP BY s.id''').fetchall()
        favs = {r[0] for r in c.execute('SELECT subject_id FROM favorites WHERE user_id=?',(u['id'] if u else -1,))}
        matches = set()
        if q:
            matches = {r['subject_id'] for r in c.execute('SELECT subject_id,title,content FROM materials WHERE deleted IS NULL')
                       if study.matches(q,r['title']+' '+r['content'])}
    categories = [cat for cat in CATEGORIES if any(r['category'] == cat for r in rows)]
    rows = [r for r in rows if (not category or r['category']==category)
            and (not q or study.matches(q,r['title']+' '+r['description']) or r['id'] in matches)
            and (view!='favorites' or r['id'] in favs)]
    if sort == 'name':
        rows.sort(key=lambda r:r['title'].casefold())
    if sort == 'count':
        rows.sort(key=lambda r:-r['total'])
    title = 'Избранное' if view == 'favorites' else 'Дисциплины'
    cards = []
    symbols = dict(zip((item[0] for item in DEFAULT_SUBJECTS),
                   ['code-xml','binary','handshake','languages','chart-spline','grid-3x3','triangle-right','network','boxes']))
    for row in rows:
        sid = row['id']
        saved = sid in favs
        count = row['total']
        noun = 'тем'
        if count % 100 not in range(11, 15):
            noun = {1:'тема',2:'темы',3:'темы',4:'темы'}.get(count % 10, 'тем')
        search = '?' + urlencode({'q':q}) if sid in matches else ''
        cards.append(f"""<article class="card tone{(sid-1)%6}">
            <div class="card-top"><span class="symbol">{icon(symbols.get(row['title'],'book-open'))}</span>
            <form method="post" action="/subjects/{sid}/favorite">{hidden(csrf(request))}
            <button class="fav {'saved' if saved else ''}" aria-label="{'Убрать из избранного' if saved else 'В избранное'}">{icon('bookmark')}</button></form></div>
            <h3><a href="/subjects/{sid}{search}">{esc(row['title'])}</a></h3>
            <div class="meta">{count} {noun} <span>·</span> {esc(row['category'])}{icon('arrow-up-right')}</div></article>""")
    filters = ''.join(f'<a class="filter {"selected" if category==cat else ""}" href="/?{urlencode({"category":cat,"q":q,"view":view,"sort":sort})}">{esc(cat or "Все")}</a>' for cat in ['']+categories)
    contents = ''.join(cards) or '<div class="empty">Пока ничего не найдено. <a href="/">Все дисциплины</a></div>'
    hero = f"""<section class="hero"><img src="/static/campus.webp" alt="">
        <div><h1>Библиотека студента</h1><p>Конспекты и учебные материалы от студентов разных вузов</p>
        <form class="search" method="get">{icon('search')}<input type="hidden" name="view" value="{esc(view)}">
        <input type="hidden" name="category" value="{esc(category)}"><input type="hidden" name="sort" value="{esc(sort)}">
        <input name="q" type="search" value="{esc(q)}" aria-label="Поиск" placeholder="Найти предмет или тему">
        <button class="primary">Найти</button></form></div></section>
        """
    if view == 'favorites':
        hero = f'<form class="search"><input type="hidden" name="view" value="favorites"><input name="q" value="{esc(q)}" placeholder="Поиск по избранным дисциплинам"><button>Найти</button></form>'
    return page(request, f"""{hero}{home(u) if u and view=="catalog" else ""}
        <div class="section-heading"><h2>{title} <small>{len(rows)}</small></h2>
        <a class="primary" href="/materials/new">{icon('plus')}Добавить тему</a></div>
        {favorites_tabs(view) if view=='favorites' else ''}
        <div class="filters">{filters}
        <form class="sort"><input type="hidden" name="q" value="{esc(q)}">
        <input type="hidden" name="view" value="{esc(view)}"><input type="hidden" name="category" value="{esc(category)}">
        <select name="sort" aria-label="Сортировка"><option value="">По умолчанию</option>
        <option value="name" {'selected' if sort=='name' else ''}>По названию</option>
        <option value="count" {'selected' if sort=='count' else ''}>По числу тем</option></select>
        <button>Применить</button></form><a class="suggest" href="/proposals">Предложить предмет {icon("arrow-up-right")}</a></div>
        <div class="grid">{contents}</div>""",title,view)

@app.get('/login')
@app.get('/register')
def auth_form(request: Request):
    register=request.url.path=='/register'
    return page(request,f'''<div class="editor narrow"><div class="eyebrow">ВАШЕ МЕСТО В СБОРНИКЕ</div><h2>{'Создать аккаунт' if register else 'С возвращением'}</h2><p>Сохраняйте полезное и дополняйте общую библиотеку.</p><form method="post">{hidden(csrf(request))}{'<label>Имя<input name="name" required maxlength="60" autocomplete="name"></label>' if register else ''}<label>Электронная почта<input name="email" type="email" required maxlength="254" autocomplete="email"></label><label>Пароль<input name="password" type="password" minlength="10" maxlength="200" required autocomplete="{'new-password' if register else 'current-password'}"></label><p>Не менее 10 символов.</p><div class="actions"><button class="primary">{'Зарегистрироваться' if register else 'Войти'}</button></div></form><p><a href="{'/login' if register else '/register'}">{'Уже есть аккаунт? Войти →' if register else 'Нет аккаунта? Зарегистрироваться →'}</a></p></div>''','Регистрация' if register else 'Вход')

def hash_password(password, salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(password.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()

@app.post('/login')
@app.post('/register')
async def authenticate(request: Request):
    form=await request.form()
    if not check_csrf(request,form): return error(request,'Обновите страницу входа.',403)
    email=str(form.get('email','')).strip().lower()
    password=str(form.get('password',''))
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email) or len(email)>254 or not 10<=len(password)<=200:
        return error(request,'Укажите корректную почту и пароль от 10 до 200 символов.')
    identifier=hashlib.sha256(((request.client.host if request.client else '')+'|'+email).encode()).hexdigest()
    with db() as c:
        c.execute('DELETE FROM auth_attempts WHERE created<?',(int(time.time())-900,))
        if c.execute('SELECT COUNT(*) FROM auth_attempts WHERE identifier=?',(identifier,)).fetchone()[0]>=10:
            return error(request,'Слишком много попыток входа. Повторите через 15 минут.',429)
        c.execute('INSERT INTO auth_attempts VALUES(?,?)',(identifier,int(time.time())))
    with db() as c:
        if request.url.path=='/register':
            name=str(form.get('name','')).strip()
            if not 1<=len(name)<=60: return error(request,'Имя должно содержать от 1 до 60 символов.')
            try: uid=c.execute('INSERT INTO users(name,email,password) VALUES(?,?,?)',(name,email,hash_password(password))).lastrowid
            except sqlite3.IntegrityError: return error(request,'Не удалось зарегистрироваться. Проверьте почту или войдите в существующий аккаунт.')
        else:
            u=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
            salt=u['password'].split(':')[0] if u else '00'*16
            candidate=hash_password(password,salt)
            if not u or not hmac.compare_digest(candidate,u['password']): return error(request,'Неверная почта или пароль.',401)
            uid=u['id']
        if c.execute('SELECT 1 FROM bans WHERE uid=? AND (until=-1 OR until>?)',(uid,int(time.time()))).fetchone():
            return error(request,'Вход в аккаунт ограничен владельцем.',403)
        token=secrets.token_urlsafe(40)
        c.execute('DELETE FROM sessions WHERE expires<?',(int(time.time()),))
        c.execute('INSERT INTO sessions VALUES(?,?,?)',(hashlib.sha256(token.encode()).hexdigest(),uid,int(time.time())+604800))
        c.execute('DELETE FROM auth_attempts WHERE identifier=?',(identifier,))
    response=redirect('/', 'Вы вошли в сборник.')
    response.set_cookie('session',token,httponly=True,secure=request.url.scheme=='https',samesite='lax',max_age=604800)
    response.set_cookie('csrf',secrets.token_hex(32),httponly=True,secure=request.url.scheme=='https',samesite='lax',max_age=604800)
    return response

@app.get('/account')
def account(request: Request):
    u=user(request)
    if not u: return redirect('/login')
    return page(request,f'<div class="editor narrow"><h2>{esc(u["name"])}</h2><p>{esc(u["email"])} · {ROLES[u["role"]]}</p><p><a href="/proposals">Мои заявки и предложение предмета ↗</a></p><form method="post" action="/logout">{hidden(csrf(request))}<button class="secondary">Выйти из аккаунта</button></form></div>','Аккаунт')

@app.post('/logout')
async def logout(request: Request):
    form=await request.form()
    if not check_csrf(request,form): return error(request,'Обновите страницу.',403)
    with db() as c: c.execute('DELETE FROM sessions WHERE token=?',(hashlib.sha256(request.cookies.get('session','').encode()).hexdigest(),))
    response=redirect('/')
    response.delete_cookie('session')
    return response

@app.get('/subjects/new')
@app.get('/subjects/{sid}/edit')
@app.post('/subjects/prepare')
@app.post('/subjects/publish')
async def subject_changes_forbidden(request: Request, sid: int | None = None):
    return error(request, 'Предметы закреплены. Добавляйте свои темы в существующий предмет.', 403)


@app.get('/subjects/{sid}')
def subject(request:Request, sid:int, q:str='', sort:str=''):
    with db() as c:
        subject = c.execute('SELECT * FROM subjects WHERE id=?',(sid,)).fetchone()
    if not subject:
        return error(request,'Дисциплина не найдена.',404)
    return page(request,f"""<a class="back-btn" href="/">← Все дисциплины</a>
        <div class="section-heading"><div><span class="category">{esc(subject['category'])}</span>
        <h1 class="subject-name">{esc(subject['title'])}</h1></div>
        <a class="primary" href="/materials/new?subject_id={sid}">{icon('plus')}Добавить тему</a></div>
        <p>{esc(subject['description'])}</p>{material_list(request,'subject',q,sort,sid)}""", subject['title'])


@app.post('/subjects/{sid}/favorite')
async def favorite(request:Request,sid:int):
    form=await request.form()
    denied=guard(request,form)
    if denied is not None: return denied
    with db() as c:
        if not c.execute('SELECT 1 FROM subjects WHERE id=?',(sid,)).fetchone(): return error(request,'Дисциплина не найдена.',404)
        uid=user(request)['id']
        if c.execute('SELECT 1 FROM favorites WHERE user_id=? AND subject_id=?',(uid,sid)).fetchone(): c.execute('DELETE FROM favorites WHERE user_id=? AND subject_id=?',(uid,sid))
        else: c.execute('INSERT INTO favorites VALUES(?,?)',(uid,sid))
    return redirect('/')

@app.get('/subjects/{sid}/history')
def history(request:Request,sid:int):
    with db() as c:
        s=c.execute('SELECT * FROM subjects WHERE id=?',(sid,)).fetchone()
        revisions=c.execute('SELECT r.*,u.name FROM revisions r LEFT JOIN users u ON u.id=r.user_id WHERE subject_id=? ORDER BY version DESC',(sid,)).fetchall()
    if not s: return error(request,'Дисциплина не найдена.',404)
    listing=''.join(f'<details class="history"><summary>Версия {r["version"]} · изменил(а) {esc(r["name"])} · {time.strftime("%d.%m.%Y %H:%M UTC",time.gmtime(r["created"]))}</summary><h3>{esc(r["title"])}</h3><div class="preview">{esc(r["description"])}</div></details>'for r in revisions) or '<p>Предыдущих версий пока нет.</p>'
    return page(request,f'<div class="editor"><a href="/subjects/{sid}" class="back-btn">← К дисциплине</a><h2>История изменений</h2><p>{esc(s["title"])} · текущая версия {s["version"]}</p>{listing}</div>','История изменений')

MATERIAL_KINDS = ['Конспект', 'Лекция', 'Шпаргалка', 'Практика', 'Другое']
DRAFT_LIFETIME = 86400


def unused_upload(path):
    if not path or Path(path).name != path:
        return
    with db() as c:
        used = c.execute('SELECT 1 FROM materials WHERE file_path=?', (path,)).fetchone()
        pending = c.execute('SELECT 1 FROM material_drafts WHERE file_path=?', (path,)).fetchone()
    if not used and not pending:
        (DATA / 'uploads' / path).unlink(missing_ok=True)


def cleanup_material_drafts():
    with db() as c:
        expired = c.execute('SELECT file_path FROM material_drafts WHERE created<?',
                            (int(time.time()) - DRAFT_LIFETIME,)).fetchall()
        c.execute('DELETE FROM material_drafts WHERE created<?',
                  (int(time.time()) - DRAFT_LIFETIME,))
    for row in expired:
        unused_upload(row['file_path'])


def load_material_draft(request, did):
    u = user(request)
    if not u:
        return None
    with db() as c:
        return c.execute('SELECT * FROM material_drafts WHERE id=? AND user_id=? AND created>?',
                         (did, u['id'], int(time.time()) - DRAFT_LIFETIME)).fetchone()


def material_form(request, subject_id=0, values=None, draft_id='', notice='', status=200):
    if not user(request):
        return redirect('/login', 'Войдите, чтобы добавить тему.')
    values = dict(values or {})
    subject_id = values.get('subject_id', subject_id)
    with db() as c:
        subjects = c.execute('SELECT id,title FROM subjects ORDER BY title').fetchall()
    if not any(s['id'] == subject_id for s in subjects) and subjects:
        subject_id = subjects[0]['id']
    opts = ''.join(f'<option value="{s["id"]}" {"selected" if s["id"]==subject_id else ""}>{esc(s["title"])}</option>' for s in subjects)
    kinds = ''.join(f'<option {"selected" if values.get("kind")==k else ""}>{k}</option>' for k in MATERIAL_KINDS)
    info = ai_status()
    attachment = (f'<p class="notice">Сохранено вложение: {esc(values["original_name"])}. '
                  'Оно останется при предпросмотре и возврате в редактор. Выбор нового файла заменит его.</p>'
                  if values.get('file_path') else '')
    notification = f'<div class="notice" role="alert">{esc(notice)}</div>' if notice else ''
    return page(request, f'''<div class="editor"><a class="back-btn" href="/subjects/{subject_id}" >← К предмету</a>
    <h2>Добавить тему</h2><p>Выберите существующий предмет и добавьте свою тему. Основные ветки предметов закреплены.</p>
    {notification}<form method="post" action="/materials" enctype="multipart/form-data">{hidden(csrf(request))}
    <input type="hidden" name="draft_id" value="{esc(draft_id)}">
    <a href="/proposals">Нет нужного предмета? Предложить новый ↗</a><label>Предмет<select name="subject_id">{opts}</select></label>
    <label>Название темы<input name="title" required maxlength="160" value="{esc(values.get('title',''))}"></label>
    <label>Тип<select name="kind">{kinds}</select></label>
    <section class="scan" id="scan">
    <h3>{icon('scan-text')} Текст с фотографии</h3>
    <p>Выберите ровный снимок одного блока текста на русском. Результат добавится в конец поля ниже. Фото останется вне публикации.</p>
    <label>Фото конспекта · JPG или PNG, до 10 МБ<input type="file" name="photo" accept="image/png,image/jpeg"></label>
    <div class="scan-modes">
    <label><input type="radio" name="writing" value="print" {'checked' if values.get('writing')!='hand' else ''}> Печатный текст</label>
    <label><input type="radio" name="writing" value="hand" {'checked' if values.get('writing')=='hand' else ''}> Рукописный текст <small class="beta-ocr">Экспериментально</small></label>
    </div>
    <button class="secondary" name="mode" value="ocr" formnovalidate>Распознать текст</button>
    <p>Режим «Рукописный текст» сам различает отдельные печатные буквы и слитный почерк. Оставляйте небольшие промежутки между буквами и более широкие между словами. Слитный почерк часто распознаётся с ошибками. Сверяйте каждое слово с оригиналом. Для формул используйте отдельную кнопку «Формула от руки».</p>
    </section>
    {math_editor.tools()}<textarea id="note-text" name="content" maxlength="100000" required>{esc(values.get('content',''))}</textarea>{math_editor.END}
    <label>Вложение для публикации до 10 МБ (PDF, TXT, PNG, JPG)<input type="file" name="file" accept=".pdf,.txt,.png,.jpg,.jpeg"></label>
    {attachment}<div class="notice">{esc(info['message'])}</div>
    <p>ИИ обрабатывает название и текст из поля выше. Сам файл сохраняется без изменения. Сначала вы увидите исходный текст и предложение ИИ; публикация потребует подтверждения.</p>
    <div class="actions"><button class="secondary" name="mode" value="preview">Предпросмотр</button>
    <button class="primary" name="mode" value="ai" {'disabled' if not info['ready'] else ''}>✧ Обработать с ИИ</button>
    <button class="secondary" name="mode" value="publish">Опубликовать без ИИ</button></div></form></div>''', 'Новая тема', status=status, notes='edit')


@app.get('/materials/new')
def new_material(request: Request, subject_id: int = 0):
    return material_form(request, subject_id)


@app.get('/materials/drafts/{did}/edit')
def edit_material_draft(request: Request, did: str):
    d = load_material_draft(request, did)
    if not d:
        return error(request, 'Черновик недоступен или устарел.', 409)
    values = dict(d)
    values['writing'] = request.query_params.get('writing')
    return material_form(request, values=values, draft_id=did)


def training_pairs(draft):
    if draft['mode'] != 'ai':
        return []
    from sbornik_ai import WORD, model
    original = draft['original_title'] + ' ' + draft['original_content']
    processed = draft['title'] + ' ' + draft['content']
    if original == processed:
        return []
    targets = set(WORD.findall(processed.lower()))
    pairs = []
    try:
        net = model()
    except ValueError:
        return []
    for word in sorted(set(WORD.findall(original.lower())) - targets):
        suggestion = net.predict(word)
        if suggestion in targets:
            pairs.append((word, suggestion))
    return pairs


@app.get('/materials/drafts/{did}')
def review_material_draft(request: Request, did: str):
    d = load_material_draft(request, did)
    if not d:
        return error(request, 'Черновик недоступен, устарел или уже опубликован.', 409)
    if d['state'] != 'ready':
        return material_form(request, values=d, draft_id=did,
                             notice='Подготовка ещё не завершена. Текст сохранён в черновике.')
    with db() as c:
        subject_title = c.execute('SELECT title FROM subjects WHERE id=?', (d['subject_id'],)).fetchone()[0]
    pairs = training_pairs(d)
    consent = ''
    if pairs:
        sample = ', '.join(f'{a} → {b}' for a,b in pairs)
        consent = (f'<label><input style="width:auto" type="checkbox" name="contribute" value="yes"> '
                   f'При публикации исправленного варианта разрешаю сохранить для обучения SbornikAI эти пары слов: {esc(sample)}</label>')
    same = d['title'] == d['original_title'] and d['content'] == d['original_content']
    note = ('ИИ вернул текст без изменений.' if d['mode']=='ai' else 'Текст показан без ИИ-обработки.') if same else ''
    file_note = f'<p>Вложение: {esc(d["original_name"])}. Файл сохраняется без изменений.</p>' if d['file_path'] else ''
    return page(request, f'''<div class="editor"><div class="eyebrow">ПРОВЕРКА ТЕМЫ ПЕРЕД ПУБЛИКАЦИЕЙ</div>
    <h2>{esc(subject_title)}</h2><p>{'Предложение ИИ' if d['mode']=='ai' else 'Предварительный просмотр'} · {esc(d['kind'])}</p>
    <div class="compare material-compare">
    <section aria-label="До обработки"><h3>До обработки</h3><h4>{esc(d['original_title'])}</h4>
    <div class="preview original-text">{esc(d['original_content'])}</div></section>
    <section aria-label="После обработки"><h3>После обработки</h3><h4>{esc(d['title'])}</h4>
    <div class="preview processed-text">{esc(d['content'])}</div></section></div>
    <p>{esc(note)}</p>{file_note}<p>Тема ещё не опубликована. Выберите, какой вариант сохранить.</p>
    <form method="post" action="/materials/drafts/{esc(did)}/publish">{hidden(csrf(request))}
    {consent}<div class="actions"><a class="secondary" href="/materials/drafts/{esc(did)}/edit">Вернуться к редактированию</a>
    <button class="secondary" name="choice" value="original">Опубликовать исходный</button>
    <button class="primary" name="choice" value="processed">Подтвердить и опубликовать</button></div></form>
    <form method="post" action="/materials/drafts/{esc(did)}/discard">{hidden(csrf(request))}
    <div class="actions"><button class="text-btn">Отменить тему и удалить черновик</button></div></form></div>''', 'Проверка темы', notes=True)


async def process_material_form(request, form):
    denied = guard(request, form)
    if denied is not None:
        return denied
    cleanup_material_drafts()
    u = user(request)
    old_id = str(form.get('draft_id', ''))
    previous = load_material_draft(request, old_id) if old_id else None
    if old_id and previous is None:
        return error(request, 'Черновик уже использован, устарел или принадлежит другому участнику.', 409)
    try:
        sid = int(form.get('subject_id', 0))
    except ValueError:
        return error(request, 'Выберите предмет.')
    title = str(form.get('title', ''))
    content = str(form.get('content', ''))
    kind = str(form.get('kind', ''))
    mode = str(form.get('mode', 'publish'))
    values = {'subject_id': sid, 'title': title, 'content': content, 'kind': kind,
              'file_path': previous['file_path'] if previous else None,
              'original_name': previous['original_name'] if previous else None}
    if mode == 'ocr':
        values['writing'] = str(form.get('writing','print'))
    if ((mode != 'ocr' and (not title.strip() or not content.strip())) or
            len(title)>160 or len(content)>100000 or
            kind not in MATERIAL_KINDS or mode not in ('publish', 'preview', 'ai', 'ocr')):
        return material_form(request, values=values, draft_id=old_id,
                             notice='Проверьте название, текст и тип темы.', status=400)
    with db() as c:
        if not c.execute('SELECT 1 FROM subjects WHERE id=?', (sid,)).fetchone():
            return error(request, 'Предмет не найден.', 404)
    file = form.get('file')
    stored = values['file_path']
    original = values['original_name']
    new_upload = False
    if file and getattr(file, 'filename', ''):
        original = file.filename.replace('\\', '/').split('/')[-1]
        ext = Path(original).suffix.lower()
        if ext not in ['.pdf', '.txt', '.png', '.jpg', '.jpeg']:
            return material_form(request, values=values, draft_id=old_id,
                                 notice='Поддерживаются PDF, TXT, PNG и JPG.', status=400)
        binary = await file.read(MAX_UPLOAD + 1)
        if len(binary) > MAX_UPLOAD:
            return material_form(request, values=values, draft_id=old_id,
                                 notice='Размер файла превышает 10 МБ.', status=413)
        stored = secrets.token_hex(24) + ext
        (DATA / 'uploads').mkdir(exist_ok=True)
        (DATA / 'uploads' / stored).write_bytes(binary)
        new_upload = True
    values.update(file_path=stored, original_name=original)
    scan_error = ''
    if mode == 'ocr':
        photo = form.get('photo')
        try:
            if not getattr(photo, 'filename', ''):
                raise ValueError('Сначала выберите снимок в разделе «Текст с фотографии».')
            image = await photo.read(MAX_UPLOAD + 1)
            if len(image)>MAX_UPLOAD:
                raise ValueError('Размер фотографии превышает 10 МБ.')
            from photo_ocr import recognize
            result = await asyncio.to_thread(recognize, image, values['writing']=='hand')
            combined = content + ('\n\n' if content else '') + result
            if len(combined)>100000:
                raise ValueError('Вместе с распознанным текстом превышен лимит 100 000 символов.')
            content = combined
        except ImportError:
            scan_error = 'Для распознавания обновите зависимости из requirements.txt и перезапустите сайт.'
        except ValueError as exc:
            scan_error = str(exc)
    did = secrets.token_urlsafe(24)
    try:
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if old_id and not c.execute('SELECT 1 FROM material_drafts WHERE id=? AND user_id=?',
                                       (old_id, u['id'])).fetchone():
                if new_upload:
                    (DATA / 'uploads' / stored).unlink(missing_ok=True)
                return error(request, 'Предыдущий черновик уже использован. Обновите форму.', 409)
            c.execute('''INSERT INTO material_drafts
                (id,user_id,subject_id,title,kind,content,original_title,original_content,
                 file_path,original_name,mode,created,state) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                (did,u['id'],sid,title,kind,content,title,content,stored,original,mode,int(time.time()),
                 'editing' if mode in ('ai','ocr') else 'ready'))
            if old_id:
                c.execute('DELETE FROM material_drafts WHERE id=? AND user_id=?', (old_id, u['id']))
    except Exception:
        if new_upload:
            unused_upload(stored)
        raise
    if previous and previous['file_path'] != stored:
        unused_upload(previous['file_path'])
    if mode == 'ocr':
        if scan_error:
            return material_form(request, values=values, draft_id=did, notice=scan_error, status=400)
        return redirect(f'/materials/drafts/{did}/edit?writing={values["writing"] if values["writing"]=="hand" else "print"}',
                        'Текст с фотографии добавлен в черновик. Проверьте и исправьте его перед публикацией.')
    if mode == 'ai':
        with db() as c:
            exhausted = c.execute('SELECT COUNT(*) FROM ai_calls WHERE user_id=? AND created>?',
                                  (u['id'],int(time.time())-3600)).fetchone()[0] >= 10
            if not exhausted:
                c.execute('INSERT INTO ai_calls VALUES(?,?)', (u['id'], int(time.time())))
        if exhausted:
            return material_form(request, values=load_material_draft(request,did), draft_id=did,
                                 notice='Лимит ИИ: 10 запросов в час. Текст и файл сохранены в черновике.', status=429)
        try:
            edited_title, edited_content = await asyncio.to_thread(ai_prepare, title, content)
        except ValueError as exc:
            return material_form(request, values=load_material_draft(request,did), draft_id=did,
                                 notice=str(exc)+' Исходный текст и файл сохранены. Можно повторить или опубликовать без ИИ.',
                                 status=503)
        with db() as c:
            updated = c.execute('UPDATE material_drafts SET title=?,content=?,state=? WHERE id=? AND user_id=?',
                                (edited_title,edited_content,'ready',did,u['id'])).rowcount
        if not updated:
            return error(request, 'Черновик был отменён. Тема не опубликована.', 409)
    if mode == 'publish':
        return publish_material_draft(request, did, 'processed')
    return redirect('/materials/drafts/' + did)


@app.post('/materials')
async def create_material(request: Request):
    async with request.form(max_part_size=MAX_UPLOAD) as form:
        return await process_material_form(request, form)


def publish_material_draft(request, did, choice, contribute=False):
    u = user(request)
    if choice not in ('original', 'processed'):
        return error(request, 'Выберите исходный или подготовленный текст.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        d = c.execute('SELECT * FROM material_drafts WHERE id=? AND user_id=? AND created>?',
                      (did,u['id'],int(time.time())-DRAFT_LIFETIME)).fetchone()
        if not d or d['state'] != 'ready':
            return error(request, 'Черновик недоступен, ещё не готов или уже опубликован.', 409)
        if not c.execute('SELECT 1 FROM subjects WHERE id=?', (d['subject_id'],)).fetchone():
            return error(request, 'Предмет больше не доступен.', 409)
        title = d['original_title'] if choice=='original' else d['title']
        content = d['original_content'] if choice=='original' else d['content']
        mid = c.execute('''INSERT INTO materials
            (subject_id,title,kind,content,url,file_path,original_name,author,created)
            VALUES(?,?,?,?,?,?,?,?,?)''',
            (d['subject_id'],title,d['kind'],content,'',d['file_path'],d['original_name'],u['id'],int(time.time()))).lastrowid
        if contribute and choice == 'processed':
            c.executemany('INSERT OR IGNORE INTO training_pairs VALUES(?,?)', training_pairs(d))
        c.execute('DELETE FROM material_drafts WHERE id=? AND user_id=?', (did,u['id']))
    return redirect(f'/materials/{mid}', 'Тема добавлена в выбранный предмет.')


@app.post('/materials/drafts/{did}/publish')
async def confirm_material(request: Request, did: str):
    form = await request.form()
    denied = guard(request, form)
    if denied is not None:
        return denied
    return publish_material_draft(request, did, str(form.get('choice', 'processed')), form.get('contribute')=='yes')


@app.post('/materials/drafts/{did}/discard')
async def discard_material(request: Request, did: str):
    form = await request.form()
    denied = guard(request, form)
    if denied is not None:
        return denied
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        d = c.execute('SELECT * FROM material_drafts WHERE id=? AND user_id=?', (did,user(request)['id'])).fetchone()
        if not d:
            return error(request, 'Черновик недоступен или уже удалён.', 409)
        c.execute('DELETE FROM material_drafts WHERE id=? AND user_id=?', (did,user(request)['id']))
    unused_upload(d['file_path'])
    return redirect(f'/subjects/{d["subject_id"]}', 'Черновик темы удалён.')


@app.get('/materials/{mid}')
def material(request:Request,mid:int):
    actor = user(request)
    with db() as c:
        m = c.execute("""SELECT m.*,s.title AS subject_title,u.name AS author_name FROM materials m
                         JOIN subjects s ON s.id=m.subject_id LEFT JOIN users u ON u.id=m.author
                         WHERE m.id=? AND m.deleted IS NULL""",(mid,)).fetchone()
        if not m:
            return error(request,'Материал не найден.',404)
        c.execute('INSERT INTO hits VALUES(?,1) ON CONFLICT(sid) DO UPDATE SET total=total+1',(m['subject_id'],))
        if actor:
            c.execute("""INSERT INTO visits VALUES(?,?,?) ON CONFLICT(user_id,material_id)
                         DO UPDATE SET viewed=excluded.viewed""",(actor['id'],mid,time.time_ns()))
    source = ''
    if staff(actor):
        field = f'<label>Название темы<input name="title" maxlength="160" required value="{esc(m["title"])}"></label>'
        rename = post_form(request, f'/manage/rename/{mid}', field, 'Переименовать')
        remove = post_form(request, f'/manage/delete/{mid}', '', 'Переместить в корзину', 'danger')
        source = f'<details><summary>Управление темой</summary>{rename}{remove}</details>'
    by=('<a href="/people/%s">%s</a>'%(m['author'],esc(m['author_name']))) if m['author'] else 'Начальный учебный материал'
    download=f'<a class="primary" href="/materials/{mid}/download">Скачать {esc(m["original_name"])}</a>' if m['file_path'] else ''
    return page(request,f'<div class="editor"><a class="back-btn" href="/subjects/{m["subject_id"]}">← {esc(m["subject_title"])}</a><h2>{esc(m["title"])}</h2><p>{esc(m["kind"])} · {by}</p>{reading(request,m,actor)}<div class="preview">{esc(m["content"])}</div><div class="actions">{source}{download}</div>{aids(m)}{discussion(request,mid,actor)}</div>',m['title'],notes=True)

@app.get('/materials/{mid}/download')
def download(request:Request,mid:int):
    with db() as c: m=c.execute('SELECT * FROM materials WHERE id=? AND deleted IS NULL',(mid,)).fetchone()
    if not m or not m['file_path'] or not (DATA/'uploads'/m['file_path']).is_file(): return error(request,'Файл не найден.',404)
    return FileResponse(DATA/'uploads'/m['file_path'],filename=m['original_name'],media_type='application/octet-stream',headers={'X-Content-Type-Options':'nosniff'})

@app.get('/about')
def about(request:Request):
    return page(request,'<div class="editor"><div class="eyebrow">УЧИТЬСЯ ЛЕГЧЕ ВМЕСТЕ</div><h2>Один сборник. Общие знания.</h2><p>Откройте дисциплину и выберите материал. Для чтения регистрация не нужна.</p><p>Создайте аккаунт, чтобы добавлять темы в готовые предметы и сохранять избранное. Основные предметы закреплены и не редактируются пользователями.</p><p>При добавлении темы встроенная модель SbornikAI помогает исправлять опечатки в учебных терминах. В сравнении видны исходный и предложенный варианты. Выберите нужный вариант перед публикацией.</p><p>Для старта добавлены восемь учебных тем с объяснениями и примерами. Участники дополняют библиотеку своими текстами и файлами. Внешних подборок учебников нет.</p></div>','Как это работает')

@app.middleware('http')
async def size_limit(request:Request, call_next):
    if request.method=='POST':
        try:
            size=int(request.headers.get('content-length','0'))
        except ValueError:
            return HTMLResponse('Некорректный размер запроса',400)
        limit = (2 if request.url.path == '/materials' else 1)*MAX_UPLOAD+512000
        if size>limit:
            return HTMLResponse('Запрос слишком большой. Каждый файл должен быть до 10 МБ.',413)
        total=0
        receive=request._receive
        async def limited_receive():
            nonlocal total
            message=await receive()
            total+=len(message.get('body',b''))
            if total>limit:
                from starlette.exceptions import HTTPException
                raise HTTPException(413,'Запрос слишком большой')
            return message
        request._receive=limited_receive
    return await call_next(request)

ROLES = {'user': 'Пользователь', 'moderator': 'Модератор', 'owner': 'Владелец'}
STATUS = {'pending': 'На рассмотрении', 'approved': 'Одобрено', 'rejected': 'Отклонено'}


def staff(u):
    return u and u['role'] in ('owner', 'moderator')


def post_form(request, url, fields, label, style='primary'):
    return (f'<form method="post" action="{url}">{hidden(csrf(request))}{fields}'
            f'<button class="{style}">{label}</button></form>')


@app.get('/proposals')
def proposals(request: Request):
    u = user(request)
    if not u:
        return redirect('/login', 'Войдите, чтобы предложить предмет.')
    with db() as c:
        rows = c.execute('SELECT * FROM proposals WHERE author=? ORDER BY id DESC', (u['id'],)).fetchall()
    fields = f"""<label>Название предмета<input name="title" required maxlength="120" placeholder="Например, теория вероятностей"></label>
        <label>Направление<select name="category">{options('')}</select></label>"""
    content = '<h2>Предложить предмет</h2><p>После одобрения предмет появится в каталоге для всех студентов.</p>'
    content += post_form(request, '/proposals', fields, 'Отправить заявку')
    if rows:
        content += '<h3>Мои заявки</h3>'
    for row in rows:
        title = esc(row['title'])
        if row['subject_id']:
            title = f'<a href="/subjects/{row["subject_id"]}">{title} ↗</a>'
        content += f'<div class="line">{title}<small>{STATUS[row["status"]]}</small></div>'
    return page(request, f'<div class="editor narrow">{content}</div>', 'Заявки', 'proposals')


def normalized(value):
    return ' '.join(value.split()).casefold().replace('ё', 'е')


@app.post('/proposals')
async def propose(request: Request):
    form = await request.form()
    failure = guard(request, form)
    if failure:
        return failure
    title = ' '.join(str(form.get('title', '')).split())
    category = str(form.get('category', ''))
    if not 2 <= len(title) <= 120 or category not in CATEGORIES:
        return error(request, 'Проверьте название и направление предмета.')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        existing = c.execute("SELECT title FROM subjects UNION ALL SELECT title FROM proposals WHERE status='pending'")
        if any(normalized(row[0]) == normalized(title) for row in existing):
            return error(request, 'Такой предмет уже есть в каталоге или ожидает рассмотрения.', 409)
        c.execute('INSERT INTO proposals(author,title,category) VALUES(?,?,?)', (user(request)['id'], title, category))
    return redirect('/proposals', 'Заявка отправлена.')


@app.get('/manage')
def manage(request: Request):
    actor = user(request)
    if not staff(actor):
        return error(request, 'Нет доступа к модерации.', 403)
    with db() as c:
        queue = c.execute("""SELECT p.*,u.name FROM proposals p JOIN users u ON u.id=p.author
                             WHERE status='pending' ORDER BY p.id""").fetchall()
        trash = c.execute('SELECT id,title FROM materials WHERE deleted IS NOT NULL ORDER BY deleted DESC').fetchall()
        accounts = []
        if actor['role'] == 'owner':
            accounts = c.execute("SELECT id,name,email,role FROM users WHERE role!='owner' ORDER BY role,name").fetchall()
    content = '<a class="secondary" href="/control">Статистика, жалобы и журнал →</a><h2>Заявки на предметы</h2>'
    if not queue:
        content += '<p>Новых заявок нет.</p>'
    for item in queue:
        fields = '<button class="secondary" name="reject" value="1">Отклонить</button> '
        controls = post_form(request, f'/manage/decision/{item["id"]}', fields, 'Одобрить')
        content += f'<div class="line"><div>{esc(item["title"])}<small>{esc(item["category"])} · {esc(item["name"])}</small></div>{controls}</div>'
    if actor['role'] == 'owner':
        content += '<h2>Участники</h2>'
        if not accounts:
            content += '<p>Здесь появятся зарегистрированные пользователи.</p>'
        for item in accounts:
            action, label = ('revoke', 'Снять права') if staff(item) else ('grant', 'Назначить модератором')
            controls = post_form(request, f'/manage/{action}/{item["id"]}', '', label, 'secondary')
            content += f'<div class="line"><div>{esc(item["name"])} · {ROLES[item["role"]]}<small>{esc(item["email"])}</small></div>{controls}</div>'
    content += '<h2>Корзина</h2><p>Чтобы переименовать или удалить тему, откройте её в каталоге.</p>'
    for item in trash:
        controls = post_form(request, f'/manage/restore/{item["id"]}', '', 'Восстановить', 'secondary')
        content += f'<div class="line">{esc(item["title"])}{controls}</div>'
    return page(request, f'<div class="editor">{content}</div>', 'Модерация', 'manage')


@app.post('/manage/{action}/{item_id}')
async def moderate(request: Request, action: str, item_id: int):
    form = await request.form()
    if not check_csrf(request, form):
        return error(request, 'Обновите страницу.', 403)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        actor = user(request)
        if not staff(actor):
            return error(request, 'Недостаточно прав.', 403)
        if action in ('grant', 'revoke'):
            if actor['role'] != 'owner':
                return error(request, 'Только владелец может менять роли.', 403)
            role = 'moderator' if action == 'grant' else 'user'
            result = c.execute("UPDATE users SET role=? WHERE id=? AND role!='owner'", (role, item_id))
        elif action == 'decision':
            item = c.execute("SELECT * FROM proposals WHERE id=? AND status='pending'", (item_id,)).fetchone()
            if not item:
                return error(request, 'Заявка уже рассмотрена или отсутствует.', 409)
            status, sid = 'rejected', None
            if 'reject' not in form:
                sid = c.execute("INSERT INTO subjects(title,category,description,updated) VALUES(?,?,'',?)",
                                (item['title'], item['category'], int(time.time()))).lastrowid
                status = 'approved'
            result = c.execute('UPDATE proposals SET status=?,subject_id=? WHERE id=?', (status, sid, item_id))
        elif action == 'rename':
            title = str(form.get('title', '')).strip()
            if not 1 <= len(title) <= 160:
                return error(request, 'Введите название до 160 символов.')
            result = c.execute('UPDATE materials SET title=? WHERE id=? AND deleted IS NULL', (title, item_id))
        elif action == 'delete':
            result = c.execute('UPDATE materials SET deleted=? WHERE id=? AND deleted IS NULL', (int(time.time()), item_id))
        elif action == 'restore':
            result = c.execute('UPDATE materials SET deleted=NULL WHERE id=? AND deleted IS NOT NULL', (item_id,))
        else:
            return error(request, 'Такого действия нет.', 404)
        if not result.rowcount:
            return error(request, 'Запись недоступна.', 409)
        community.log(c,actor['id'],action,item_id)
    target = f'/materials/{item_id}' if action in ('rename', 'restore') else '/manage'
    return redirect(target, 'Изменения сохранены.')


@app.post('/theme')
async def change_theme(request: Request):
    form = await request.form()
    if not check_csrf(request, form):
        return error(request, 'Обновите страницу.', 403)
    target = str(form.get('target', '/'))
    if not re.fullmatch(r'/[a-zA-Z0-9/_-]*(?:\?[^\r\n]*)?', target) or target.startswith('//'):
        target = '/'
    response = redirect(target)
    theme = 'dark' if form.get('theme') == 'dark' else 'light'
    response.set_cookie('theme', theme, max_age=31536000, httponly=True,
                        secure=request.url.scheme == 'https', samesite='lax')
    return response


def stamp(timestamp):
    return time.strftime('%d.%m.%Y · %H:%M', time.localtime(timestamp))


DEMO_SCORES = os.getenv('SBORNIK_DEMO_SCORES','1') != '0'


def material_list(request, view, q, sort, sid=None):
    account = user(request)
    uid = account['id'] if account else -1
    order = {'new': 'Сначала новые', 'old': 'Сначала старые', 'rating': 'По рейтингу', 'votes': 'Только голоса читателей',
             'name': 'По алфавиту', 'reverse': 'По алфавиту Я–А', 'comments': 'По обсуждаемости'}
    if not DEMO_SCORES:
        order.pop('votes')
    if view == 'history':
        order = {'viewed': 'Недавно открытые', **order}
    if sort not in order:
        sort = next(iter(order))
    conditions = ['m.deleted IS NULL']
    params = [int(DEMO_SCORES and sort != 'votes'), uid, uid]
    if sid is not None:
        conditions.append('m.subject_id=?')
        params.append(sid)
    if view == 'history':
        conditions.append('v.viewed IS NOT NULL')
    if view == 'saved':
        conditions.append('b.user_id IS NOT NULL')
    with db() as c:
        rows = c.execute(f"""SELECT m.id,m.title,m.kind,m.created,m.content,s.title AS subject,
                   b.user_id AS saved,v.viewed,
                   ? * COALESCE(d.points,0) AS demo,
                   COALESCE((SELECT sum(value) FROM votes WHERE material_id=m.id),0) AS rating,
                   (SELECT count(*) FROM comments WHERE material_id=m.id) AS replies
                   FROM materials m JOIN subjects s ON s.id=m.subject_id
                   LEFT JOIN demo_scores d ON d.material_id=m.id
                   LEFT JOIN bookmarks b ON b.material_id=m.id AND b.user_id=?
                   LEFT JOIN visits v ON v.material_id=m.id AND v.user_id=?
                   WHERE {' AND '.join(conditions)} ORDER BY m.created DESC,m.id DESC""",params).fetchall()
    if q:
        rows = [r for r in rows if study.matches(q,' '.join((r['title'],r['content'],r['subject'])))]
    if sort in ('rating','votes'):
        rows.sort(key=lambda r:r['rating'] + r['demo'],reverse=True)
    elif sort in ('name','reverse'):
        rows.sort(key=lambda r:r['title'].casefold().replace('ё','е'),reverse=sort=='reverse')
    elif sort == 'old':
        rows.reverse()
    elif sort != 'new':
        field = 'replies' if sort == 'comments' else sort
        rows.sort(key=lambda r:r[field],reverse=True)
    choices = ''.join(f'<option value="{key}" {"selected" if key==sort else ""}>{name}</option>'
                      for key,name in order.items())
    state = '' if sid else f'<input type="hidden" name="view" value="{view}">'
    controls = f"""<form class="browse">{state}
        <label class="search">{icon('search')}<input type="search" name="q" aria-label="Поиск по материалам"
        value="{esc(q)}" placeholder="Поиск по материалам"></label>
        <select name="sort" aria-label="Сортировка материалов">{choices}</select>
        <button class="primary">Применить</button></form>"""
    items = []
    for row in rows:
        meta = esc(row['kind'] if sid else row['subject'])
        when = 'Открыто ' + stamp(row['viewed']/1e9) if view == 'history' else stamp(row['created'])
        mark = icon('bookmark') if row['saved'] else ''
        bonus = f'<small class="demo-score">демо +{row["demo"]}</small>' if row['demo'] else ''
        items.append(f"""<a class="material entry" href="/materials/{row['id']}"><div>
            <small>{meta} · {when}</small><h3>{esc(row['title'])}</h3>
            <p>{esc(math_editor.excerpt(row['content']))}</p></div>
            <div class="numbers">{mark}<span title="Рейтинг с учётом отмеченных стартовых баллов">{icon('thumbs-up')}{row['rating']+row['demo']}</span>{bonus}
            <span title="Комментарии">{icon('message-circle')}{row['replies']}</span>{icon('arrow-up-right')}</div></a>""")
    empty = {'history':'Здесь появятся материалы, которые вы откроете.',
             'saved':'Нажмите «В избранное» под нужным материалом.',
             'subject':'В этом предмете пока нет тем. Добавьте первую.'}
    message = 'Пока ничего не найдено.' if q else empty.get(view,'Пока нет материалов.')
    if any(r['demo'] for r in rows):
        controls += '<p class="demo-help">Рейтинг включает стартовые демобаллы. Для сравнения без них выберите «Только голоса читателей».</p>'
    return controls + (''.join(items) or f'<div class="empty">{message}</div>')


def favorites_tabs(view):
    return '<div class="filters">' + ''.join(
        f'<a class="filter {"selected" if key==view else ""}" href="/?view={key}">{label}</a>'
        for key,label in [('saved','Материалы'),('favorites','Дисциплины')]) + '</div>'


@app.post('/history/clear')
async def clear_history(request: Request):
    denied = guard(request, await request.form())
    if denied:
        return denied
    with db() as c:
        c.execute('DELETE FROM visits WHERE user_id=?',(user(request)['id'],))
    return redirect('/?view=history')


@app.post('/materials/{mid}/interact')
async def interact(request: Request, mid: int):
    form = await request.form()
    denied = guard(request, form)
    if denied:
        return denied
    action = form.get('action')
    anchor = 'feedback'
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        actor = user(request)
        if not actor:
            return redirect('/login')
        uid = actor['id']
        if not c.execute('SELECT 1 FROM materials WHERE id=? AND deleted IS NULL',(mid,)).fetchone():
            return error(request, 'Материал недоступен.', 404)
        if action in ('like','dislike'):
            c.execute("""INSERT INTO votes VALUES(?,?,?) ON CONFLICT(user_id,material_id)
                         DO UPDATE SET value=excluded.value""",(uid,mid,1 if action=='like' else -1))
        elif action == 'unvote':
            c.execute('DELETE FROM votes WHERE user_id=? AND material_id=?',(uid,mid))
        elif action == 'save':
            c.execute('INSERT OR IGNORE INTO bookmarks VALUES(?,?)',(uid,mid))
        elif action == 'unsave':
            c.execute('DELETE FROM bookmarks WHERE user_id=? AND material_id=?',(uid,mid))
        elif action == 'comment':
            body = str(form.get('body','')).strip()
            nonce = str(form.get('nonce',''))
            if not 1 <= len(body) <= 2000 or not re.fullmatch('[a-f0-9]{32}',nonce):
                return error(request, 'Введите комментарий от 1 до 2 000 символов и повторите отправку.')
            c.execute("""INSERT INTO comments(user_id,material_id,body,created,nonce)
                         VALUES(?,?,?,?,?) ON CONFLICT(user_id,nonce) DO NOTHING""",
                      (uid,mid,body,int(time.time()),nonce))
            if c.execute('SELECT changes()').fetchone()[0]:
                author=c.execute('SELECT author FROM materials WHERE id=?',(mid,)).fetchone()[0]
                if author!=uid:
                    community.notify(c,author,mid,'Новый комментарий')
            anchor = 'comments'
        elif action == 'remove':
            deleted = c.execute('DELETE FROM comments WHERE id=? AND material_id=? AND (user_id=? OR ?)',
                                (str(form.get('comment_id','')),mid,uid,staff(actor)))
            if not deleted.rowcount:
                return error(request,'Комментарий недоступен для удаления.',403)
            if staff(actor):
                community.log(c,uid,'remove',mid)
            anchor = 'comments'
        else:
            return error(request,'Неизвестное действие.')
    return redirect(f'/materials/{mid}#{anchor}')


def discussion(request, mid, actor):
    uid = actor['id'] if actor else -1
    with db() as c:
        demo = c.execute('SELECT points FROM demo_scores WHERE material_id=?',(mid,)).fetchone() if DEMO_SCORES else None
        votes = c.execute("""SELECT count(*) FILTER(WHERE value=1) AS likes,
                           count(*) FILTER(WHERE value=-1) AS dislikes,
                           max(value) FILTER(WHERE user_id=?) AS mine FROM votes WHERE material_id=?""",
                          (uid,mid)).fetchone()
        saved = c.execute('SELECT 1 FROM bookmarks WHERE user_id=? AND material_id=?',(uid,mid)).fetchone()
        comments = c.execute("""SELECT c.*,u.name FROM comments c JOIN users u ON u.id=c.user_id
                                WHERE material_id=? ORDER BY c.id DESC""",(mid,)).fetchall()
    url = f'/materials/{mid}/interact'
    token = hidden(csrf(request))
    controls = []
    for value,action,label,symbol,count in [(1,'like','Лайк','thumbs-up',votes['likes']),
                                            (-1,'dislike','Дизлайк','thumbs-down',votes['dislikes'])]:
        pressed = votes['mine'] == value
        controls.append(f"""<button class="secondary" name="action" value="{'unvote' if pressed else action}"
            aria-pressed="{str(pressed).lower()}" aria-label="{label} · {count}">{icon(symbol)}{count}</button>""")
    controls.append(f"""<button class="secondary" name="action" value="{'unsave' if saved else 'save'}"
        aria-pressed="{str(bool(saved)).lower()}">{icon('bookmark')}{'В избранном' if saved else 'В избранное'}</button>""")
    form = '<p><a href="/login">Войдите</a>, чтобы оценить материал, сохранить его или оставить комментарий.</p>'
    if actor:
        form = f"""<form method="post" action="{url}">{token}
            <input type="hidden" name="nonce" value="{secrets.token_hex(16)}">
            <textarea name="body" maxlength="2000" required aria-label="Комментарий" placeholder="Задайте вопрос или дополните конспект"></textarea>
            <button class="primary" name="action" value="comment">Отправить</button></form>"""
    blocks = []
    for item in comments:
        delete = ''
        if uid == item['user_id'] or staff(actor):
            delete = f"""<form method="post" action="{url}">{token}
                <input type="hidden" name="comment_id" value="{item['id']}">
                <button class="remove" name="action" value="remove">Удалить</button></form>"""
        blocks.append(f"""<article class="comment"><div class="line"><strong>{esc(item['name'])}</strong>
            <small>{stamp(item['created'])}</small>{delete}</div><div>{esc(item['body'])}</div></article>""")
    details = ''
    if demo:
        total = demo[0]+votes['likes']-votes['dislikes']
        details = f'<p class="demo-help">Рейтинг {total} · стартовые демобаллы +{demo[0]}. На кнопках показаны только голоса читателей.</p>'
    return f"""{details}<form id="feedback" class="actions" method="post" action="{url}">{token}{''.join(controls)}</form>
        <section id="comments"><h2>Комментарии <small>{len(comments)}</small></h2>{form}{''.join(blocks)}</section>"""


home, reading, aids = community.install(sys.modules[__name__])
