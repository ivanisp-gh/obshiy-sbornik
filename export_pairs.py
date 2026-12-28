"""Review voluntarily contributed spelling pairs before retraining."""
from main import db, init_db
from pathlib import Path

if __name__ == '__main__':
    init_db()
    with db() as c:
        pairs = c.execute('SELECT typo,corrected FROM training_pairs ORDER BY typo').fetchall()
    if not pairs:
        raise SystemExit('Подтверждённых пар пока нет.')
    with Path('review.tsv').open('x',encoding='utf8') as output:
        for typo, word in pairs:
            output.write(f'{typo}\t{word}\n')
    print('Проверьте review.tsv и удалите неверные пары перед обучением.')
