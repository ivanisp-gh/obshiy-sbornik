"""Recognition of separately drawn Cyrillic letters within the handwriting mode."""
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image

ABC='АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ'


def normalize(crop):
    box=crop.point(lambda x:255 if x>65 else 0).getbbox()
    if not box:
        return np.zeros((24,24),dtype=np.uint8)
    image=crop.crop(box).resize((20,20),Image.Resampling.BILINEAR)
    return np.pad(np.asarray(image),2)


def features(batch):
    a=batch.astype(np.float32)/255
    a/=np.maximum(a.max((1,2),keepdims=True),.15)
    smooth=(4*a+np.roll(a,1,1)+np.roll(a,-1,1)+np.roll(a,1,2)+np.roll(a,-1,2))/8
    gy,gx=np.gradient(smooth,axis=(1,2))
    # Pool local edge orientations and ink density on a 6 x 6 grid.
    def pool(x):
        return x.reshape(-1,6,4,6,4).mean(axis=(2,4))
    hist=[]
    for angle in np.arange(8)*np.pi/4:
        hist.append(pool(np.maximum(0,gx*np.float32(np.cos(angle))+gy*np.float32(np.sin(angle)))))
    hist=np.stack(hist,axis=-1)
    hist=hist/np.sqrt((hist**2).sum(axis=-1,keepdims=True)+.003)
    density=smooth.reshape(-1,12,2,12,2).mean(axis=(2,4))
    return np.concatenate([hist.reshape(len(a),-1),density.reshape(len(a),-1)],axis=1)


@lru_cache(maxsize=1)
def model():
    with np.load(Path(__file__).with_name('letters.npz'),allow_pickle=False) as data:
        if str(data['abc'])!=ABC:
            raise ValueError('Проверьте версию модели letters.npz.')
        return [(data['w'+str(i)].astype('float32'),data['b'+str(i)]) for i in range(3)]


def classify(crops):
    x=features(np.stack([normalize(c) for c in crops]))
    for i,(w,b) in enumerate(model()):
        x=np.einsum('bi,ji->bj',x,w)+b
        if i<2:x=np.maximum(0,x)
    probs=np.exp((x-x.max(1,keepdims=True))/1.35)
    return probs/probs.sum(1,keepdims=True)


def read_letters(scores,words):
    """Use only alternatives supported by the model, with a small vocabulary bonus."""
    best=scores.argmax(axis=1)
    raw=''.join(ABC[k] for k in best)
    if len(raw)<4 or not words or raw.lower() in words:
        return raw
    choices=[]
    for i,peak in enumerate(best):
        if scores[i,peak]>.93:
            continue
        for k in scores[i].argsort()[-4:]:
            if k==peak or scores[i,k]<scores[i,peak]*.04:
                continue
            candidate=raw[:i]+ABC[k]+raw[i+1:]
            if candidate.lower() in words:
                choices.append((scores[i,k]/scores[i,peak],candidate))
    return max(choices)[1] if choices else raw


def recognize_line(image,top,band,word_reader=None,words_set=None):
    """Return None if the row is not a series of separated Cyrillic glyphs."""
    h,width=band.shape
    if h<12 or width<9:
        return None
    cols=np.flatnonzero(band.any(axis=0))
    if not len(cols):
        return None
    runs=np.split(cols,np.flatnonzero(np.diff(cols)>max(1,round(.025*h)))+1)
    if len(runs)>160:
        return None
    boxes=[]
    for run in runs:
        l,r=int(run[0]),int(run[-1])+1
        rows=np.flatnonzero(band[:,l:r].any(axis=1))
        if not len(rows):continue
        a,b=int(rows[0]),int(rows[-1])+1
        if b-a<h*.15:continue
        if r-l>1.55*h or b-a<h*.44:
            return None
        boxes.append([l,a,r,b])
    # Guard against occasional pen lifts within a connected cursive word.
    if len(boxes)>1 and np.median([v[0]-u[2] for u,v in zip(boxes,boxes[1:])])<max(4,h*.10):
        return None
    if not boxes:
        return None
    heights=[b-a for _,a,_,b in boxes]
    height=float(np.median(heights))
    if min(heights)<height*.55:
        return None
    # Merge a separate right stroke of Ы with the preceding soft-sign shape.
    merged=[]
    for l,a,r,b in boxes:
        if merged and r-l<height*.22 and l-merged[-1][2]<height*.23 and r-merged[-1][0]<height*1.25:
            prev=merged[-1]
            prev[1]=min(a,prev[1]);prev[2]=r;prev[3]=max(b,prev[3])
        else:
            merged.append([l,a,r,b])
    boxes=merged
    gaps=[right[0]-left[2] for left,right in zip(boxes,boxes[1:])]
    if gaps and np.median(gaps)>height*.53:
        return None
    if sum(r-l>height*1.25 for l,a,r,b in boxes)>len(boxes)*.25:
        return None
    images=[image.crop((l,top+a,r,top+b)) for l,a,r,b in boxes]
    probs=classify(images)
    conf=probs.max(axis=1)
    if len(images)==1 and (conf[0]<.95 or boxes[0][2]-boxes[0][0]>height*1.12):
        return None
    if conf.mean()<.68 or np.median(conf)<.75:
        return None
    if not gaps:
        return ABC[probs[0].argmax()]
    typical=np.percentile(gaps,35) if len(gaps)>2 else height*.13
    threshold=max(.31*height,min(typical*2.15,height*.55))
    # For well-formed printed words, the original word network is more reliable
    # than a sequence of uppercase glyph predictions (especially for lowercase).
    groups=[0]+[i+1 for i,g in enumerate(gaps) if g>threshold]+[len(boxes)]
    words=[]
    for start,stop in zip(groups,groups[1:]):
        word=read_letters(probs[start:stop],words_set)
        if word_reader and len(word)>=2:
            region=boxes[start:stop]
            crop=image.crop((region[0][0],top+min(q[1] for q in region),
                             region[-1][2],top+max(q[3] for q in region)))
            candidate,confidence=word_reader(crop)
            if confidence>.87 and len(candidate)==len(word) and (candidate.isalpha() or candidate.isdigit()):
                word=candidate
        words.append(word)
    return ' '.join(words).capitalize()
