import os
import re
import tempfile
import unittest
from unittest.mock import patch

temporary = tempfile.TemporaryDirectory()
os.environ['DATA_DIR'] = temporary.name
from fastapi.testclient import TestClient
import main


class LibraryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main.init_db()

    def setUp(self):
        self.client=TestClient(main.app)

    def token(self,path='/'):
        response=self.client.get(path)
        token=re.search(r'name="csrf" value="([a-f0-9]+)"',response.text)
        return token.group(1) if token else self.client.cookies.get('csrf')

    def signup(self,name='Студент'):
        token=self.token('/register')
        response=self.client.post('/register',data={'csrf':token,'name':name,'email':name+os.urandom(4).hex()+'@example.org','password':'very-good-password'},follow_redirects=False)
        self.assertEqual(response.status_code,303,response.text)
        return self.client.cookies.get('csrf')

    def test_catalog_and_cyrillic_search(self):
        response=self.client.get('/')
        self.assertEqual(response.status_code,200)
        self.assertIn('Программирование на языке Python',response.text)
        self.assertEqual(response.text.count('<script'),1)
        self.assertIn('<script defer src="/static/plus.js"></script>',response.text)
        response=self.client.get('/?q=ПРОГРАММИРОВАНИЕ')
        self.assertIn('Программирование на языке Python',response.text)
        self.assertNotIn('<h3><a href="/subjects/3">Физика',response.text)

    def test_catalog_has_nine_subjects_and_eight_requested_topics(self):
        with main.db() as c:
            self.assertEqual({r[0] for r in c.execute('SELECT title FROM subjects')}, {title for title, _ in main.DEFAULT_SUBJECTS})
            self.assertEqual(c.execute('SELECT COUNT(*) FROM materials').fetchone()[0],50)
        self.signup()
        self.assertNotIn('name="url"',self.client.get('/materials/new').text)

    def test_migration_preserves_user_materials(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder, patch('main.DB',Path(folder)/'legacy.sqlite3'):
            main.init_db()
            with main.db() as c:
                c.execute('DELETE FROM materials')
                c.execute('DELETE FROM app_meta')
                c.execute('DELETE FROM subjects')
                uid=c.execute("INSERT INTO users(name,email,password) VALUES('User','migration@example.org','hash')").lastrowid
                sid=c.execute("INSERT INTO subjects(title,description,category,updated) VALUES('Программирование','Старое описание','IT и технологии',1)").lastrowid
                c.execute("INSERT INTO materials(subject_id,title,kind,content,created) VALUES(?,'Python: коллекции','Конспект','Стартер',1)",(sid,))
                c.execute("INSERT INTO materials(subject_id,title,kind,content,author,created) VALUES(?,'Python: коллекции','Конспект','Мой текст',?,1)",(sid,uid))
            main.init_db()
            main.init_db()
            with main.db() as c:
                rows=c.execute('SELECT * FROM materials').fetchall()
                self.assertEqual(len(rows),51)
                self.assertEqual([r['content'] for r in rows if r['author']==uid],['Мой текст'])
                self.assertEqual(c.execute('SELECT COUNT(*) FROM subjects').fetchone()[0],9)
                self.assertEqual(c.execute('SELECT title FROM subjects WHERE id=?',(sid,)).fetchone()[0],'Программирование на языке Python')

    def test_csrf_and_anonymous_write(self):
        self.assertEqual(self.client.post('/subjects/1/favorite',data={}).status_code,403)
        token=self.token()
        response=self.client.post('/subjects/1/favorite',data={'csrf':token},follow_redirects=False)
        self.assertEqual(response.headers['location'].split('?')[0],'/login')

    def test_auth_favorites_logout(self):
        token=self.signup()
        self.assertIn('httponly',self.client.get('/account').headers.get('set-cookie','').lower())
        self.client.post('/subjects/1/favorite',data={'csrf':token})
        response=self.client.get('/?view=favorites')
        self.assertIn('Программирование на языке Python',response.text)
        self.client.post('/subjects/1/favorite',data={'csrf':token})
        self.assertIn('Пока ничего не найдено',self.client.get('/?view=favorites').text)
        self.client.post('/logout',data={'csrf':token})
        self.assertEqual(self.client.get('/account',follow_redirects=False).headers['location'],'/login')

    def test_subjects_are_read_only_including_legacy_publish(self):
        token=self.signup()
        with main.db() as c:
            before=[tuple(row) for row in c.execute('SELECT * FROM subjects ORDER BY id')]
            uid=c.execute('SELECT id FROM users ORDER BY id DESC').fetchone()[0]
            c.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?,?,?,?)',
                      ('legacy-token',uid,1,'Недопустимая правка','Текст','Точные науки',1,'format',int(__import__('time').time())))
        for path in ['/subjects/new','/subjects/1/edit']:
            self.assertEqual(self.client.get(path).status_code,403)
        self.assertEqual(self.client.post('/subjects/prepare',data={'csrf':token,'title':'Новый предмет'}).status_code,403)
        self.assertEqual(self.client.post('/subjects/publish',data={'csrf':token,'draft_id':'legacy-token'}).status_code,403)
        with main.db() as c:
            self.assertEqual([tuple(row) for row in c.execute('SELECT * FROM subjects ORDER BY id')],before)
        self.assertNotIn('Редактировать ветку',self.client.get('/subjects/1').text)
        self.assertNotIn('Добавить дисциплину',self.client.get('/').text)

    def test_upload_download_and_escaping(self):
        token=self.signup()
        response=self.client.post('/materials',data={'csrf':token,'subject_id':'2','title':'<script>alert(1)</script>','content':'Текст','kind':'Конспект','url':''},files={'file':('../../note.txt',b'hello','text/plain')},follow_redirects=False)
        self.assertEqual(response.status_code,303,response.text)
        location=response.headers['location'].split('?')[0]
        self.assertIn('&lt;script&gt;',self.client.get(location).text)
        downloaded=self.client.get(location+'/download')
        self.assertEqual(downloaded.content,b'hello')
        self.assertEqual(downloaded.headers['content-type'],'application/octet-stream')
        self.assertIn('note.txt',downloaded.headers['content-disposition'])

    def test_ai_unavailable_and_preview(self):
        token=self.signup()
        data={'csrf':token,'title':'Новая тема','content':'Учебный текст','kind':'Конспект','mode':'ai','subject_id':'1'}
        with patch('sbornik_ai.model', side_effect=ValueError('Модель недоступна')):
            self.assertEqual(self.client.post('/materials',data=data).status_code,503)
        with patch('main.ai_prepare',return_value=('Новая тема','Подготовленный текст')):
            response=self.client.post('/materials',data=data)
        self.assertEqual(response.status_code,200)
        self.assertIn('Подготовленный текст',response.text)
        self.assertIn('Учебный текст',response.text)
        did=re.search(r'action="/materials/drafts/([^/]+)/publish"',response.text).group(1)
        outsider=TestClient(main.app)
        outsider.get('/register')
        outsider.post('/register',data={'csrf':outsider.cookies.get('csrf'),'name':'Другой','email':os.urandom(5).hex()+'@example.org','password':'very-good-password'})
        response=outsider.post('/materials/drafts/'+did+'/publish',data={'csrf':outsider.cookies.get('csrf')})
        self.assertEqual(response.status_code,409)


if __name__=='__main__':
    unittest.main()
