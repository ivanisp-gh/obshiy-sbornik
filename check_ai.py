"""Check the bundled SbornikAI model."""
import argparse
from ai_backend import ai_status, ai_prepare

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Проверка ИИ без публикации в базу.')
    parser.add_argument('--test', action='store_true', help='Проверить пробный текст локально.')
    args = parser.parse_args()
    status = ai_status()
    print(status['message'])
    if not status['ready']:
        raise SystemExit(1)
    if args.test:
        try:
            title, description = ai_prepare('Сложение матриц',
                                            'мы знаем что матрциа — это это таблица ,которая содержит числа.')
        except ValueError as exc:
            parser.exit(1, str(exc) + '\n')
        print('Название:', title)
        print('Текст:', description)
        print('Это пробная редакция; в базу ничего не опубликовано.')
