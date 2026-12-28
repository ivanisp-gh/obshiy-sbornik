"""Offline segmentation and inference for Russian word photos."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import threading
import re
import json

import numpy as np
from PIL import Image, ImageFilter, ImageOps

_LOCK = threading.BoundedSemaphore(1)
MAX_PIXELS = 26_000_000


@lru_cache(maxsize=3)
def weights(hand=False):
    try:
        with np.load(Path(__file__).with_name('notebook.npz' if hand=='notebook' else 'hand_model.npz' if hand else 'ocr_model.npz'), allow_pickle=False) as data:
            alphabet = str(data['abc'])
            layers = []
            for index in (0,3,6,9):
                filters = data[f'w{index}'].astype(np.float32)
                layers.append((filters.reshape(len(filters),-1), data[f'b{index}']))
            return alphabet, layers
    except (OSError,ValueError,KeyError) as exc:
        raise ValueError('Не удалось открыть модель распознавания. Восстановите файл из архива.') from exc


def logits(crop, scale, hand):
    alphabet, layers = weights(hand)
    width = max(4, min(600, round(crop.width * 20 * scale / crop.height)))
    scaled = crop.resize((width,20),Image.Resampling.BILINEAR)
    x = np.pad(np.asarray(scaled,dtype=np.float32)/255, ((2,2),(4,20)))
    for index,(filters,bias) in enumerate(layers):
        if index < 3:
            windows = np.lib.stride_tricks.sliding_window_view(np.pad(x,((0,0),(2,2))),5,axis=1)
            stride = 2 if index == 0 else 1
            x = windows[:,::stride,:].transpose(0,2,1).reshape(filters.shape[1],-1)
        x = np.einsum('ij,jk->ik',filters,x) + bias[:,None]
        if index < 3:
            np.maximum(x,0,out=x)
    return alphabet,x

def decode(crop, scale=1.0, hand=False):
    alphabet,x=logits(crop,scale,hand)
    # CTC removes adjacent repeats before removing the blank symbol.
    ids = x.argmax(axis=0)
    positions = np.flatnonzero((ids != 0) & np.r_[True, ids[1:] != ids[:-1]])
    if not len(positions):
        return '',0.
    probs = np.exp(x[:,positions]-x[:,positions].max(axis=0))
    confidence = (1/probs.sum(axis=0)).mean()
    return ''.join(alphabet[ids[p]] for p in positions),float(confidence)


@lru_cache(maxsize=1)
def vocabulary():
    root = Path(__file__).parent
    lessons = json.loads((root/'lessons.json').read_text(encoding='utf-8'))
    text = ' '.join(x['title']+' '+x['content'] for x in lessons)
    return set(re.findall('[а-яё]{3,}',text.lower()))


@lru_cache(maxsize=1)
def lexicon():
    words=set(Path(__file__).with_name('notebook_words.txt').read_text(encoding='utf8').split()) | vocabulary()
    return words,{word[:i] for word in words for i in range(1,len(word)+1)}


def script_word(crop):
    """CTC prefix beam with a soft bonus for common words and prefixes."""
    abc,x=logits(crop,1.,'notebook')
    words,prefixes=lexicon()
    posterior=np.exp(x-x.max(axis=0))
    posterior/=posterior.sum(axis=0)
    beam={'':(1.,0.)}
    def rank(pair):
        word,(gap,end)=pair
        return (gap+end)*(4 if word in prefixes else 1)
    for probs in posterior.T:
        blank=float(probs[0])
        if blank>.995:
            beam={w:(g+e,0.) for w,(g,e) in beam.items()}
            continue
        options=[(abc[j],float(probs[j])) for j in np.argsort(probs)[-7:] if j and probs[j]>.002]
        updated={}
        for word,(gap,end) in beam.items():
            total=gap+end
            updated.setdefault(word,[0.,0.])[0]+=total*blank
            for ch,p in options:
                same=word.endswith(ch)
                if same:
                    updated[word][1]+=end*p
                updated.setdefault(word+ch,[0.,0.])[1]+=(gap if same else total)*p
        beam=dict(sorted(updated.items(),key=rank,reverse=True)[:12])
    def final(pair):
        word,(gap,end)=pair
        return (gap+end)*(9 if word.strip('.,!?') in words else 1) if word else 0
    winner=max(beam.items(),key=final)
    return winner[0],final(winner)/(sum(map(final,beam.items())) or 1)


def read_word(crop, hand=False):
    # Compare predictions at nearby widths to tolerate variable letter spacing.
    word, confidence = decode(crop,hand=hand)
    if hand:
        # Cursive writing and separate letters have different visual statistics.
        # Retain sharp, high-confidence print readings, including digits.
        vocab = vocabulary()
        guesses = [(word,confidence),decode(crop)]
        if word and word==guesses[1][0] and confidence>.91 and (len(word)>=3 or word.isnumeric()):
            return word, confidence
        for model in (True,False):
            guesses.extend(decode(crop,w,model) for w in (.91,1.10))
        def rank(pair):
            text,prob = pair
            if not text:
                return -1
            mixed = bool(re.search('[0-9]',text) and re.search('[а-яё]',text))
            return (prob + .07*sum(t==text for t,_ in guesses)
                    + .28*(text.strip('.,!?') in vocab) - .22*mixed)
        previous=max(guesses,key=rank)
        text,prob=previous
        if text and (text.isnumeric() or (prob>.89 and len(text)>=3 and sum(w==text for w,_ in guesses)>=3)):
            return previous
        if prob>.86 and text in vocab and len(text)>=3:
            return previous
        candidate,certainty=script_word(crop)
        if not candidate:
            return previous
        return candidate,certainty
    if confidence > .975 and word:
        return word, confidence
    guesses = [(word, confidence), decode(crop,.92,hand), decode(crop,1.08,hand)]
    def score(guess):
        text, probability = guess
        agreement = sum(other==text for other,_ in guesses)
        return probability + .09*agreement if text else 0
    return max(guesses,key=score)


def ranges(mask, gap):
    indices = np.flatnonzero(mask)
    if len(indices):
        for run in np.split(indices,np.flatnonzero(np.diff(indices)>gap)+1):
            yield int(run[0]),int(run[-1])+1


def prepare(binary):
    try:
        with Image.open(BytesIO(binary),formats=('JPEG','PNG')) as source:
            if source.width*source.height > MAX_PIXELS or min(source.size)<20:
                raise ValueError('Выберите фото размером от 20 пикселей по каждой стороне до 26 Мп.')
            source.thumbnail((2400,2800))
            upright = ImageOps.exif_transpose(source)
            if upright.has_transparency_data:
                rgba = upright.convert('RGBA')
                gray = Image.new('L',rgba.size,255)
                gray.paste(rgba.convert('L'),mask=rgba.getchannel('A'))
            else:
                gray = upright.convert('L')
    except (OSError,Image.DecompressionBombError,SyntaxError) as exc:
        raise ValueError('Не удалось открыть фото. Загрузите исправное изображение JPG или PNG.') from exc
    original = np.asarray(gray,dtype=np.int16)
    if np.median(original)<100:
        gray = ImageOps.invert(gray)
        original = 255-original
    # Subtract a local background to compensate for shadows on the paper.
    background = np.asarray(gray.filter(ImageFilter.BoxBlur(max(10,min(gray.size)//35))),dtype=np.int16)
    ink = np.maximum(0,background-original)
    peak = max(45,float(np.percentile(ink,99.7)))
    pixels = np.clip((ink-10)*255./peak,0,255).astype('uint8')
    pixels[pixels<32]=0
    return Image.fromarray(pixels)


def deskew(image):
    small = image.copy()
    small.thumbnail((760,900))
    def score(angle):
        sums = np.asarray(small.rotate(angle)).sum(axis=1,dtype=float)
        return float(sums@sums)
    best = max(range(-7,8),key=score)
    if best and score(best)>score(0)*1.06:
        return image.rotate(best,Image.Resampling.BILINEAR,expand=True)
    return image


def read_page(binary, handwriting=False):
    image = deskew(prepare(binary))
    mask = np.asarray(image)>68
    mask[mask.mean(axis=1)>.72] = False
    output = []
    count = 0
    for top,bottom in ranges(mask.sum(axis=1)>=max(2,image.width//600),3):
        height = bottom-top
        if height<8:
            continue
        band = mask[top:bottom]
        words = []
        gap = max(3,round(height*.30))
        if handwriting:
            from block_letters import recognize_line
            printed=recognize_line(image,top,band,decode,lexicon()[0])
            if printed:
                count+=len(printed.split())
                if count>500:
                    raise ValueError('Обрежьте снимок до одного блока текста.')
                output.append(printed)
                continue
            # Spacing varies by hand. Estimate letter gaps separately for each line.
            spaces = [end-start for start,end in ranges(~band.any(axis=0),1)
                      if start and end<band.shape[1]]
            broad = max(spaces, default=0) >= height*.26
            gap = max(3,round(height*(.21 if broad else .13)))
        for left,right in ranges(band.any(axis=0),gap):
            rows = np.flatnonzero(band[:,left:right].any(axis=1))
            if right-left<3 or len(rows)<height*.36:
                continue
            count += 1
            if count>500:
                raise ValueError('Слишком много фрагментов. Обрежьте снимок до одного блока текста.')
            crop = image.crop((left,top+int(rows[0]),right,top+int(rows[-1])+1))
            word, confidence = read_word(crop,handwriting)
            if handwriting and len(word)>3 and word.startswith('3') and word[1:].isalpha():
                word='з'+word[1:]
            if word and (confidence>.42 or handwriting):
                words.append(word)
        if words:
            line = ' '.join(words)
            output.append(line[:1].upper()+line[1:])
    if not output:
        raise ValueError('Не получилось прочитать текст. Попробуйте снять ближе при хорошем освещении.')
    return '\n'.join(output)


def recognize(binary, handwriting=False):
    if not _LOCK.acquire(blocking=False):
        raise ValueError('Обрабатывается другая фотография. Повторите через несколько секунд.')
    try:
        return read_page(binary,handwriting)
    finally:
        _LOCK.release()
