"""Fit glyph prototypes to jittered handwriting strokes, without external fonts."""
from PIL import Image,ImageDraw
import json,random,math
from pathlib import Path
import numpy as np
rng=random.Random(137)
templates={
 '∑':[[[(50,2),(2,2),(29,30),(2,58),(51,58)]], [[(47,12),(44,3),(3,3),(27,29),(2,58),(47,58),(52,46)]]],
 '∏':[[[(1,3),(59,3)],[(12,2),(12,57)],[(48,2),(48,57)]], [[(5,57),(5,3),(48,3),(48,57)]]],
 '∞':[[[(30+28*math.cos(t/10),24+14*math.sin(t/5)) for t in range(64)]]],
 'n':[[[(4,58),(5,14),(6,39),(10,22),(22,15),(35,18),(38,30),(39,58)]]],
 'i':[[[(11,17),(10,54),(15,56)],[(11,1),(11,4)]]],
 'k':[[[(4,1),(4,57)],[(34,15),(6,36),(32,58)]]],
 'p':[[[(6,2),(6,58)],[(7,14),(16,4),(30,5),(36,15),(34,27),(25,33),(7,31)]]],
 '1':[[[(1,14),(14,2),(14,58)]]],
 'x':[[[(1,8),(41,52)],[(45,8),(2,52)]]],
 '0':[[[(24+19*math.cos(t/10),31+28*math.sin(t/10)) for t in range(64)]]],
 '2':[[[(0,14),(9,2),(25,2),(34,12),(28,29),(1,55),(36,55)]]],
 '3':[[[(0,6),(26,2),(34,12),(26,24),(12,26),(30,27),(36,40),(30,53),(10,57),(0,51)]]],
}
def sample(paths):
    im=Image.new('L',(100,100))
    d=ImageDraw.Draw(im)
    tilt=rng.uniform(-.26,.15)
    width=rng.randint(3,10)
    for path in paths:
        noise=1 if len(path)>10 else 4
        points=[(round(24+x+tilt*y+rng.uniform(-noise,noise)),round(15+y+rng.uniform(-noise,noise))) for x,y in path]
        d.line(points,255,width,joint='curve')
    im=im.crop(im.getbbox())
    return np.r_[np.asarray(im.resize((20,20),Image.Resampling.BILINEAR)).flatten()/255,math.log(im.width/im.height)*3]
def fit(paths):
    x=np.array([sample(rng.choice(paths)) for _ in range(200)])
    centers=x[:6].copy()
    for _ in range(8):
        assignment=np.argmin(((x[:,None]-centers)**2).sum(2),axis=1)
        for k in range(len(centers)):
            if np.any(assignment==k):centers[k]=x[assignment==k].mean(0)
    return centers.round(3).tolist()
if __name__=='__main__':
    Path('static/operators.json').write_text(json.dumps({key:fit(paths) for key,paths in templates.items()},separators=(',',':')))
