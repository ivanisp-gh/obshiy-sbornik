"""Train a small word recognizer from scratch using local Cyrillic fonts."""
import argparse
import random
from pathlib import Path
import numpy as np
from PIL import Image, ImageFont, ImageDraw, ImageOps
import torch
from torch import nn
from torch.nn import functional as F

ROOT = Path(__file__).parent
ABC = '_абвгдеёжзийклмнопрстуфхцчшщъыьэюя0123456789.,:!?-'
WIDTH = 176


def render(word, font):
    image = Image.new('L',(900,160))
    ImageDraw.Draw(image).text((20,40),word,255,font=font)
    box = image.getbbox()
    if not box:
        raise ValueError(word)
    crop = image.crop(box)
    width = min(WIDTH-10, max(4, round(crop.width*20/crop.height*random.uniform(.9,1.1))))
    canvas = Image.new('L',(WIDTH,24))
    canvas.paste(crop.resize((width,20),Image.Resampling.BILINEAR),(4,2))
    return np.asarray(canvas)


def examples(fonts, words, samples_file=None):
    samples, targets, lengths = [], [], []
    for font in fonts:
        for i in range(1100):
            if i%5 < 3:
                word = random.choice(words)
            elif i%5 == 3:
                word = ''.join(random.choices(ABC[1:34],k=random.randint(2,8)))
            else:
                word = ''.join(random.choices('0123456789',k=random.randint(1,6)))
            if random.random()<.25:
                word += random.choice('.,:!?')
            visible = word.capitalize() if random.random()<.2 else word
            samples.append(render(visible,font))
            targets.append([ABC.index(c) for c in word]+[0]*(14-len(word)))
            lengths.append(len(word))
    if samples_file:
        for record in samples_file.read_text(encoding='utf-8-sig').splitlines():
            if not record.strip():
                continue
            filename, word = record.split('\t')
            word = word.strip().lower()
            if not 1 <= len(word) <= 14 or any(c not in ABC[1:] for c in word):
                raise ValueError(f'Проверьте подпись для {filename}')
            with Image.open(samples_file.parent/filename) as photo:
                ink = ImageOps.invert(ImageOps.autocontrast(photo.convert('L')))
                bounds = ink.point(lambda p: 255 if p>100 else 0).getbbox()
                if not bounds:
                    raise ValueError(f'Пустая фотография: {filename}')
                crop = ink.crop(bounds)
                for scale in (.9,.95,1.,1.05,1.1):
                    width = max(4,min(WIDTH-10,round(crop.width*20*scale/crop.height)))
                    canvas = Image.new('L',(WIDTH,24))
                    canvas.paste(crop.resize((width,20),Image.Resampling.BILINEAR),(4,2))
                    samples.append(np.asarray(canvas))
                    targets.append([ABC.index(c) for c in word]+[0]*(14-len(word)))
                    lengths.append(len(word))
    return torch.tensor(np.stack(samples)),torch.tensor(targets),torch.tensor(lengths)


def train(folder, output, epochs, samples_file=None):
    torch.manual_seed(101)
    torch.set_num_threads(2)
    random.seed(101)
    fonts = [ImageFont.truetype(str(path),46) for path in sorted(folder.glob('*.ttf'))]
    words = sorted({w for w in (ROOT/'vocabulary.txt').read_text(encoding='utf8').split() if len(w)<=11})
    words += 'в я мы они ты и а о к на по что или из он от для как это так есть два где один до не все за при после без чем то три если да у во с его она'.split()*2
    if not fonts:
        raise ValueError('Укажите папку с кириллическими шрифтами TTF.')
    data, labels, sizes = examples(fonts,words,samples_file)
    print('samples:',len(data),flush=True)
    net = nn.Sequential(nn.Conv1d(24,64,5,2,2),nn.BatchNorm1d(64),nn.ReLU(),
                        nn.Conv1d(64,96,5,1,2),nn.BatchNorm1d(96),nn.ReLU(),
                        nn.Conv1d(96,96,5,1,2),nn.BatchNorm1d(96),nn.ReLU(),
                        nn.Conv1d(96,len(ABC),1))
    optimizer = torch.optim.AdamW(net.parameters(),lr=.003)
    for epoch in range(epochs):
        net.train()
        losses = []
        if epoch in (10,18):
            for group in optimizer.param_groups:
                group['lr'] *= .4
        for indices in torch.randperm(len(data)).split(64):
            batch = data[indices].float()/255
            batch = batch * torch.empty(len(indices),1,1).uniform_(.72,1.15)
            batch += torch.randn_like(batch)*.035
            scores = net(batch).permute(2,0,1).log_softmax(2)
            loss = F.ctc_loss(scores,labels[indices],torch.full_like(sizes[indices],scores.size(0)),sizes[indices])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            losses.append(loss.item())
        net.eval()
        params = {'abc':ABC}
        for i in (0,3,6,9):
            conv = net[i] if i==9 else torch.nn.utils.fusion.fuse_conv_bn_eval(net[i],net[i+1])
            params[f'w{i}'] = conv.weight.detach().numpy().astype('float16')
            params[f'b{i}'] = conv.bias.detach().numpy()
        tmp = output.with_suffix('.tmp.npz')
        np.savez_compressed(tmp,**params)
        tmp.replace(output)
        print(epoch+1,round(sum(losses)/len(losses),3),flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',type=Path,default=Path('candidate_ocr.npz'))
    parser.add_argument('--epochs',type=int,default=13)
    parser.add_argument('--samples', type=Path)
    args = parser.parse_args()
    train(args.folder,args.output,args.epochs,args.samples)
