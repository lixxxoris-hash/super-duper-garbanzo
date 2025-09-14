# Deploy Backend (You2Fetch)

Русская инструкция по развёртыванию Flask backend на Linux (Ubuntu/Debian) + systemd + Nginx или Docker.

## 1. Подготовка сервера (bare metal / VM)

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git ffmpeg nginx
sudo adduser --system --group --home /opt/you2fetch you2fetch
sudo mkdir -p /opt/you2fetch
sudo chown you2fetch:you2fetch /opt/you2fetch
```

## 2. Клонирование и установка зависимостей

```bash
sudo -u you2fetch bash -c 'cd /opt/you2fetch && git clone <YOUR_REPO_URL> backend'
cd /opt/you2fetch/backend
python3 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

Создайте `.env` (по желанию):

```
DEBUG=0
URL_PREFIX=
AUTO_CLEAN_TTL=900
AUTO_CLEAN_INTERVAL=5
KEEP_JOB_FILES=0
```

## 3. Локальная проверка

```bash
source venv/bin/activate
python run.py
# затем GET http://SERVER:5000/api/health
```

## 4. systemd (Gunicorn)

```bash
sudo cp deploy/you2fetch.service.example /etc/systemd/system/you2fetch.service
sudo systemctl daemon-reload
sudo systemctl enable --now you2fetch
sudo systemctl status you2fetch
```

Логи:

```bash
journalctl -u you2fetch -f
```

## 5. Nginx reverse proxy

```bash
sudo cp deploy/nginx-you2fetch.conf.example /etc/nginx/sites-available/you2fetch.conf
sudo ln -s /etc/nginx/sites-available/you2fetch.conf /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

После этого API будет доступно по `http://example.com/api/...`

## 6. Docker (альтернатива)

Сборка:

```bash
docker build -t you2fetch:latest .
docker run -d --name you2fetch -p 8000:8000 --restart=unless-stopped \
  -e AUTO_CLEAN_TTL=900 -e AUTO_CLEAN_INTERVAL=5 you2fetch:latest
```

Nginx тогда проксирует на `127.0.0.1:8000`.

## 7. Обновление

```bash
cd /opt/you2fetch/backend
git pull
source venv/bin/activate
pip install -r requirements.txt --upgrade
sudo systemctl restart you2fetch
```

## 8. Переменные окружения

| Переменная          | Назначение                                       | Значение по умолчанию |
| ------------------- | ------------------------------------------------ | --------------------- |
| DEBUG               | Включить debug Flask (НЕ в проде)                | 0                     |
| URL_PREFIX          | Префикс всех маршрутов (например /yt)            | (пусто)               |
| AUTO_CLEAN_TTL      | Через сколько секунд удалять временные каталоги  | 600/900               |
| AUTO_CLEAN_INTERVAL | Интервал фоновой чистки (сек)                    | 3/5                   |
| KEEP_JOB_FILES      | Сохранять ли временные каталоги после скачивания | 0                     |
| FORCE_YT_DLP        | Принудительно использовать yt-dlp вместо pytube  | 0                     |
| PYTUBE_VERBOSE      | Подробные логи pytube                            | 0                     |
| DOWNLOAD_DEBUG      | Дополнительные отладочные логи скачивания        | 0                     |

## 9. Безопасность

- Ограничьте API по домену / ключу (можно добавить простой API_KEY header проверку).
- Включите HTTPS (Let's Encrypt: `sudo certbot --nginx`).
- Следите за размером временной директории `tmp/`.
- Логи ротуйте (`logrotate` или journald).
- Добавьте ограничение частоты (rate limiting) на уровне Nginx: `limit_req_zone $binary_remote_addr zone=y2:10m rate=20r/m;`
- Можно реализовать простой API ключ: установите переменную `API_KEY` и добавьте проверку в начало каждого защищённого endpoint.

Пример кода в `app/main.py` (минималистично):

```python
import os
from flask import request, abort

API_KEY = os.getenv('API_KEY')

def require_api_key():
    if API_KEY and request.headers.get('X-API-Key') != API_KEY:
        abort(401)

@app.before_request
def _auth_guard():
    # Разрешаем health/open endpoints без ключа
    if request.path.startswith('/api/health') or request.path.startswith('/api/debug'):
        return
    require_api_key()
```

Добавьте в systemd unit или .env: `API_KEY=ваш_секретный_ключ`.

## 10. Тестирование Health

```bash
curl -s http://example.com/api/health | jq
```

## 11. Типичные проблемы

| Симптом                     | Причина                         | Решение                                        |
| --------------------------- | ------------------------------- | ---------------------------------------------- |
| 502 Bad Gateway             | Gunicorn не стартовал           | `journalctl -u you2fetch -n 100`               |
| Нет ffmpeg                  | Пакет не установлен             | `apt install ffmpeg` или добавить в Dockerfile |
| pytube ошибки               | Ломается при изменениях YouTube | Используйте fallback yt-dlp (`FORCE_YT_DLP=1`) |
| Временные файлы не чистятся | KEEP_JOB_FILES=1                | Уберите переменную или поставьте 0             |

---

Удачного деплоя! При необходимости можно добавить API ключи или rate limiting (fail2ban / nginx limit_req).

## Быстрый деплой (готовые файлы)

Если хочешь без ручной правки:

1. Скопируй репозиторий в `/opt/you2fetch/backend` (или запусти `deploy/deploy_fast.sh` после замены `<REPO_URL>`).
2. Файл переменных: `deploy/.env.prod` (можешь отредактировать только при необходимости).
3. systemd: `deploy/you2fetch.service` — копируется в `/etc/systemd/system/`.
4. Nginx: `deploy/nginx-you2fetch.conf` — домен уже `you2fetch.online`.
5. Команды см. раздел ниже.

### Ручные команды без скрипта

```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git ffmpeg nginx
sudo adduser --system --group --home /opt/you2fetch you2fetch
sudo mkdir -p /opt/you2fetch && sudo chown you2fetch:you2fetch /opt/you2fetch
sudo -u you2fetch git clone <REPO_URL> /opt/you2fetch/backend
cd /opt/you2fetch/backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
sudo cp deploy/you2fetch.service /etc/systemd/system/you2fetch.service
sudo systemctl daemon-reload && sudo systemctl enable --now you2fetch
sudo cp deploy/nginx-you2fetch.conf /etc/nginx/sites-available/you2fetch.conf
sudo ln -sf /etc/nginx/sites-available/you2fetch.conf /etc/nginx/sites-enabled/you2fetch.conf
sudo nginx -t && sudo systemctl reload nginx
curl -s http://you2fetch.online/api/health
```

### SSL

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d you2fetch.online -d www.you2fetch.online
```
