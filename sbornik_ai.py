"""Small closed-vocabulary neural spell checker. Runtime uses only Python."""
import json
import re
from array import array
from functools import lru_cache
from pathlib import Path
from zlib import crc32

ROOT = Path(__file__).resolve().parent
WEIGHTS = ROOT / 'sbornik_weights.json'
BUCKETS = 4096
WORD = re.compile(r'(?<![\w-])[а-яёА-ЯЁ]{5,32}(?![\w-])')


def grams(word):
    padded = '^' + word + '$'
    return [crc32(padded[i:i+n].encode()) % BUCKETS
            for n in (2, 3) for i in range(len(padded)-n+1)]


def keys(word):
    yield word
    for i in range(len(word)):
        yield word[:i] + word[i+1:]


class Corrector:
    def __init__(self, path=WEIGHTS):
        data = json.loads(path.read_text(encoding='utf8'))
        self.words = data['words']
        self.known = set(self.words) | set(data['keep'])
        self.embedding = [array('f', row) for row in data['embedding']]
        self.output = [array('f', row) for row in data['output']]
        self.bias = data['bias']
        self.mean_output = [sum(col)/len(col) for col in zip(*self.output)]
        self.mean_bias = sum(self.bias)/len(self.bias)
        self.index = {}
        for idx, word in enumerate(self.words):
            for key in keys(word):
                self.index.setdefault(key, set()).add(idx)

    @lru_cache(maxsize=2048)
    def predict(self, word):
        if word in self.known:
            return word
        candidates = set()
        for key in keys(word):
            candidates.update(self.index.get(key, ()))
        if not candidates:
            return word
        # Same EmbeddingBag(sum) → ReLU → linear layer as in train_ai.py.
        hidden = [max(0., sum(column)) for column in zip(*(self.embedding[g] for g in grams(word)))]
        # Compare with the mean logit. Raw logits shift with the number of n-grams.
        baseline = self.mean_bias + sum(x*y for x,y in zip(hidden, self.mean_output))
        scores = []
        swaps = set()
        for idx in candidates:
            target = self.words[idx]
            if len(word) == len(target):
                diff = [i for i, (a, b) in enumerate(zip(word, target)) if a != b]
                if len(diff) > 1 and not (len(diff) == 2 and diff[1] == diff[0]+1
                                          and word[diff[0]:diff[1]+1][::-1] == target[diff[0]:diff[1]+1]):
                    continue
                if len(diff) == 2:
                    swaps.add(target)
                if len(diff) == 1 and diff[0] >= len(word)-2:
                    continue
            elif target.startswith(word) or (word.startswith(target) and word[-1]!=word[-2]):
                continue
            score = self.bias[idx] + sum(x*y for x, y in zip(hidden, self.output[idx]))
            scores.append((score, target))
        # A swapped pair adjacent to an ending can also look like a lost vowel.
        # Avoid inferring a different grammatical form in that ambiguous case.
        if swaps:
            scores = [item for item in scores if item[1] in swaps]
        scores.sort(reverse=True)
        if not scores or scores[0][0] - baseline < 1.65 * len(word) or (len(scores)>1 and scores[0][0]-scores[1][0]<2):
            return word
        return scores[0][1]

    def substitute(self, match):
        raw = match.group()
        if not (raw.islower() or raw.istitle()):
            return raw
        result = self.predict(raw.lower())
        return result.capitalize() if raw.istitle() else result


@lru_cache(maxsize=1)
def model():
    try:
        return Corrector()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ValueError('Не удалось загрузить SbornikAI. Проверьте файл sbornik_weights.json.') from exc


# Lines containing code, equations, URLs, markup or indentation are left intact.
TECH = re.compile(r'[=<>+*/\\{}\[\]$@_\x60^≤≥∑→]|^\s|\w+\(|\b(?:def|import|return|class|print|from|for|while|if)\b')
REPEAT = re.compile(r'\b([А-ЯЁа-яё]{3,})\b(?: +\1\b)+', re.I)


def edit(text, title=False):
    net = model()
    result = []
    fence = None
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip('\r\n')
        marker = next((token for token in ('```','~~~','$$') if line.strip().startswith(token)), None)
        if fence or marker:
            result.append(raw)
            if marker == fence:
                fence = None
            elif not fence and line.strip().count(marker) == 1:
                fence = marker
            continue
        if '[embed:' in line or not line or TECH.search(line) or re.search(r'\b\w+\.(?:ru|com|org|io|рф)\b', line, re.I):
            result.append(raw)
            continue
        changed = WORD.sub(net.substitute, line)
        changed = REPEAT.sub(r'\1', changed)
        changed = re.sub(r' +([,.:!?])', r'\1', changed)
        changed = re.sub(r'([,!?])(?=[а-яёА-ЯЁ])', r'\1 ', changed)
        changed = re.sub(r' {2,}', ' ', changed)
        changed = re.sub(r'\b(знаем|видно|покажем|докажем|известно|считаем|заметим|видим) что\b', r'\1, что', changed, flags=re.I)
        changed = re.sub(r'(^|[.!?] )([а-яё])', lambda m: m[1]+m[2].upper(), changed)
        if not title and len(changed) > 350:
            changed = re.sub(r'([.!?]) (?=Пример:|Вывод:|Решение:|Доказательство:)', r'\1\n\n', changed)
        result.append(changed + raw[len(line):])
    return ''.join(result)
