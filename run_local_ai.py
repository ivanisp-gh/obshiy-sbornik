"""Start this site with built-in SbornikAI."""
import subprocess
import sys
from pathlib import Path

if __name__ == '__main__':
    from ai_backend import ai_status
    status = ai_status()
    print(status['message'], flush=True)
    print('Сайт: http://localhost:8000. Остановка: Ctrl+C.', flush=True)
    try:
        result = subprocess.run([sys.executable, '-m', 'uvicorn', 'main:app', '--host',
                                 '127.0.0.1', '--port', '8000'],
                                cwd=Path(__file__).resolve().parent)
        raise SystemExit(result.returncode)
    except KeyboardInterrupt:
        pass
