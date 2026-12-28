"""Train on ai-forever/school_notebooks_RU (MIT), using its official split.
Usage: python train_notebooks.py images.zip annotations_train.json
The image archive and annotations are not included in the release.
"""
import io,json,sys,zipfile,re
from collections import defaultdict, Counter
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFilter,ImageOps

def crops(archive,annotations):
    data=json.loads(Path(annotations).read_bytes())
    files={x['id']:x for x in data['images']}
    grouped=defaultdict(list)
    frequencies=Counter()
    for item in data['annotations']:
        if item['category_id']!=0:continue
        word=str(item['attributes'].get('translation','')).strip().lower()
        token=str(item['attributes'].get('translation','')).strip(' ,.!?:;—-').lower()
        if re.fullmatch('[а-яё]{2,14}',token):
            frequencies[token]+=1
        if not re.fullmatch('[а-яё]{2,12}[.,!?]?',word):continue
        grouped[files[item['image_id']]['file_name']].append((item['segmentation'][0],word))
    if Path(annotations).name=='annotations_train.json':
        Path('notebook_words.txt').write_text(' '.join(sorted(w for w,n in frequencies.items() if n>=4)),encoding='utf8')
    del data
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            if entry.header_offset+entry.compress_size+256>162500000:break
            name=entry.filename.removeprefix('images/')
            if name not in grouped:continue
            image=ImageOps.exif_transpose(Image.open(io.BytesIO(z.read(entry)))).convert('L')
            for pts,word in grouped[name]:
                xs,ys=pts[::2],pts[1::2]
                l,t,r,b=map(round,(min(xs),min(ys),max(xs),max(ys)))
                if not (12<=b-t<=320 and 15<r-l<1400 and .3<(r-l)/(b-t)<10):continue
                crop=image.crop((l,t,r,b))
                mask=Image.new('L',crop.size)
                ImageDraw.Draw(mask).polygon([(x-l,y-t) for x,y in zip(xs,ys)],fill=255)
                gray=np.asarray(crop,dtype='float32')
                bg=np.asarray(crop.filter(ImageFilter.BoxBlur(max(6,(b-t)//4))))
                ink=np.maximum(0,(bg-gray-10)*(np.asarray(mask)>0))
                peak=np.percentile(ink,99)
                if peak<28:continue
                pix=np.clip(ink*255/peak,0,255).astype('uint8')
                pix[pix<45]=0
                glyph=Image.fromarray(pix)
                box=glyph.point(lambda x:255 if x>100 else 0).getbbox()
                if not box:continue
                yield name,word,glyph.crop(box)

def train(archive,annotations,epochs=9):
    import torch
    from torch import nn
    torch.set_num_threads(2);torch.manual_seed(47)
    weights=np.load('hand_model.npz')
    ABC=str(weights['abc'])
    data=[];labels=[];lengths=[];pages=set()
    for name,word,crop in crops(archive,annotations):
        pages.add(name)
        w=max(6,min(144,round(crop.width*20/crop.height)))
        sample=Image.new('L',(156,24))
        sample.paste(crop.resize((w,20),Image.Resampling.BILINEAR),(4,2))
        data.append(np.asarray(sample));labels.append([ABC.index(c) for c in word]+[0]*(14-len(word)));lengths.append(len(word))
    print('pages',len(pages),'words',len(data),flush=True)
    x=torch.tensor(np.stack(data));y=torch.tensor(labels);n=torch.tensor(lengths)
    layers=[]
    for i in (0,3,6,9):
        w=torch.from_numpy(weights['w'+str(i)].astype('float32'))
        layer=nn.Conv1d(w.shape[1],w.shape[0],w.shape[2],stride=2 if i==0 else 1,padding=2 if i!=9 else 0)
        layer.weight.data.copy_(w);layer.bias.data.copy_(torch.from_numpy(weights['b'+str(i)]))
        layers.append(layer)
        if i!=9:layers.append(nn.ReLU())
    net=nn.Sequential(*layers)
    opt=torch.optim.AdamW(net.parameters(),lr=.00065)
    for epoch in range(epochs):
        loss_sum=0
        if epoch==6:opt.param_groups[0]['lr']=.00025
        for ids in torch.randperm(len(x)).split(96):
            batch=x[ids].float()/255
            scores=net(batch*torch.empty(len(ids),1,1).uniform_(.8,1.15)+torch.randn_like(batch)*.025).permute(2,0,1).log_softmax(2)
            loss=nn.functional.ctc_loss(scores,y[ids],torch.full_like(n[ids],scores.size(0)),n[ids])
            opt.zero_grad();loss.backward();nn.utils.clip_grad_norm_(net.parameters(),5);opt.step()
            loss_sum+=loss.item()
        params={'abc':ABC}
        for layer,i in zip(layers[::2],(0,3,6,9)):
            params['w'+str(i)]=layer.weight.detach().numpy().astype('float16')
            params['b'+str(i)]=layer.bias.detach().numpy()
        np.savez_compressed('notebook.tmp.npz',**params)
        Path('notebook.tmp.npz').replace('notebook.npz')
        print(epoch+1,loss_sum,flush=True)
if __name__=='__main__':train(*sys.argv[1:])
