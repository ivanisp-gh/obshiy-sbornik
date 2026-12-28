"""Train a small single-symbol MLP. Input: Keras MNIST npz, directory of TTF fonts."""
from pathlib import Path
import random,sys,json
from PIL import Image,ImageFont,ImageDraw
import numpy as np
import torch
from torch import nn

LABELS='0123456789+-=x/y()'
STROKES={
 '+':[[(0,24),(48,24)],[(24,0),(24,48)]],
 '-':[[(0,24),(48,24)]],
 '=':[[(0,10),(48,10)],[(0,34),(48,34)]],
 'x':[[(0,0),(42,48)],[(42,0),(0,48)]],
 '/':[[(28,0),(0,55)]],
 'y':[[(0,0),(18,28),(32,0)],[(32,0),(12,55),(2,55)]],
 '(':[[(24,0),(14,12),(10,26),(14,43),(24,55)]],
 ')':[[(10,0),(20,12),(24,26),(20,43),(10,55)]]}

def features(im):
    x,y,r,b=im.point(lambda i:255 if i>110 else 0).getbbox()
    data=im.crop((x,y,r,b)).resize((20,20),Image.Resampling.BILINEAR)
    return np.r_[np.asarray(data).flatten()/255.,np.log((r-x)/(b-y))*4].astype('float32')

def sample(ch,fonts):
    im=Image.new('L',(100,100))
    d=ImageDraw.Draw(im)
    if ch in STROKES and random.random()<.78:
        width=random.randint(3,10)
        sx=random.uniform(.7,1.3)
        for stroke in STROKES[ch]:
            d.line([(20+int(x*sx)+random.randint(-4,4),20+y+random.randint(-4,4)) for x,y in stroke],fill=255,width=width,joint='curve')
    else:
        d.text((12,8),ch,font=random.choice(fonts),fill=255)
    return im.rotate(random.uniform(-12,12),Image.Resampling.BILINEAR)

def train(path,folder):
    torch.manual_seed(42);random.seed(42);torch.set_num_threads(2)
    fonts=[ImageFont.truetype(str(f),60) for f in sorted(Path(folder).glob('*.ttf'))]
    mnist=np.load(path,allow_pickle=False)
    data=[features(Image.fromarray(arr)) for arr in mnist['x_train'][:32000]]
    labels=mnist['y_train'][:32000].tolist()
    for i,ch in enumerate(LABELS):
        for j in range(500 if i<10 else 2300):
            data.append(features(sample(ch,fonts)))
            labels.append(i)
    print(len(labels),flush=True)
    X=torch.tensor(np.stack(data));y=torch.tensor(labels)
    model=nn.Sequential(nn.Linear(401,128),nn.ReLU(),nn.Dropout(.12),nn.Linear(128,64),nn.ReLU(),nn.Linear(64,len(LABELS)))
    opt=torch.optim.AdamW(model.parameters(),lr=.003)
    for epoch in range(18):
        if epoch==12:opt.param_groups[0]['lr']=.0007
        for ids in torch.randperm(len(X)).split(256):
            scores=model(X[ids]+torch.randn_like(X[ids])*.035)
            loss=nn.functional.cross_entropy(scores,y[ids])
            opt.zero_grad();loss.backward();opt.step()
        print(epoch+1,float(loss.detach()),flush=True)
    model.eval()
    test=torch.tensor(np.stack([features(Image.fromarray(x)) for x in mnist['x_test']]))
    print('MNIST',float((model(test).argmax(1)==torch.tensor(mnist['y_test'])).float().mean()))
    layers=[]
    for layer in (model[0],model[3],model[5]):
        layers.append([np.round(t.detach().numpy().astype(float),5).tolist() for t in (layer.weight,layer.bias)])
    Path('static/math-weights.json').write_text(json.dumps({'labels':LABELS,'layers':layers},separators=(',',':')))

if __name__=='__main__':
    train(*sys.argv[1:])
