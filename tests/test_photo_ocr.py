import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from fastapi.testclient import TestClient

import main
from photo_ocr import recognize


class PhotoTest(unittest.TestCase):
    def setUp(self):
        path = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(main,'DB',Path(path)/'library.sqlite3'))
        self.enterContext(patch.object(main,'DATA',Path(path)))
        main.init_db()
        self.client = TestClient(main.app)
        self.client.get('/register')
        self.client.post('/register',data={'csrf':self.client.cookies['csrf'],'email':'ocr@example.org',
                                           'name':'Автор','password':'valid-test-password'})
        self.data = dict(csrf=self.client.cookies['csrf'],mode='ocr',subject_id='6',kind='Конспект',
                         content='Начало',title='',writing='hand')

    def test_ocr_to_private_editable_draft(self):
        with patch('photo_ocr.recognize',return_value='Матрица') as reader:
            result = self.client.post('/materials',data=self.data,files={'photo':('copy.jpg',b'sample')})
            reader.assert_called_once_with(b'sample',True)
        self.assertIn('Начало\n\nМатрица',result.text)
        self.assertIn('Экспериментально',result.text)
        with main.db() as c:
            draft = c.execute('SELECT * FROM material_drafts').fetchone()
            self.assertIsNone(draft['file_path'])
            self.assertEqual(c.execute('SELECT count(*) FROM materials').fetchone()[0],50)
        forbidden = self.client.post('/materials/drafts/'+draft['id']+'/publish',data=self.data)
        self.assertEqual(forbidden.status_code,409)
        self.data.update(mode='publish',title='Тема',content='Проверенный текст',draft_id=draft['id'])
        response = self.client.post('/materials',data=self.data)
        self.assertIn('Проверенный текст',response.text)
        self.assertNotIn('/download',response.text)

    def test_invalid_photo_retains_attachment(self):
        result = self.client.post('/materials',data=self.data,files={
            'photo':('photo.jpg',b'not an image'),'file':('notes.txt',b'notes')})
        self.assertEqual(result.status_code,400)
        self.assertIn('Начало',result.text)
        self.assertIn('notes.txt',result.text)
        self.assertEqual(len(list((main.DATA/'uploads').iterdir())),1)
        self.data['draft_id'] = re.search('name="draft_id" value="([^"]+)"',result.text)[1]
        with patch('photo_ocr.recognize',return_value='Тест'):
            result = self.client.post('/materials',data=self.data,files={'photo':('photo.jpg',b'test')})
        self.assertIn('notes.txt',result.text)
        self.assertIn('Начало\n\nТест',result.text)

    def test_image_pipeline(self):
        blank = io.BytesIO()
        Image.new('RGB',(500,250),'white').save(blank,format='PNG')
        with self.assertRaises(ValueError):
            recognize(blank.getvalue())
        image = Path(__file__).with_name('ocr_sample.png').read_bytes()
        self.assertIn('Матрица',recognize(image))

    def test_separate_handwriting_weights(self):
        import photo_ocr
        import numpy as np
        a,base=photo_ocr.weights()
        b,hand=photo_ocr.weights(True)
        self.assertEqual(a,b)
        self.assertFalse(np.array_equal(base[0][0],hand[0][0]))
        self.assertIn('Матрица',recognize(Path(__file__).with_name('ocr_sample.png').read_bytes(),True))
        self.assertIn('beta-ocr',self.client.get('/materials/new').text)

    def test_symbol_model(self):
        import json
        import numpy as np
        model=json.loads((main.ROOT/'static/math-weights.json').read_text())
        width=401
        for w,b in model['layers']:
            self.assertEqual(np.shape(w),(len(b),width))
            self.assertTrue(np.isfinite(w).all())
            width=len(b)
        self.assertEqual(width,len(model['labels']))

    def test_notebook_recognizer_and_operator_templates(self):
        import json
        import photo_ocr
        import numpy as np
        a,base=photo_ocr.weights(True)
        b,trained=photo_ocr.weights('notebook')
        self.assertEqual(a,b)
        self.assertFalse(np.array_equal(base[0][0],trained[0][0]))
        self.assertGreater(len(photo_ocr.lexicon()[0]),8000)
        templates=json.loads((main.ROOT/'static/operators.json').read_text())
        for op in '∑∏∞iknp':
            self.assertEqual(np.shape(templates[op]),(6,401))
        self.assertIn('Матрица', photo_ocr.recognize(Path(__file__).with_name('ocr_sample.png').read_bytes(),True))

    def test_separated_letters_in_existing_handwriting_mode(self):
        from PIL import ImageDraw
        img=Image.new('L',(445,114),255)
        pen=ImageDraw.Draw(img)
        for start in [15,249]:
            pen.line([(start+2,20),(start+2,90)],0,5)
            pen.line([(start+2,53),(start+44,52)],0,5)
            pen.line([(start+44,20),(start+44,91)],0,5)
            pen.ellipse((start+63,20,start+115,91),outline=0,width=5)
            pen.line([(start+128,20),(start+176,20)],0,5)
            pen.line([(start+151,20),(start+151,91)],0,5)
        buf=io.BytesIO()
        img.save(buf,format='PNG')
        with patch('block_letters.classify',side_effect=AssertionError):
            recognize(Path(__file__).with_name('ocr_sample.png').read_bytes(),False)
        result=self.client.post('/materials',data=self.data,files={'photo':('copy.png',buf.getvalue())})
        self.assertIn('Начало\n\nНот нот',result.text)
        self.assertEqual(result.text.count('name="writing"'),2)

    def test_skip_connected_word(self):
        import numpy as np
        from block_letters import recognize_line
        ink=Image.new('L',(220,50),255)
        self.assertIsNone(recognize_line(ink,0,np.asarray(ink)>68))
