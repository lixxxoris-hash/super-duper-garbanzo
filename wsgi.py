"""WSGI точка входа для приложения.

Можно запускать так:
    python wsgi.py
или (для Flask dev):
    set FLASK_APP=wsgi.py && flask run
"""

import os
import sys
from pathlib import Path
from werkzeug.middleware.dispatcher import DispatcherMiddleware

# Автозагрузка .env (если есть)
try:  # pragma: no cover
    from dotenv import load_dotenv  # type: ignore
    env_path = Path(__file__).parent / '.env'
    if env_path.exists():
        load_dotenv(env_path)
except Exception:
    pass

# Абсолютный путь к директории, где лежит этот файл (backend)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Гарантируем, что backend в sys.path (чтобы импортировать пакет app независимо от текущего рабочего каталога)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Импорт Flask приложения
from app import app as _flask_app  # noqa: E402


def _not_found(environ, start_response):  # pragma: no cover
    start_response('404 NOT FOUND', [('Content-Type', 'text/plain; charset=utf-8')])
    return [b'Not Found']


def create_app():
    """Создаёт WSGI приложение с учётом префикса через URL_PREFIX."""
    prefix = os.getenv('URL_PREFIX', '').strip()
    if prefix and not prefix.startswith('/'):
        prefix = '/' + prefix
    if prefix:
        return DispatcherMiddleware(_not_found, {prefix: _flask_app})
    return _flask_app


application = create_app()

if __name__ == "__main__":
    host = os.getenv('HOST', '127.0.0.1')
    port = int(os.environ.get("PORT", "5000"))
    debug_flag = os.getenv('DEBUG', '0').lower() in ('1', 'true', 'yes')
    _flask_app.run(host=host, port=port, debug=debug_flag)