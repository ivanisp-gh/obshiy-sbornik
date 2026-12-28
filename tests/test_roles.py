import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import main
from owner import appoint


class AccessTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(main, 'DATA', Path(folder.name)))
        self.enterContext(patch.object(main, 'DB', Path(folder.name) / 'test.db'))
        main.init_db()
        self.clients = []
        for name in ['owner', 'mod', 'student']:
            client = TestClient(main.app)
            client.get('/register')
            self.clients.append(client)
            self.assertEqual(self.send(client, '/register', name=name, email=name+'@example.com',
                                       password='example-test-password', role='owner'), 303)
        self.owner, self.mod, self.student = self.clients
        appoint('owner@example.com')
        self.assertEqual(self.send(self.owner, '/manage/grant/2'), 303)

    def send(self, client, path, **fields):
        return client.post(path, data=dict(csrf=client.cookies['csrf'], **fields), follow_redirects=False).status_code

    def test_owner_only_and_immediate_revocation(self):
        with self.assertRaises(ValueError):
            appoint('student@example.com')
        self.assertEqual(self.student.get('/manage').status_code, 403)
        self.assertEqual(self.send(self.student, '/manage/grant/3'), 403)
        self.assertEqual(self.send(self.mod, '/manage/grant/3'), 403)
        self.assertEqual(self.owner.post('/manage/grant/3').status_code, 403)
        self.assertEqual(self.send(self.owner, '/manage/revoke/1'), 409)
        self.assertEqual(self.send(self.owner, '/manage/revoke/2'), 303)
        self.assertEqual(self.send(self.mod, '/manage/delete/1'), 403)

    def test_queue(self):
        self.assertEqual(self.send(self.student, '/proposals', title='Физика', category='Точные науки'), 303)
        self.assertEqual(self.send(self.student, '/proposals', title=' физИка ', category='Точные науки'), 409)
        self.assertEqual(self.send(self.student, '/manage/decision/1'), 403)
        self.assertEqual(self.send(self.mod, '/manage/decision/1'), 303)
        self.assertEqual(self.send(self.owner, '/manage/decision/1'), 409)
        self.assertIn('Физика', self.student.get('/').text)
        self.assertIn('Одобрено', self.student.get('/proposals').text)
        self.assertEqual(self.send(self.student, '/proposals', title='Оптика', category='Точные науки'), 303)
        self.assertEqual(self.send(self.mod, '/manage/decision/2', reject='1'), 303)
        self.assertNotIn('Оптика', self.student.get('/').text)
        self.assertIn('Отклонено', self.student.get('/proposals').text)

    def test_trash(self):
        self.assertEqual(self.send(self.student, '/manage/rename/1', title='test'), 403)
        self.assertEqual(self.send(self.mod, '/manage/rename/1', title='Секретный конспект'), 303)
        uploads = main.DATA / 'uploads'
        uploads.mkdir(exist_ok=True)
        (uploads/'example.txt').write_text('example')
        with main.db() as c:
            c.execute("UPDATE materials SET file_path='example.txt',original_name='notes.txt' WHERE id=1")
        self.assertEqual(self.student.get('/materials/1/download').status_code, 200)
        self.assertEqual(self.send(self.mod, '/manage/delete/1'), 303)
        main.init_db()
        for path in ['/materials/1', '/materials/1/download']:
            self.assertEqual(self.student.get(path).status_code, 404)
        self.assertNotIn('Секретный конспект', self.student.get('/?view=recent').text)
        self.assertIn('Пока ничего не найдено', self.student.get('/?q=Секретный').text)
        self.assertEqual(self.send(self.owner, '/manage/restore/1'), 303)
        self.assertIn('Секретный конспект', self.student.get('/materials/1').text)
