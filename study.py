"""Small offline study aids. Extractive summaries and cloze questions."""
import re
from collections import Counter

from math import sqrt

STOP=set('когда если который которая которые можно нужно этой этом этот будет быть между после есть только можно также чтобы через просто затем либо поэтому своего другой очень где для как это что при или его так они все над под без вам нам уже него'.split())

def plain(text):
    return re.sub(r'\[/?(?:yellow|blue|pink|mint|box|embed:[^\]]*)\]|\$\$.*?\$\$|\\\(.*?\\\)', ' ',text,flags=re.S)

def words(text):
    return re.findall('[а-яa-z0-9]+',text.casefold().replace('ё','е'))

def matches(query,text):
    text=plain(text).casefold()
    if query.casefold() in text:
        return True
    keys=words(query)
    if not keys or len(keys)>12:
        return False
    vocab=set(words(text))
    return all(k in vocab or (4<=len(k)<=40 and any(near(k,w) for w in vocab)) for k in keys)

def vector(text):
    return Counter(w[:6] for w in words(plain(text)) if len(w)>2 and w not in STOP)

def similarity(a,b):
    return sum(a[k]*b[k] for k in a.keys() & b.keys()) / (sqrt(sum(v*v for v in a.values())*sum(v*v for v in b.values())) or 1)

def classify(c,text):
    query=vector(text)
    scores=[]
    for sid,name in c.execute('SELECT id,title FROM subjects'):
        features=vector(name)
        for t,body in c.execute('SELECT title,content FROM materials WHERE subject_id=? AND deleted IS NULL',(sid,)):
            features.update(vector((t+' ')*5+body[:8000]))
        scores.append((similarity(query,features),sid,name))
    score,sid,name=max(scores,default=(0,None,''))
    return {'id':sid if score else None,'name':name if score else ''}

def analyze(text):
    clean=plain(text)
    freq=Counter(w for w in words(clean) if len(w)>3 and w not in STOP and not w.isnumeric())
    terms=list(dict(freq.most_common(7)))
    lines=[s.strip() for s in re.split(r'(?<=[.!?])\s+|\n',clean) if 25<len(s.strip())<=400]
    def rank(i):
        ws=words(lines[i])
        return sum(freq[x] for x in set(ws))/sqrt(len(ws)+1)
    summary=[lines[i] for i in sorted(sorted(range(len(lines)),key=rank,reverse=True)[:3])]
    quiz=[]
    for line in summary:
        for term in terms:
            gap=re.sub(r'\b'+term+r'\b','____',line,flags=re.I)
            if gap!=line:
                quiz.append((gap,term))
                break
    return terms,summary,quiz

def near(x,y):
    if len(x)>len(y):
        x,y=y,x
    if len(y)-len(x)>1:
        return False
    for i,(l,r) in enumerate(zip(x,y)):
        if l!=r:
            if len(x)!=len(y):
                return x[i:]==y[i+1:]
            return x[i+1:]==y[i+1:] or (x[i:i+2]==y[i:i+2][::-1] and x[i+2:]==y[i+2:])
    return True
