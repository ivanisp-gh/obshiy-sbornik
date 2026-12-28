import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from seed_materials import ROOT, load_lessons, seed_lessons


class InitialTopicsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.database = Path(self.tmp.name) / 'library.sqlite3'
        with sqlite3.connect(self.database) as c:
            c.executescript('''
                CREATE TABLE users(id INTEGER PRIMARY KEY);
                CREATE TABLE subjects(id INTEGER PRIMARY KEY, title TEXT, description TEXT,
                    category TEXT, updated INTEGER);
                CREATE TABLE materials(id INTEGER PRIMARY KEY,
                    subject_id INTEGER REFERENCES subjects(id), title TEXT, kind TEXT,
                    content TEXT, created INTEGER, author INTEGER REFERENCES users(id));
                CREATE TABLE app_meta(key TEXT PRIMARY KEY, value TEXT);
            ''')

    def test_fifty_topics_in_nine_subjects_without_accounts(self):
        self.assertEqual(seed_lessons(self.database), {'added': 50, 'existing': 0})
        with sqlite3.connect(self.database) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM users').fetchone()[0], 0)
            rows = c.execute('SELECT s.title,COUNT(m.id) FROM subjects s JOIN materials m '
                             'ON m.subject_id=s.id GROUP BY s.id').fetchall()
            self.assertEqual(len(rows), 9)
            self.assertEqual(dict(rows)['Фундаментальная информатика'], 6)
            self.assertEqual(c.execute('SELECT MIN(length(content)) FROM materials WHERE id<=8').fetchone()[0] > 2500, True)

    def test_repeat_does_not_duplicate_or_overwrite(self):
        seed_lessons(self.database)
        with sqlite3.connect(self.database) as c:
            c.execute("UPDATE materials SET content='Правка после импорта' WHERE id=1")
        self.assertEqual(seed_lessons(self.database), {'added': 0, 'existing': 50})
        with sqlite3.connect(self.database) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM materials').fetchone()[0], 50)
            self.assertEqual(c.execute('SELECT content FROM materials WHERE id=1').fetchone()[0],
                             'Правка после импорта')

    def test_existing_user_topic_and_description_are_preserved(self):
        lesson = load_lessons()[0]
        with sqlite3.connect(self.database) as c:
            c.execute('INSERT INTO users VALUES(7)')
            c.execute('INSERT INTO subjects VALUES(1,?,?,?,0)',
                      (lesson['subject'], 'Описание участника', 'IT и технологии'))
            c.execute('INSERT INTO materials VALUES(1,1,?,?,?,0,7)',
                      (lesson['title'], 'Конспект', 'Мой собственный материал'))
        self.assertEqual(seed_lessons(self.database), {'added': 49, 'existing': 1})
        with sqlite3.connect(self.database) as c:
            self.assertEqual(c.execute('SELECT content,author FROM materials WHERE id=1').fetchone(),
                             ('Мой собственный материал', 7))
            self.assertEqual(c.execute('SELECT description FROM subjects WHERE id=1').fetchone()[0],
                             'Описание участника')

    def test_invalid_lesson_set_causes_no_partial_write(self):
        lessons = load_lessons()
        lessons[-1]['subject'] = 'Несуществующий предмет'
        file = Path(self.tmp.name) / 'broken.json'
        file.write_text(json.dumps(lessons, ensure_ascii=False), encoding='utf-8')
        with self.assertRaises(ValueError):
            seed_lessons(self.database, file)
        with sqlite3.connect(self.database) as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM subjects').fetchone()[0], 0)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM materials').fetchone()[0], 0)

    def test_command_line_works_without_importing_application(self):
        result = subprocess.run([sys.executable, str(ROOT / 'seed_materials.py'),
                                 '--database', str(self.database)], capture_output=True,
                                text=True, encoding='utf-8', check=True)
        self.assertIn('Добавлено: 50', result.stdout)


if __name__ == '__main__':
    unittest.main()
