"""Rebuild SbornikAI on CPU. No downloaded model or user database."""
import argparse
import json
import random
from collections import Counter
from pathlib import Path
import torch
from torch import nn
from sbornik_ai import BUCKETS, ROOT, WORD, Corrector, grams


def examples(word, rng):
    for i, char in enumerate(word):
        left, right = word[:i], word[i+1:]
        yield left + right
        yield left + char*2 + right
        if right:
            yield left + right[0] + char + right[1:]
        yield left + rng.choice('абвгдежзиклмнопрстуфхцчшщыьэюя') + right


def train(output, extra):
    torch.set_num_threads(2)
    torch.manual_seed(48)
    rng = random.Random(48)
    lessons = json.loads((ROOT/'lessons.json').read_text(encoding='utf8'))
    corpus = ' '.join(x['content']+' '+x['subject']+' '+x['title'] for x in lessons)
    manual = set(WORD.findall((ROOT/'vocabulary.txt').read_text(encoding='utf8')))
    counts = Counter(WORD.findall(corpus.lower()))
    words = sorted(manual | {w for w in counts if counts[w] >= 2})
    keep = sorted(set(counts)-set(words))
    known = set(words+keep)
    variants = [set(examples(w,rng)) - known for w in words]
    frequency = Counter(item for group in variants for item in group)
    train_pairs, test_pairs = [], []
    for idx, group in enumerate(variants):
        unique = sorted(w for w in group if frequency[w]==1 and WORD.fullmatch(w))
        rng.shuffle(unique)
        test_pairs.extend((w,idx) for w in unique[:3])
        train_pairs.extend((w,idx) for w in unique[3:]+[words[idx]]*3)
    if extra:
        held = {w for w,_ in test_pairs}
        for line in extra.read_text(encoding='utf8').splitlines():
            source, target = line.strip().lower().split()
            if source not in held and source not in known and target in words and WORD.fullmatch(source):
                train_pairs.extend([(source,words.index(target))]*6)
    network = nn.Sequential(nn.EmbeddingBag(BUCKETS,64,mode='sum',padding_idx=BUCKETS-1),
                            nn.ReLU(),nn.Linear(64,len(words)))
    nn.init.normal_(network[0].weight, std=0.07)
    network[0].weight.data[-1].zero_()
    optimizer = torch.optim.Adam(network.parameters(),lr=.012)
    features = nn.utils.rnn.pad_sequence([torch.tensor(grams(w)) for w,_ in train_pairs],
                                         batch_first=True,padding_value=BUCKETS-1)
    labels = torch.tensor([idx for _,idx in train_pairs])
    for epoch in range(14):
        for batch in torch.randperm(len(labels)).split(256):
            loss = nn.functional.cross_entropy(network(features[batch]), labels[batch])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
    def rounded(tensor):
        return [round(x,5) for x in tensor.detach().tolist()]
    data = dict(words=words, keep=keep, embedding=[rounded(row) for row in network[0].weight],
                output=[rounded(row) for row in network[2].weight], bias=rounded(network[2].bias))
    encoded = json.dumps(data,ensure_ascii=False)
    tmp = output.with_suffix('.tmp')
    tmp.write_text(encoded,encoding='utf8')
    net = Corrector(tmp)
    results = Counter()
    for typo, idx in test_pairs:
        guess = net.predict(typo)
        results['correct' if guess==words[idx] else 'skipped' if guess==typo else 'wrong'] += 1
    print('words',len(words),'train',len(labels),'test',len(test_pairs),dict(results))
    tmp.replace(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,default=Path('candidate.json'))
    parser.add_argument('--extra',type=Path)
    args = parser.parse_args()
    train(args.output,args.extra)
