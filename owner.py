"""Grant the initial owner role from the machine that hosts the library."""
import argparse
from main import db, init_db


def appoint(email):
    init_db()
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        account = conn.execute('SELECT id FROM users WHERE email=?', (email.strip().lower(),)).fetchone()
        if not account:
            raise ValueError('Сначала зарегистрируйте этот адрес на сайте.')
        owner = conn.execute("SELECT id FROM users WHERE role='owner'").fetchone()
        if owner and owner['id'] != account['id']:
            raise ValueError('У этой базы уже есть владелец.')
        conn.execute("UPDATE users SET role='owner' WHERE id=?", (account['id'],))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Назначить владельца сборника')
    parser.add_argument('email')
    try:
        appoint(parser.parse_args().email)
    except ValueError as exc:
        parser.error(str(exc))
    print('Владелец назначен. Обновите страницу сайта.')
