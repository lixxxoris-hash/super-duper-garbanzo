"""Локальный запуск Flask приложения.

Переменные окружения:
  HOST          (default: 127.0.0.1) - адрес привязки
  PORT          (default: 5000)      - порт
  URL_PREFIX    (default: пусто)     - если задать, например "/yt", то все маршруты станут доступны по /yt/api/...
  DEBUG         (default: 0)         - включить debug режим (1/true)

Примеры PowerShell:
  $env:HOST='0.0.0.0'; $env:PORT='8080'; python run.py
  $env:URL_PREFIX='/yt'; python run.py

Важно: URL_PREFIX не добавляет двойной слеш — указывайте с ведущим слешом.
"""

import os
from pathlib import Path
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.serving import run_simple

# Автозагрузка .env (python-dotenv) — безопасно, если библиотека установлена.
# Если файл отсутствует, игнорируем.
try:  # pragma: no cover - простая защита
    from dotenv import load_dotenv  # type: ignore
    env_path = Path(__file__).parent / '.env'
    if env_path.exists():
        load_dotenv(env_path)  # не override системные переменные
except Exception:
    pass

from app import app as base_app


def build_app():
    prefix = os.getenv('URL_PREFIX', '').strip()
    if prefix and not prefix.startswith('/'):
        prefix = '/' + prefix
    if prefix:
        # Оборачиваем приложение под префиксом
        mounted = DispatcherMiddleware(lambda environ, start_response: _not_found(environ, start_response), {
            prefix: base_app
        })
        return mounted
    return base_app


def _not_found(environ, start_response):  # pragma: no cover - простая заглушка
    start_response('404 NOT FOUND', [('Content-Type', 'text/plain; charset=utf-8')])
    return [b'Not Found']


if __name__ == '__main__':
    host = os.getenv('HOST', '127.0.0.1')
    port = int(os.getenv('PORT', '5000'))
    debug_flag = os.getenv('DEBUG', '0').lower() in ('1', 'true', 'yes')
    application = build_app()
    # Используем run_simple чтобы корректно работать с DispatcherMiddleware
    run_simple(hostname=host, port=port, application=application, use_debugger=debug_flag, use_reloader=debug_flag)