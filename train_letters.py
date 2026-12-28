"""Train on CoMNIST by Gregory Vial (CC BY-SA 4.0). Run with Cyrillic.zip."""
import hashlib
import io
import sys
import zipfile
import numpy as np
from PIL import Image
from block_letters import ABC,normalize,features

def dataset(path):
    seen=set()
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if not name.endswith('.png'):continue
            label=name.split('/')[-2]
            if label not in ABC:continue
            with Image.open(io.BytesIO(archive.read(name))) as image:
                ink=image.convert('RGBA').getchannel('A')
                if not ink.getbbox():continue
                key=hashlib.sha256(ink.tobytes()).digest()
                if key in seen:continue
                seen.add(key)
                yield name,label,ink

def split(path):
    # Reserve 15% separately for each letter, using deterministic filename order.
    groups={ch:[] for ch in ABC}
    for item in dataset(path):
        groups[item[1]].append(item)
    training=[]; testing=[]
    for group in groups.values():
        pivot=int(len(group)*.85)
        training.extend(group[:pivot]); testing.extend(group[pivot:])
    return training, testing

def train(path):
    import torch
    from torch import nn
    torch.set_num_threads(2);torch.manual_seed(319)
    trainrows,testrows=split(path)
    print('Train/test',len(trainrows),len(testrows),flush=True)
    def batches(rows):
        data=np.stack([normalize(img) for _,_,img in rows])
        x=np.concatenate([features(a) for a in np.array_split(data,32)])
        return torch.from_numpy(x),torch.tensor([ABC.index(row[1]) for row in rows])
    x,y=batches(trainrows); xt,yt=batches(testrows)
    del trainrows,testrows
    net=nn.Sequential(nn.Linear(x.shape[1],192),nn.ReLU(),nn.Dropout(.18),
                      nn.Linear(192,96),nn.ReLU(),nn.Dropout(.12),nn.Linear(96,len(ABC)))
    opt=torch.optim.AdamW(net.parameters(),lr=.003)
    for epoch in range(24):
        if epoch in (14,20):opt.param_groups[0]['lr']*=.35
        net.train()
        for ids in torch.randperm(len(x)).split(256):
            output=net(x[ids]+torch.randn_like(x[ids])*.025)
            loss=nn.functional.cross_entropy(output,y[ids])
            opt.zero_grad();loss.backward();opt.step()
        if epoch%4==3:print('epoch',epoch+1,flush=True)
    params={'abc':ABC}
    for i,layer in enumerate([net[0],net[3],net[6]]):
        params['w'+str(i)]=layer.weight.detach().numpy().astype('float16')
        params['b'+str(i)]=layer.bias.detach().numpy()
    np.savez_compressed('letters.npz',**params)
    net.eval()
    print('correct',int((net(xt).argmax(1)==yt).sum()),len(yt),flush=True)

if __name__=='__main__':train(sys.argv[1])
