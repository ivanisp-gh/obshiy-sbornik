"""Fine tune the packaged CTC network. Training only, requires torch."""
from pathlib import Path
import random
import sys
import numpy as np
from PIL import Image,ImageFont,ImageDraw,ImageFilter
import torch
from torch import nn
from train_ocr import ABC,WIDTH,ROOT,examples

def distort(im,rng):
    im=im.crop(im.getbbox())
    im=im.resize((min(160,max(5,round(im.width*36/im.height))),36))
    pad=Image.new('L',(im.width+20,52))
    pad.paste(im,(10,8))
    slope=rng.uniform(-.24,.24)
    pad=pad.transform(pad.size,Image.Transform.AFFINE,(1,slope,-26*slope,0,1,0),Image.Resampling.BILINEAR)
    pad=pad.rotate(rng.uniform(-4,4),Image.Resampling.BILINEAR)
    if rng.random()<.25:
        pad=pad.filter(ImageFilter.MaxFilter(3))
    im=pad.crop(pad.getbbox())
    w=max(4,min(WIDTH-10,round(im.width*20*rng.uniform(.85,1.15)/im.height)))
    return im.resize((w,20),Image.Resampling.BILINEAR)

def tune(folder,epochs=7,extra=None):
    random.seed(92)
    torch.manual_seed(92)
    torch.set_num_threads(2)
    fonts=[ImageFont.truetype(str(p),50) for p in sorted(Path(folder).glob('*.ttf'))]
    words=[w for w in (ROOT/'vocabulary.txt').read_text().split() if len(w)<=10 and all(c in ABC[1:] for c in w)]
    words+='а и не но в он на при для как что это если из по два три есть от за мы где до его при вот так один без или того под я'.split()*8
    X=[];Y=[];N=[]
    for i in range(4200):
        word=random.choice(words)
        if i%7==0: word=''.join(random.choices(ABC[1:34],k=random.randint(2,7)))
        if i%10==0: word=str(random.randrange(10000))
        if random.random()<.12: word+=random.choice('.,!?')
        canvas=Image.new('L',(850,145))
        ImageDraw.Draw(canvas).text((12,25),word.capitalize() if random.random()<.25 else word,255,font=random.choice(fonts))
        if not canvas.getbbox():continue
        glyph=distort(canvas,random)
        sample=Image.new('L',(WIDTH,24));sample.paste(glyph,(4,2))
        X.append(np.asarray(sample));Y.append([ABC.index(c) for c in word]+[0]*(14-len(word)));N.append(len(word))
    x,y,n=torch.tensor(np.stack(X)),torch.tensor(Y),torch.tensor(N)
    if extra:
        xx,yy,nnn=examples([],[],Path(extra))
        for _ in range(4):
            x=torch.cat([x,xx]);y=torch.cat([y,yy]);n=torch.cat([n,nnn])
    weights=np.load(ROOT/'ocr_model.npz')
    layers=[]
    for i in (0,3,6,9):
        w=torch.from_numpy(weights['w'+str(i)].astype('float32'))
        layer=nn.Conv1d(w.shape[1],w.shape[0],w.shape[2],stride=2 if i==0 else 1,padding=2 if i!=9 else 0)
        layer.weight.data.copy_(w);layer.bias.data.copy_(torch.from_numpy(weights['b'+str(i)]))
        layers.append(layer)
        if i!=9:layers.append(nn.ReLU())
    net=nn.Sequential(*layers)
    opt=torch.optim.AdamW(net.parameters(),lr=.00022)
    print('samples',len(x),flush=True)
    for epoch in range(epochs):
        loss_sum=0
        if epoch==4:opt.param_groups[0]['lr']=.00009
        for ids in torch.randperm(len(x)).split(64):
            batch=x[ids].float()/255
            scores=net(batch*torch.empty(len(ids),1,1).uniform_(.78,1.15)+torch.randn_like(batch)*.02).permute(2,0,1).log_softmax(2)
            loss=nn.functional.ctc_loss(scores,y[ids],torch.full_like(n[ids],scores.size(0)),n[ids])
            opt.zero_grad();loss.backward();opt.step()
            loss_sum+=loss.item()
        params={'abc':ABC}
        for layer,i in zip(layers[::2],(0,3,6,9)):
            params['w'+str(i)]=layer.weight.detach().numpy().astype('float16')
            params['b'+str(i)]=layer.bias.detach().numpy()
        np.savez_compressed('hand_model.npz',**params)
        print(epoch+1,loss_sum,flush=True)

if __name__=='__main__':
    tune(sys.argv[1],extra=sys.argv[2] if len(sys.argv)>2 else None)
