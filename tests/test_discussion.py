import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import main


class DiscussionTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main, 'DB', Path(folder) / 'library.db'))
        main.init_db()
        self.a, self.b = TestClient(main.app), TestClient(main.app)
        for name, client in [('author',self.a),('reader',self.b)]:
            client.get('/register')
            client.post('/register',data={'csrf':client.cookies['csrf'], 'name':name,
                        'email':name+'@example.com','password':'valid-password'})

    def act(self, client, action, mid=1, **fields):
        return client.post(f'/materials/{mid}/interact',follow_redirects=False,
                           data={'csrf':client.cookies['csrf'],'action':action,**fields})

    def test_vote_and_sort(self):
        self.assertEqual(self.a.post('/materials/1/interact',data={'action':'like'}).status_code,403)
        for action in ['dislike','like','like']:
            self.assertEqual(self.act(self.a,action).status_code,303)
        with main.db() as c:
            self.assertEqual(c.execute('SELECT sum(value) FROM votes').fetchone()[0],1)
        for sort,first in [('rating',1),('name',16),('old',1),('new',19),('reverse',19)]:
            text = self.b.get('/subjects/2?sort='+sort).text
            self.assertEqual(re.findall(r'class="material entry" href="/materials/(\d+)"',text)[0],str(first))
        self.act(self.a,'unvote')
        with main.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM votes').fetchone()[0],0)

    def test_demo_scores_are_separate(self):
        main.init_db()
        with main.db() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM votes').fetchone()[0],0)
            self.assertEqual(tuple(c.execute('SELECT count(*),min(points),max(points) FROM demo_scores').fetchone()),(50,2,8))
        self.assertIn('демо +7',self.a.get('/subjects/2?sort=rating').text)
        self.act(self.b,'like',mid=2)
        text=self.a.get('/subjects/2?sort=votes').text
        self.assertNotIn('демо +',text)
        self.assertEqual(re.findall(r'class="material entry" href="/materials/(\d+)"',text)[0],'2')
        with patch.object(main,'DEMO_SCORES',False):
            self.assertNotIn('демо +',self.a.get('/subjects/2?sort=rating').text)
            self.assertNotIn('демобаллы',self.a.get('/materials/2').text)

    def test_private_lists(self):
        self.act(self.a,'save')
        for mid in [1,2,1]:
            self.a.get('/materials/'+str(mid))
        for view in ['history','saved']:
            url = '/?view='+view
            self.assertNotIn('href="/materials/1"',self.b.get(url).text)
            self.assertEqual(self.a.get(url).text.count('href="/materials/1"'),1)
        self.a.post('/history/clear',data={'csrf':self.a.cookies['csrf']})
        self.assertNotIn('href="/materials/1"',self.a.get('/?view=history').text)
        self.assertIn('href="/materials/1"',self.a.get('/?view=saved').text)
        self.act(self.a,'unsave')
        self.assertNotIn('href="/materials/1"',self.a.get('/?view=saved').text)

    def test_comments_and_moderation(self):
        for _ in range(2):
            self.act(self.a,'comment',body='<script>alert()</script>',nonce='a'*32)
        self.assertEqual(self.b.get('/materials/1').text.count('&lt;script&gt;'),1)
        self.assertEqual(self.act(self.b,'remove',comment_id=1).status_code,403)
        with main.db() as c:
            c.execute("UPDATE users SET role='moderator' WHERE id=2")
        self.assertEqual(self.act(self.b,'remove',comment_id=1).status_code,303)
        self.act(self.a,'save')
        self.b.post('/manage/delete/1',data={'csrf':self.b.cookies['csrf']})
        self.assertNotIn('href="/materials/1"',self.a.get('/?view=saved').text)
        self.assertEqual(self.act(self.a,'like').status_code,404)
