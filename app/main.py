#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Flask API роуты для YouTube Downloader
"""

from flask import request, jsonify, send_file
import os
import tempfile
import threading
import time
import uuid
import glob
import traceback
import random
import logging
import json
from pathlib import Path
import shutil
from random import randint
 
# IGNORE                
AUTO_CLEAN_TTL = int(os.getenv('AUTO_CLEAN_TTL', '600'))
AUTO_CLEAN_INTERVAL = int(os.getenv('AUTO_CLEAN_INTERVAL', '3'))
_LAST_CLEANUP_RUN = None  # timestamp последнего завершённого прохода
# Removed yt_dlp import (migration to pytube)

# Print 10 random letters (upper/lowercase)

print(randint(100000, 999999), 'если поменялось то ЛАФВЫЛАФОЫВА')
# Local utilities
from .utils.download_manager import DownloadManager
from .utils.ffmpeg_utils import find_ffmpeg, convert_to_mp3
from .utils.youtube_downloader import sanitize_filename, get_video_info

# Настройка путей
BASE_DIR = Path(__file__).parent.parent
TEMP_DIR = BASE_DIR / 'tmp'
LOG_DIR = BASE_DIR / 'logs'

# Создаем необходимые директории
TEMP_DIR.mkdir(exist_ok=True)
LOG_DIR.mkdir(exist_ok=True)

# Настройка логирования
logging.basicConfig(
    filename=LOG_DIR / 'api.log',
    level=logging.DEBUG,
    format='%(asctime)s %(levelname)s: %(message)s'
)

# Single shared manager
download_manager = DownloadManager()

def _log(msg: str):
    try:
        logging.debug(msg)
    except Exception:
        print(msg)

# Keep temporary dirs for cleanup (path -> created_at)
_KEEP_TMP = {}

def _cleanup_once():
    """Одноразовый проход: удалить каталоги tmp/y2all_* старше TTL.
    Игнорирует ошибки, не удаляет если KEEP_JOB_FILES=1.
    """
    global _LAST_CLEANUP_RUN
    if os.getenv('KEEP_JOB_FILES', '0') == '1':
        _LAST_CLEANUP_RUN = time.time()
        return
    now = time.time()
    for p in TEMP_DIR.glob('y2all_*'):
        try:
            if p.is_dir():
                age = now - p.stat().st_mtime
                if age > AUTO_CLEAN_TTL:
                    shutil.rmtree(p, ignore_errors=True)
                    print(f"[AUTO-CLEAN] Удалён старый каталог: {p} (age={age:.1f}s)")
        except Exception as ce:
            print(f"[AUTO-CLEAN] Ошибка при удалении {p}: {ce}")
    _LAST_CLEANUP_RUN = now

_AUTO_CLEAN_STARTED = False

def _ensure_auto_clean_thread():
    global _AUTO_CLEAN_STARTED
    if _AUTO_CLEAN_STARTED:
        return
    _AUTO_CLEAN_STARTED = True
    def loop():
        while True:
            try:
                _cleanup_once()
            except Exception as e:
                print(f"[AUTO-CLEAN] loop error: {e}")
            time.sleep(AUTO_CLEAN_INTERVAL)
    threading.Thread(target=loop, daemon=True).start()
    print(f"[AUTO-CLEAN] Фоновая очистка запущена (TTL={AUTO_CLEAN_TTL}s interval={AUTO_CLEAN_INTERVAL}s)")

def _make_progress_hook(job_id: str):
    def hook(d):
        try:
            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                pct = int(downloaded * 100 / total) if total else 0
                eta = d.get("eta")
                msg = f"Downloading... {pct}%"
                if eta:
                    msg += f" (ETA {eta}s)"
                download_manager.update_progress(job_id, pct, msg)
            elif status == "finished":
                download_manager.update_progress(job_id, 99, "Finalizing")
        except Exception:
            # don't allow hook errors to crash worker
            traceback.print_exc()
    return hook

def download_video_background(url, format_type, download_id, quality='1080p'):
    """Скачивает видео/аудио в фоновом режиме (теперь через pytube).

    Поведение интерфейса (progress/job states) сохранено.
    """
    try:
        _log(f"[job={download_id}] START background task (url={url}, fmt={format_type}, quality={quality})")
        download_manager.update_progress(download_id, 0, 'Начинаем скачивание...')

        temp_dir = TEMP_DIR / f"y2all_{download_id}"
        temp_dir.mkdir(exist_ok=True)
        _log(f"[job={download_id}] temp_dir={temp_dir}")
        _KEEP_TMP[str(temp_dir)] = time.time()

        # We cannot get fine-grained byte progress from pytube easily without subclassing.
        # Simulate simple staged progress updates.
        download_manager.update_progress(download_id, 5, 'Получаем информацию...')
        info = get_video_info(url)
        if not info:
            strict = os.getenv('STRICT_INFO', '0') == '1'
            if strict:
                download_manager.fail_job(download_id, 'Не удалось получить информацию о видео (STRICT_INFO=1)')
                return
            else:
                _log(f"[job={download_id}] WARNING: info not available, продолжаем скачивание без метаданных")
        download_manager.update_progress(download_id, 10, 'Начинаем загрузку...')

        from .utils.youtube_downloader import download_audio, download_video  # local import to avoid cycles

        success = False
        if format_type == 'mp3':
            success = download_audio(url, str(temp_dir))
        else:
            success = download_video(url, str(temp_dir), quality=quality)

        if not success:
            download_manager.fail_job(download_id, 'Ошибка при скачивании')
            return

        download_manager.update_progress(download_id, 95, 'Финализируем...')
        files = glob.glob(os.path.join(temp_dir, '*'))
        _log(f"[job={download_id}] files after pytube download: {files}")
        target_file = None
        if format_type == 'mp3':
            for f in files:
                if f.lower().endswith('.mp3'):
                    target_file = f
                    break
        else:
            for f in files:
                if f.lower().endswith('.mp4'):
                    target_file = f
                    break
        if not target_file and files:
            target_file = files[0]
        if not target_file:
            download_manager.fail_job(download_id, 'Файл не найден после скачивания')
            return

        download_manager.finish_job(download_id, target_file)
        _log(f"[job={download_id}] COMPLETED file={target_file}")
    except Exception as e:
        traceback.print_exc()
        _log(f"[job={download_id}] FATAL exception: {e}")
        download_manager.fail_job(download_id, f'Ошибка: {e}')

from flask import Flask
from flask_cors import CORS

app = Flask(__name__)
CORS(app)
_cleanup_once()           # первичная очистка при старте
_ensure_auto_clean_thread()  # запуск фонового потока

# Log component versions for diagnostics
try:
    import pytube  # type: ignore
    _log(f"[VERSIONS] pytube={getattr(pytube, '__version__', 'unknown')}")
except Exception as _ve:
    _log(f"[VERSIONS] pytube import failed: {_ve}")
try:
    import yt_dlp  # type: ignore
    _log(f"[VERSIONS] yt_dlp={getattr(yt_dlp, '__version__', 'unknown')}")
except Exception as _ve2:
    _log(f"[VERSIONS] yt_dlp import failed: {_ve2}")

@app.route('/api/debug/video_info', methods=['GET'])
def debug_video_info():
    """Вывод последних диагностик получения информации о видео.

    Не показывает содержимое cookies, только факт их использования и путь.
    """
    out = {}
    try:
        from .utils import youtube_downloader as yd
        out['last_diagnostics'] = getattr(yd, 'LAST_INFO_DIAGNOSTICS', {})
        cookie_path = getattr(yd, 'YT_DLP_COOKIES', None)
        out['cookie_candidates'] = getattr(yd, '_COOKIE_CANDIDATES', [])
        if cookie_path:
            out['cookies_file_exists'] = os.path.isfile(cookie_path)
            out['cookies_file_path'] = cookie_path
        else:
            out['cookies_file_exists'] = False
        ua = getattr(yd, 'YT_DLP_USER_AGENT', None)
        if ua:
            out['user_agent_set'] = True
        proxy = getattr(yd, 'YT_DLP_PROXY', None)
        if proxy:
            out['proxy_set'] = True
        # versions
        try:
            import pytube  # type: ignore
            out['pytube_version'] = getattr(pytube, '__version__', 'unknown')
        except Exception as e:
            out['pytube_version'] = f"error: {e}"
        try:
            import yt_dlp  # type: ignore
            out['yt_dlp_version'] = getattr(yt_dlp, '__version__', 'unknown')
        except Exception as e:
            out['yt_dlp_version'] = f"error: {e}"
    except Exception as e:
        out['error'] = str(e)
    return jsonify(out)

@app.route('/api/info', methods=['POST'])
def get_info():
    """Получает информацию о видео с улучшенным логированием и устойчивой JSON-обработкой"""
    request_id = str(uuid.uuid4())[:8]

    try:
        print(f"[{request_id}] Получен запрос на информацию о видео")

        # Безопасный разбор JSON — не бросаем исключение при невалидном теле
        data = request.get_json(silent=True)
        if data is None:
            raw_body = (request.data or b'').decode('utf-8', errors='ignore')
            print(f"[{request_id}] RAW BODY (parsing fallback): {raw_body[:200]}")
            try:
                data = json.loads(raw_body)
            except Exception:
                print(f"[{request_id}] ERROR: Невалидный JSON")
                example = '{"url": "https://www.youtube.com/watch?v=XXXXXXXXXXX"}'
                return jsonify({'error': 'Некорректный JSON. Ожидается объект.', 'example': example}), 400

        if not isinstance(data, dict):
            print(f"[{request_id}] ERROR: JSON не является объектом")
            return jsonify({'error': 'JSON должен быть объектом { }'}), 400

        url = str(data.get('url', '')).strip()
        print(f"[{request_id}] URL из запроса: '{url}'")

        if not url:
            print(f"[{request_id}] ERROR: URL не предоставлен")
            return jsonify({'error': 'URL не предоставлен'}), 400

        # Более гибкая проверка YouTube URL
        youtube_patterns = ['youtube.com', 'youtu.be', 'youtube-nocookie.com', 'm.youtube.com']
        is_youtube = any(pattern in url.lower() for pattern in youtube_patterns)

        if not is_youtube:
            print(f"[{request_id}] ERROR: Некорректный YouTube URL: {url}")
            return jsonify({'error': 'Некорректный YouTube URL. Поддерживаются только ссылки на YouTube'}), 400

        print(f"[{request_id}] Начинаем получение информации о видео...")
        start_time = time.time()

        info = get_video_info(url)

        elapsed = time.time() - start_time
        print(f"[{request_id}] Время выполнения: {elapsed:.2f} секунд")

        if not info:
            print(f"[{request_id}] ERROR: get_video_info вернул None")
            debug_flag = os.getenv('GET_VIDEO_INFO_DEBUG', '0') in ('1', 'true', 'True')
            debug_payload = {}
            if debug_flag:
                try:
                    from .utils import youtube_downloader  # local import
                    debug_payload['diagnostics'] = getattr(youtube_downloader, 'LAST_INFO_DIAGNOSTICS', {})
                except Exception as ie:
                    debug_payload['diagnostics_error'] = str(ie)
            base_error = 'Не удалось получить информацию о видео. Возможные причины: видео недоступно, приватное, удалено или заблокировано в вашем регионе.'
            return jsonify({
                'error': base_error,
                'debug': debug_payload or None,
            }), 400

        print(f"[{request_id}] SUCCESS: Информация получена для '{info.get('title', 'Unknown')}'")
        return jsonify({
            'success': True,
            'data': info,
            'request_id': request_id,
            'processing_time': round(elapsed, 2)
        })

    except Exception as e:
        error_msg = str(e)
        print(f"[{request_id}] EXCEPTION: {type(e).__name__}: {error_msg}")
        traceback.print_exc()

        return jsonify({
            'error': f'Внутренняя ошибка сервера: {error_msg}',
            'request_id': request_id
        }), 500

@app.route('/api/download', methods=['POST'])
def start_download():
    """Начинает скачивание"""
    try:
        raw_body = (request.data or b'').decode('utf-8', errors='ignore')
        print(f"[DOWNLOAD] RAW BODY: {raw_body}")
        data = request.get_json(silent=True)
        if data is None:
            try:
                data = json.loads(raw_body)
            except Exception as e:
                print(f"[DOWNLOAD] ERROR: Невалидный JSON: {e}")
                return jsonify({'error': 'Некорректный JSON'}), 400

        print(f"[DOWNLOAD] Parsed data: {data}")
        url = str(data.get('url', '')).strip()
        format_type = str(data.get('format', 'mp3')).strip()
        quality = str(data.get('quality', '1080p')).strip()

        if not url:
            print(f"[DOWNLOAD] ERROR: URL не предоставлен")
            return jsonify({'error': 'URL не предоставлен'}), 400

        if format_type not in ['mp3', 'mp4']:
            print(f"[DOWNLOAD] ERROR: Неподдерживаемый формат: {format_type}")
            return jsonify({'error': 'Неподдерживаемый формат'}), 400

        if format_type == 'mp4' and quality not in ['720p', '1080p', '1440p', '2160p']:
            print(f"[DOWNLOAD] ERROR: Неподдерживаемое качество: {quality}")
            return jsonify({'error': 'Неподдерживаемое качество'}), 400

        # Генерируем уникальный ID для скачивания
        download_id = str(uuid.uuid4())
        print(f"[DOWNLOAD] Creating job {download_id} for url={url} format={format_type} quality={quality}")

        # Create job record
        download_manager.create_job(download_id, {"url": url, "format": format_type, "quality": quality})

        try:
            thread = threading.Thread(
                target=download_video_background,
                args=(url, format_type, download_id, quality),
                daemon=True,
            )
            thread.start()
            print(f"[DOWNLOAD] Started thread for job {download_id}")
        except Exception as e:
            print(f"[DOWNLOAD] ERROR: Не удалось запустить поток: {e}")
            return jsonify({'error': f'Не удалось запустить поток: {e}'}), 500

        return jsonify({
            'success': True,
            'download_id': download_id,
            'temp_dir': f"y2all_{download_id}"
        })

    except Exception as e:
        print(f"[DOWNLOAD] FATAL ERROR: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/progress/<download_id>', methods=['GET'])
def get_progress(download_id):
    """Получает прогресс скачивания"""
    # Пользователь мог случайно отправить <id> включая угловые скобки
    if download_id.startswith('<') and download_id.endswith('>') and len(download_id) > 2:
        download_id = download_id[1:-1]
    job = download_manager.get_job(download_id)
    if not job:
        return jsonify({'error': 'Скачивание не найдено'}), 404
    # return relevant fields
    return jsonify({
        'status': job.get('status'),
        'progress': job.get('progress', 0),
        'message': job.get('message'),
        'has_file': bool(job.get('file_path')),
    })

@app.route('/api/download/<download_id>', methods=['GET'])
def download_file(download_id):
    """Скачивает готовый файл.

    Новое поведение: после успешной отправки файл и его временная директория удаляются,
    если НЕ установлена переменная окружения KEEP_JOB_FILES=1.
    """
    if download_id.startswith('<') and download_id.endswith('>') and len(download_id) > 2:
        download_id = download_id[1:-1]
    job = download_manager.get_job(download_id)
    if not job:
        return jsonify({'error': 'Скачивание не найдено'}), 404

    if job.get('status') != 'completed':
        return jsonify({'status': job.get('status'), 'message': job.get('message')}), 409

    file_path = job.get('file_path')
    if not file_path or not os.path.exists(file_path):
        return jsonify({'error': 'Файл не найден на сервере'}), 404

    try:
        filename = os.path.basename(file_path)
        print(f"[DEBUG] Отправка файла: {file_path}")
        print(f"[DEBUG] Имя файла для скачивания: {filename}")

        if not os.path.isfile(file_path):
            print(f"[ERROR] Файл не существует: {file_path}")
            return jsonify({'error': 'Файл не найден на сервере'}), 404

        response = send_file(
            file_path,
            as_attachment=True,
            download_name=filename,
            mimetype='application/octet-stream'
        )
        response.headers['Content-Length'] = os.path.getsize(file_path)
        print(f"[DEBUG] Файл успешно отправлен, размер: {os.path.getsize(file_path)} байт")

        # Автоудаление после отправки
        keep = os.getenv('KEEP_JOB_FILES', '0') == '1'
        temp_dir = TEMP_DIR / f"y2all_{download_id}"

        if not keep:
            @response.call_on_close
            def _cleanup():  # noqa: N802
                try:
                    # Удаляем весь каталог
                    import shutil
                    if temp_dir.exists():
                        shutil.rmtree(temp_dir, ignore_errors=True)
                        print(f"[CLEANUP] Каталог удалён: {temp_dir}")
                except Exception as ce:
                    print(f"[CLEANUP] Ошибка удаления каталога {temp_dir}: {ce}")
        else:
            print(f"[CLEANUP] KEEP_JOB_FILES=1 -> каталог сохранён: {temp_dir}")

        return response
    except Exception as e:
        print(f"[ERROR] Ошибка при отправке файла: {str(e)}")
        traceback.print_exc()
        return jsonify({'error': f'Ошибка при отправке файла: {str(e)}'}), 500

@app.route('/api/health', methods=['GET'])
def health_check():
    """Проверка состояния API"""
    ffmpeg_status = bool(find_ffmpeg())
    return jsonify({
        'status': 'ok',
        'ffmpeg_available': ffmpeg_status,
        'timestamp': time.time()
    })

# ================= DEBUG ENDPOINTS =================
@app.route('/api/debug/jobs', methods=['GET'])
def debug_list_jobs():
    """Список всех job id"""
    # Не показываем внутренние объекты полностью чтобы не засорять — только summary
    out = []
    for jid, job in download_manager.jobs.items():
        out.append({
            'id': jid,
            'status': job.get('status'),
            'progress': job.get('progress'),
            'has_file': bool(job.get('file_path')),
            'created_at': job.get('created_at'),
            'format': job.get('meta', {}).get('format'),
        })
    return jsonify({'jobs': out, 'count': len(out)})

@app.route('/api/debug/job/<download_id>', methods=['GET'])
def debug_job(download_id):
    job = download_manager.get_job(download_id)
    if not job:
        return jsonify({'error': 'not found'}), 404
    # расширим полезной информацией: содержимое директории
    temp_dir = TEMP_DIR / f"y2all_{download_id}"
    files = []
    if temp_dir.exists():
        try:
            files = [p.name for p in temp_dir.iterdir()]
        except Exception:
            pass
    job['temp_dir'] = str(temp_dir)
    job['temp_dir_files'] = files
    return jsonify(job)

@app.route('/api/debug/auto_clean', methods=['GET'])
def debug_auto_clean():
    """Диагностика системы автоочистки.

    Показывает текущие значения TTL/INTERVAL, время последнего прохода
    и список каталогов с их возрастом.
    """
    now = time.time()
    dirs = []
    for p in TEMP_DIR.glob('y2all_*'):
        try:
            if p.is_dir():
                age = now - p.stat().st_mtime
                dirs.append({
                    'name': p.name,
                    'age_seconds': round(age, 2),
                    'will_be_deleted_in': max(0, round(AUTO_CLEAN_TTL - age, 2)),
                    'eligible_for_deletion': age > AUTO_CLEAN_TTL
                })
        except Exception:
            pass
    return jsonify({
        'AUTO_CLEAN_TTL': AUTO_CLEAN_TTL,
        'AUTO_CLEAN_INTERVAL': AUTO_CLEAN_INTERVAL,
        'KEEP_JOB_FILES': os.getenv('KEEP_JOB_FILES', '0'),
        'last_cleanup_run': _LAST_CLEANUP_RUN,
        'now': now,
        'age_since_last_run_sec': (None if _LAST_CLEANUP_RUN is None else round(now - _LAST_CLEANUP_RUN, 2)),
        'dirs': dirs,
        'note': 'Если каталог исчезает сразу после скачивания — это НЕ автоочистка, а hook отправки файла.'
    })