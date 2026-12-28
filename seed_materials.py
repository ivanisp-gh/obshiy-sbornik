"""Add requested initial topics to an existing application DB; standard library only."""
import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATEGORIES = {
    'Программирование на языке Python': 'IT и технологии',
    'Аналитическая геометрия': 'Точные науки',
    'Фундаментальная информатика': 'IT и технологии',
    'Дискретная математика': 'Точные науки',
    'Линейная алгебра': 'Точные науки',
    'Математический анализ': 'Точные науки',
    'Общественный проект «Обучение служением»': 'Гуманитарные',
    'Инструменты промышленной разработки': 'IT и технологии',
    'Иностранный язык (Английский)': 'Гуманитарные',
}


def load_lessons(path=None):
    lessons = json.loads(Path(path or ROOT / 'lessons.json').read_text(encoding='utf-8'))
    if not isinstance(lessons, list) or not lessons:
        raise ValueError('Неверный формат lessons.json: ожидается непустой список.')
    keys = set()
    for lesson in lessons:
        if not isinstance(lesson, dict):
            raise ValueError('Тема должна быть объектом.')
        for field in ('key', 'subject', 'title', 'kind', 'content'):
            if not isinstance(lesson.get(field), str) or not lesson[field].strip():
                raise ValueError(f'Не заполнено поле темы: {field}')
        if lesson['key'] in keys:
            raise ValueError('Повторяется идентификатор начальной темы.')
        keys.add(lesson['key'])
        if lesson['subject'] not in CATEGORIES:
            raise ValueError('Неизвестная дисциплина начальной темы.')
        if len(lesson['title']) > 160 or len(lesson['content']) > 100000:
            raise ValueError('Превышена длина названия или текста темы.')
    return lessons


def seed_lessons(database, lessons_path=None):
    """Insert once per topic, never replace user data or create user accounts."""
    database = Path(database)
    if not database.is_file():
        raise ValueError('База не найдена. Сначала запустите сайт один раз.')
    lessons = load_lessons(lessons_path)
    added = existing = 0
    with closing(sqlite3.connect(database, timeout=15)) as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'subjects', 'materials', 'app_meta'}.issubset(tables):
            raise ValueError('Это не инициализированная база «Общего сборника».')
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute('''CREATE TABLE IF NOT EXISTS demo_scores(
                material_id INTEGER PRIMARY KEY REFERENCES materials(id) ON DELETE CASCADE,
                points INTEGER NOT NULL CHECK(points BETWEEN 1 AND 10))''')
            for lesson in lessons:
                marker = 'initial_lessons_v1:' + lesson['key']
                saved = conn.execute('SELECT value FROM app_meta WHERE key=?', (marker,)).fetchone()
                if saved:
                    # Upgrade only unchanged, bundled originals. Preserve IDs and moderation state.
                    if lessons_path is None:
                        record = conn.execute(
                            'SELECT content FROM materials WHERE id=? AND author IS NULL',
                            (saved[0],)
                        ).fetchone()
                        if record and record[0] and hashlib.sha256(record[0].encode()).hexdigest() in lesson.get('original_hashes', ()):
                            conn.execute('UPDATE materials SET content=? WHERE id=?',
                                         (lesson['content'], saved[0]))
                    existing += 1
                    continue
                row = conn.execute('SELECT id FROM subjects WHERE title=? ORDER BY id LIMIT 1',
                                   (lesson['subject'],)).fetchone()
                if row:
                    sid = row[0]
                else:
                    sid = conn.execute(
                        "INSERT INTO subjects(title,description,category,updated) VALUES(?,'',?,?)",
                        (lesson['subject'], CATEGORIES[lesson['subject']], int(time.time()))
                    ).lastrowid
                row = conn.execute(
                    'SELECT id FROM materials WHERE subject_id=? AND title=? ORDER BY id LIMIT 1',
                    (sid, lesson['title'])
                ).fetchone()
                if row:
                    # A matching user-written topic is kept exactly as it was.
                    mid = row[0]
                    existing += 1
                else:
                    mid = conn.execute(
                        'INSERT INTO materials(subject_id,title,kind,content,created) VALUES(?,?,?,?,?)',
                        (sid, lesson['title'], lesson['kind'], lesson['content'], int(time.time()))
                    ).lastrowid
                    added += 1
                conn.execute('INSERT INTO app_meta(key,value) VALUES(?,?)', (marker, str(mid)))
            if lessons_path is None:
                for lesson in lessons:
                    conn.execute("""INSERT OR IGNORE INTO demo_scores(material_id,points)
                        SELECT m.id,? FROM materials m JOIN app_meta a ON m.id=a.value
                        WHERE a.key=? AND m.author IS NULL""",
                        (lesson['demo_points'], 'initial_lessons_v1:' + lesson['key']))
    return {'added': added, 'existing': existing}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Добавить 50 учебных тем без удаления старых данных.')
    parser.add_argument('--database', type=Path,
                        default=Path(os.environ.get('DATA_DIR', str(ROOT / 'data'))) / 'library.sqlite3')
    args = parser.parse_args()
    try:
        result = seed_lessons(args.database)
    except (ValueError, sqlite3.Error, OSError) as exc:
        parser.exit(1, f'Не удалось добавить темы: {exc}\n')
    print(f'Добавлено: {result["added"]}. Уже есть: {result["existing"]}.')
    print(f'База: {args.database.resolve()}')
