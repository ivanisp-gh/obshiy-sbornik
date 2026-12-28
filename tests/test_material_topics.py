import html
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import main


class MaterialTopicTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data_dir = Path(self.temp.name)
        for target, value in [('main.DATA', self.data_dir), ('main.DB', self.data_dir / 'library.sqlite3')]:
            change = patch(target, value)
            change.start()
            self.addCleanup(change.stop)
        change = patch('main.ai_status', return_value={'ready': True, 'provider': 'sbornik', 'message': 'Тестовый локальный ИИ'})
        change.start()
        self.addCleanup(change.stop)
        main.init_db()
        self.client = TestClient(main.app)
        self.register(self.client, 'owner@example.org')

    def register(self, client, email):
        client.get('/register')
        client.post('/register', data={'csrf': client.cookies.get('csrf'), 'name': 'Участник',
                                      'email': email, 'password': 'safe-test-password'})

    def data(self, **changes):
        data = {'csrf': self.client.cookies.get('csrf'), 'subject_id': '2',
                'title': 'Исходная тема', 'content': '  мой исходный текст\nс примером <b>кода</b>  ',
                'kind': 'Конспект', 'mode': 'ai'}
        data.update(changes)
        return data

    def prepare(self, **changes):
        with patch('main.ai_prepare', return_value=('Уточнённая тема', 'Обработанный текст')):
            response = self.client.post('/materials', data=self.data(**changes), follow_redirects=False)
        self.assertEqual(response.status_code, 303, response.text)
        return response.headers['location'].split('/')[-1]

    def test_exact_original_and_processed_are_both_visible_before_publication(self):
        did = self.prepare()
        response = self.client.get('/materials/drafts/' + did)
        original = html.unescape(re.search(r'class="preview original-text">(.*?)</div>', response.text, re.S).group(1))
        processed = html.unescape(re.search(r'class="preview processed-text">(.*?)</div>', response.text, re.S).group(1))
        self.assertEqual(original, self.data()['content'])
        self.assertEqual(processed, 'Обработанный текст')
        self.assertIn('Исходная тема', response.text)
        self.assertIn('Уточнённая тема', response.text)
        self.assertNotIn('<b>кода</b>', response.text)
        with main.db() as c:
            self.assertEqual(c.execute('SELECT COUNT(*) FROM materials').fetchone()[0], 50)

    def test_published_topic_does_not_change_parent_and_cannot_publish_twice(self):
        with main.db() as c:
            parents = [tuple(r) for r in c.execute('SELECT * FROM subjects ORDER BY id')]
        did = self.prepare()
        path = '/materials/drafts/' + did + '/publish'
        response = self.client.post(path, data={'csrf': self.client.cookies.get('csrf')})
        self.assertEqual(response.status_code, 200)
        with main.db() as c:
            self.assertEqual([tuple(r) for r in c.execute('SELECT * FROM subjects ORDER BY id')], parents)
            row = c.execute('SELECT * FROM materials ORDER BY id DESC').fetchone()
            self.assertEqual((row['title'], row['content'], row['subject_id']),
                             ('Уточнённая тема', 'Обработанный текст', 2))
        self.assertEqual(self.client.post(path, data={'csrf': self.client.cookies.get('csrf')}).status_code, 409)

    def test_original_can_be_published_instead_of_ai_result(self):
        did = self.prepare()
        self.client.post('/materials/drafts/' + did + '/publish',
                         data={'csrf': self.client.cookies.get('csrf'), 'choice': 'original'})
        with main.db() as c:
            row = c.execute('SELECT title,content FROM materials ORDER BY id DESC').fetchone()
            self.assertEqual(tuple(row), (self.data()['title'], self.data()['content']))

    def test_ai_failure_keeps_input_and_file_for_retry_and_edit(self):
        with patch('main.ai_prepare', side_effect=ValueError('Модель временно недоступна')):
            response = self.client.post('/materials', data=self.data(),
                                        files={'file': ('notes.txt', b'preserved bytes', 'text/plain')})
        self.assertEqual(response.status_code, 503)
        self.assertIn('мой исходный текст', response.text)
        did = re.search(r'name="draft_id" value="([^"]+)"', response.text).group(1)
        self.assertEqual(self.client.post('/materials/drafts/' + did + '/publish',
                         data={'csrf': self.client.cookies.get('csrf')}).status_code, 409)
        response = self.client.post('/materials', data=self.data(mode='preview', draft_id=did), follow_redirects=False)
        new_id = response.headers['location'].split('/')[-1]
        self.assertNotEqual(did, new_id)
        self.assertEqual(self.client.get('/materials/drafts/' + did).status_code, 409)
        self.assertIn('notes.txt', self.client.get('/materials/drafts/' + new_id + '/edit').text)
        published = self.client.post('/materials/drafts/' + new_id + '/publish',
                                    data={'csrf': self.client.cookies.get('csrf')}, follow_redirects=False)
        location = published.headers['location'].split('?')[0]
        self.assertEqual(self.client.get(location + '/download').content, b'preserved bytes')

    def test_other_user_cannot_read_edit_publish_or_discard_draft(self):
        did = self.prepare()
        other = TestClient(main.app)
        self.register(other, 'other@example.org')
        for suffix in ['', '/edit']:
            self.assertEqual(other.get('/materials/drafts/' + did + suffix).status_code, 409)
        for suffix in ['/publish', '/discard']:
            self.assertEqual(other.post('/materials/drafts/' + did + suffix,
                             data={'csrf': other.cookies.get('csrf')}).status_code, 409)
        self.assertEqual(self.client.get('/materials/drafts/' + did).status_code, 200)

    def test_discard_deletes_attachment_and_expired_draft_cannot_publish(self):
        response = self.client.post('/materials', data=self.data(mode='preview'),
                                    files={'file': ('cancel.txt', b'temp', 'text/plain')}, follow_redirects=False)
        did = response.headers['location'].split('/')[-1]
        self.assertEqual(len(list((self.data_dir / 'uploads').iterdir())), 1)
        self.client.post('/materials/drafts/' + did + '/discard',
                         data={'csrf': self.client.cookies.get('csrf')})
        self.assertEqual(list((self.data_dir / 'uploads').iterdir()), [])
        did = self.prepare()
        with main.db() as c:
            c.execute('UPDATE material_drafts SET created=? WHERE id=?', (int(time.time()) - 90000, did))
        self.assertEqual(self.client.post('/materials/drafts/' + did + '/publish',
                         data={'csrf': self.client.cookies.get('csrf')}).status_code, 409)


if __name__ == '__main__':
    unittest.main()
