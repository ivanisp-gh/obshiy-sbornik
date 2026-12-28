import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
import ai_backend
import main
from sbornik_ai import edit


class BuiltInTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('Network access forbidden')))

    def test_local(self):
        self.assertEqual(ai_backend.ai_status()['provider'],'sbornik')
        self.assertEqual(ai_backend.ai_prepare('матиматика','мы знаем что матрциа — это это таблица ,которая содержит числа.'),
                         ('Математика','Мы знаем, что матрица — это таблица, которая содержит числа.'))
        with self.assertRaises(ValueError):
            ai_backend.ai_prepare('Тема','а'*10001)

    def test_protected(self):
        text = '~~~python\nматрциа\n~~~\n$$\nматрциа\n$$\n# x = 4\nhttps://site.ru/матрциа\n    print("матрциа")\nA = B + C'
        self.assertEqual(edit(text),text)

    def test_publication_consent(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main,'DB',Path(tmp)/'library.sqlite3'))
        main.init_db()
        client = TestClient(main.app)
        client.get('/register')
        client.post('/register',data={'csrf':client.cookies['csrf'],'email':'test@example.org',
                                      'name':'Автор','password':'only-for-testing'})
        token = client.cookies['csrf']
        for choice, consent, expected_count in [('original','yes',0),('processed','',0),('processed','yes',1)]:
            response = client.post('/materials',data={'csrf':token,'title':'Тема','content':'Это матрциа.',
                                                       'mode':'ai','kind':'Конспект','subject_id':'1'})
            self.assertIn('матрциа → матрица',response.text)
            self.assertIn('Это матрица.',response.text)
            published = client.post(response.url.path+'/publish',data={'csrf':token,'choice':choice,'contribute':consent})
            self.assertIn('Это матрица.' if choice=='processed' else 'Это матрциа.',published.text)
            with main.db() as c:
                self.assertEqual(c.execute('SELECT count(*) FROM training_pairs').fetchone()[0],expected_count)
