from io import BytesIO
from zipfile import ZipFile
import test_roles
import main
import community
import study
import unittest


class Platform(unittest.TestCase):
    setUp=test_roles.AccessTest.setUp
    send=test_roles.AccessTest.send

    def test_suggest(self):
        with main.db() as c:
            original=c.execute("SELECT content FROM materials WHERE id=1").fetchone()[0]
        self.assertEqual(self.send(self.student,'/work/save/1',base=community.digest(original),content='Правка'),303)
        self.assertEqual(self.send(self.student,'/work/accept/1',item=1),403)
        self.assertIn('Правка',self.mod.get('/versions/1').text)
        self.assertEqual(self.send(self.mod,'/work/accept/1',item=1),303)
        self.assertIn('Правка принята',self.student.get('/desk').text)
        self.assertEqual(self.send(self.mod,'/work/save/1',base=community.digest(original),content='Замена'),409)
        self.assertEqual(self.send(self.mod,'/work/restore/1',base=community.digest('Правка'),item=1),303)
        with main.db() as c:
            self.assertEqual(original,c.execute("SELECT content FROM materials WHERE id=1").fetchone()[0])

    def test_controls(self):
        self.assertEqual(self.send(self.student,'/work/file/1',label='Экзамен'),303)
        self.assertIn('Экзамен',self.student.get('/desk').text)
        self.assertNotIn('Экзамен',self.owner.get('/desk').text)
        self.assertEqual(self.send(self.student,'/work/flag/1',reason='Тест жалобы'),303)
        self.assertIn('Тест жалобы',self.mod.get('/control').text)
        self.assertEqual(self.student.get('/control').status_code,403)
        self.assertEqual(self.send(self.mod,'/work/ban/3',days=1),403)
        self.assertEqual(self.send(self.owner,'/work/ban/3',days=1),303)
        self.assertEqual(self.student.get('/desk',follow_redirects=False).status_code,303)
        self.assertEqual(self.send(self.student,'/login',email='student@example.com',password='example-test-password'),403)
        self.assertEqual(self.send(self.owner,'/work/ban/3',days=0),303)
        self.assertEqual(self.send(self.student,'/login',email='student@example.com',password='example-test-password'),303)
        self.assertEqual(self.send(self.mod,'/work/backup/0'),403)
        r=self.owner.post('/work/backup/0',data={'csrf':self.owner.cookies['csrf']})
        with ZipFile(BytesIO(r.content)) as z:
            self.assertIn('data/library.sqlite3',z.namelist())
            self.assertIsNone(z.testzip())

    def test_search(self):
        self.assertTrue(study.matches('матрциы','Умножение матрицы'))
        self.assertFalse(study.matches('Секретный','Дискретный'))
        with main.db() as c:
            self.assertEqual(study.classify(c,'умножение матриц матрица')['name'],'Линейная алгебра')
