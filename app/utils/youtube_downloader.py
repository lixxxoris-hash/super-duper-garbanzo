"""YouTube download utilities (refactored to use pytube instead of yt_dlp).

External interface kept stable:
 - sanitize_filename(filename) -> str
 - get_video_info(url) -> Optional[Dict]
 - download_audio(url, output_dir=None) -> bool
 - download_video(url, output_dir=None, quality='1080p') -> bool
 - download_content(...) internal helper semantics preserved

We intentionally keep function names and return types so the rest of the
backend (and frontend API contracts) do not need to change.
"""

import random
import time
import traceback
import re
from typing import Optional, Dict
import os
import glob
from pathlib import Path
import contextlib

try:
    from pytube import YouTube
except Exception:  # pragma: no cover - import defensive
    YouTube = None  # type: ignore

from .ffmpeg_utils import find_ffmpeg, convert_to_mp3

# Allow forcing yt-dlp path (skip pytube) via environment variable FORCE_YT_DLP=1
FORCE_YT_DLP = os.getenv('FORCE_YT_DLP', '0')
# Управление выводом:
#  PYTUBE_VERBOSE=1  -> показывать все попытки pytube
#  NO_PYTUBE_RETRY=1 -> не делать повторные попытки, сразу fallback
PYTUBE_VERBOSE = os.getenv('PYTUBE_VERBOSE', '0') == '1'
NO_PYTUBE_RETRY = os.getenv('NO_PYTUBE_RETRY', '0') == '1'
DOWNLOAD_DEBUG = os.getenv('DOWNLOAD_DEBUG', '0') == '1'
YT_DLP_COOKIES = os.getenv('YT_DLP_COOKIES')  # путь к cookies.txt (Netscape формат)
YT_DLP_USER_AGENT = os.getenv('YT_DLP_USER_AGENT')
YT_DLP_PROXY = os.getenv('YT_DLP_PROXY')  # пример: http://user:pass@host:port

# Префиксы для лаконичных логов
def _log_info(msg: str):
    print(f"[INFO] {msg}")

def _log_warn(msg: str):
    print(f"[WARN] {msg}")

def _log_error(msg: str):
    print(f"[ERROR] {msg}")

def sanitize_filename(filename: str) -> str:
    """
    Очищает имя файла от недопустимых символов
    
    Args:
        filename (str): Исходное имя файла
    
    Returns:
        str: Очищенное имя файла
    """
    # Заменяем недопустимые символы
    filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
    # Убираем точки в конце
    filename = filename.rstrip('.')
    # Ограничиваем длину
    return filename[:200]

def get_video_info(url: str) -> Optional[Dict]:
    """Fetch basic video info.

    Strategy simplified for stability:
      1. Try pytube (several retries)
      2. Fallback to yt_dlp (metadata only) if installed
    """
    if FORCE_YT_DLP != '1':
        attempts = 1 if NO_PYTUBE_RETRY else 3
        for attempt in range(1, attempts + 1):
            try:
                if not YouTube:
                    raise RuntimeError('pytube not available')
                yt = YouTube(url)
                info_obj = {
                    'title': yt.title or 'Unknown Title',
                    'thumbnail': yt.thumbnail_url or '',
                    'duration': yt.length or 0,
                    'uploader': yt.author or 'Unknown',
                    'view_count': getattr(yt, 'views', 0) or 0,
                }
                if DOWNLOAD_DEBUG:
                    _log_info(f"get_video_info(pytube) title='{info_obj['title']}' duration={info_obj['duration']}")
                return info_obj
            except Exception as e:
                # Подавляем шум, если не verbose. Показываем только последнюю попытку.
                if PYTUBE_VERBOSE or attempt == attempts:
                    _log_warn(f"pytube info попытка {attempt}/{attempts} неудачна: {e}")
                if attempt < attempts and not NO_PYTUBE_RETRY:
                    time.sleep(0.5 * attempt + random.uniform(0, 0.2))

    # yt_dlp fallback
    try:
        import yt_dlp  # type: ignore
        ydl_opts = {
            'quiet': True,
            'skip_download': True,
            'noplaylist': True,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if isinstance(info, dict):
                return {
                    'title': info.get('title', 'Unknown Title'),
                    'thumbnail': info.get('thumbnail', ''),
                    'duration': info.get('duration', 0),
                    'uploader': info.get('uploader', 'Unknown'),
                    'view_count': info.get('view_count', 0),
                }
    except Exception as e:
        print(f"[WARN] yt_dlp fallback failed: {e}")

    print("[ERROR] get_video_info: all strategies failed")
    return None

def download_audio(url, output_dir=None):
    """
    Скачивает аудио с YouTube видео
    
    Args:
        url (str): URL видео на YouTube
        output_dir (str, optional): Директория для сохранения. По умолчанию текущая.
    
    Returns:
        bool: True если успешно, False в случае ошибки
    """
    if output_dir is None:
        output_dir = os.getcwd()
    
    return download_content(url, {"mode": "audio"}, output_dir, "аудио")

def download_video(url, output_dir=None, quality='1080p'):
    """
    Скачивает видео с YouTube
    
    Args:
        url (str): URL видео на YouTube
        output_dir (str, optional): Директория для сохранения. По умолчанию текущая.
        quality (str, optional): Качество видео ('720p', '1080p', '1440p', '2160p'). 
                               По умолчанию '1080p'.
    
    Returns:
        bool: True если успешно, False в случае ошибки
    """
    if output_dir is None:
        output_dir = os.getcwd()
    
    return download_content(url, {"mode": "video", "quality": quality}, output_dir, "видео")

def download_content(url, ydl_opts, output_dir, content_type):
    """
    Общая функция для скачивания контента
    
    Args:
        url (str): URL видео
        ydl_opts (dict): Опции для yt-dlp
        output_dir (str): Директория для сохранения
        content_type (str): Тип контента ("аудио" или "видео")
    
    Returns:
        bool: True если успешно, False в случае ошибки
    """
    try:
        force = os.getenv('FORCE_YT_DLP', '0') == '1'
        # Primary path: pytube if available and not forced off
        if YouTube and not force:
            try:
                yt = YouTube(url)
                if DOWNLOAD_DEBUG:
                    _log_info(f"pytube: initialized YouTube object title='{yt.title}'")
                title = sanitize_filename(yt.title or 'Unknown_Video')
                mode = ydl_opts.get("mode")
                quality = ydl_opts.get("quality", "1080p")
                Path(output_dir).mkdir(parents=True, exist_ok=True)

                if mode == "audio":
                    stream = (
                        yt.streams.filter(only_audio=True)
                        .order_by('abr')
                        .desc()
                        .first()
                    )
                    if stream:
                        # pytube: output_path must be directory; filename sets base name
                        downloaded_path = stream.download(
                            output_path=output_dir,
                            filename=f"{title}.mp4"
                        )
                        final_path = downloaded_path
                        if DOWNLOAD_DEBUG:
                            _log_info(f"audio stream itag={stream.itag} abr={getattr(stream,'abr',None)} -> {downloaded_path}")
                        if find_ffmpeg():
                            mp3_path = os.path.join(output_dir, f"{title}.mp3")
                            try:
                                convert_to_mp3(find_ffmpeg(), downloaded_path, mp3_path)
                                try:
                                    os.remove(downloaded_path)
                                except Exception:
                                    pass
                                final_path = mp3_path
                                if DOWNLOAD_DEBUG:
                                    _log_info(f"converted to mp3 {mp3_path}")
                            except Exception as ce:
                                print(f"[WARN] mp3 conversion failed: {ce}")
                        return os.path.exists(final_path)
                else:  # video
                    desired_height = {
                        '720p': 720,
                        '1080p': 1080,
                        '1440p': 1440,
                        '2160p': 2160,
                    }.get(quality, 1080)
                    video_stream = (
                        yt.streams.filter(adaptive=True, file_extension='mp4', type='video')
                        .filter(res=f"{desired_height}p")
                        .first()
                    )
                    if not video_stream:
                        candidates = [s for s in yt.streams.filter(adaptive=True, file_extension='mp4', type='video') if s.resolution]
                        candidates.sort(key=lambda s: int(re.sub('[^0-9]', '', s.resolution)))
                        for s in reversed(candidates):
                            try:
                                h = int(re.sub('[^0-9]', '', s.resolution))
                                if h <= desired_height:
                                    video_stream = s
                                    break
                            except Exception:
                                continue
                    audio_stream = yt.streams.filter(only_audio=True).order_by('abr').desc().first()
                    if DOWNLOAD_DEBUG:
                        _log_info(f"video desired={desired_height} selected_video={getattr(video_stream,'resolution',None)} audio_itag={getattr(audio_stream,'itag',None)}")
                    if video_stream and audio_stream and (not getattr(video_stream, 'is_progressive', False)) and find_ffmpeg():
                        video_path = video_stream.download(output_path=output_dir, filename=f"{title}_video.mp4")
                        audio_path = audio_stream.download(output_path=output_dir, filename=f"{title}_audio.mp4")
                        ff = find_ffmpeg()
                        merged = os.path.join(output_dir, f"{title}.mp4")
                        import subprocess
                        try:
                            subprocess.run([ff, '-i', video_path, '-i', audio_path, '-c', 'copy', '-y', merged], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                            for p in (video_path, audio_path):
                                try:
                                    os.remove(p)
                                except Exception:
                                    pass
                            if DOWNLOAD_DEBUG:
                                _log_info(f"merged adaptive video+audio -> {merged}")
                            return os.path.exists(merged)
                        except Exception as me:
                            print(f"[WARN] merge failed (pytube): {me}")
                            return False
                    else:
                        stream = video_stream or yt.streams.filter(progressive=True, file_extension='mp4').order_by('resolution').desc().first()
                        if stream:
                            out_path = stream.download(output_path=output_dir, filename=f"{title}.mp4")
                            if DOWNLOAD_DEBUG:
                                _log_info(f"saved progressive/adaptive fallback stream itag={stream.itag} res={getattr(stream,'resolution',None)} -> {out_path}")
                            return os.path.exists(out_path)
            except Exception as pt_err:
                # Печатаем только краткое сообщение
                if PYTUBE_VERBOSE:
                    _log_warn(f"pytube download error: {pt_err}")
                else:
                    _log_warn("pytube не смог скачать, переключаемся на fallback")
        elif force:
            _log_info("FORCE_YT_DLP=1 -> пропускаем pytube")
        else:
            _log_info("pytube недоступен, используем yt_dlp")

        # Fallback: yt_dlp
        try:
            import yt_dlp  # type: ignore
        except Exception as imp_err:
            _log_error(f"yt_dlp не установлен для fallback: {imp_err}")
            return False

        safe_title = 'download'
        probe_opts = {'quiet': True}
        if YT_DLP_COOKIES and os.path.isfile(YT_DLP_COOKIES):
            probe_opts['cookiefile'] = YT_DLP_COOKIES
        if YT_DLP_USER_AGENT:
            probe_opts['user_agent'] = YT_DLP_USER_AGENT
        if YT_DLP_PROXY:
            probe_opts['proxy'] = YT_DLP_PROXY
        try:
            if DOWNLOAD_DEBUG:
                _log_info(f"yt_dlp probe opts: cookies={'yes' if probe_opts.get('cookiefile') else 'no'} ua={'yes' if 'user_agent' in probe_opts else 'no'} proxy={'yes' if 'proxy' in probe_opts else 'no'}")
            with yt_dlp.YoutubeDL(probe_opts) as probe:
                info = probe.extract_info(url, download=False)
                if isinstance(info, dict):
                    raw_title = info.get('title') or info.get('fulltitle') or 'video'
                    safe_title = sanitize_filename(raw_title)
        except Exception as ie:
            if PYTUBE_VERBOSE:
                _log_warn(f"fallback (yt_dlp) не смог получить название: {ie}")

        Path(output_dir).mkdir(parents=True, exist_ok=True)
        mode = ydl_opts.get('mode')
        quality = ydl_opts.get('quality', '1080p')
        max_height_map = {'720p': 720, '1080p': 1080, '1440p': 1440, '2160p': 2160}
        max_h = max_height_map.get(quality, 1080)

        if mode == 'audio':
            ydl_opts_fallback = {
                'format': 'bestaudio/best',
                'outtmpl': os.path.join(output_dir, f'{safe_title}.%(ext)s'),
                'noplaylist': True,
                'quiet': True,
            }
        else:
            ydl_opts_fallback = {
                'format': f'bestvideo[height<={max_h}][ext=mp4]+bestaudio[ext=m4a]/best[height<={max_h}]/best',
                'merge_output_format': 'mp4',
                'outtmpl': os.path.join(output_dir, f'{safe_title}.%(ext)s'),
                'noplaylist': True,
                'quiet': True,
            }
        # propagate cookies / UA / proxy
        if YT_DLP_COOKIES and os.path.isfile(YT_DLP_COOKIES):
            ydl_opts_fallback['cookiefile'] = YT_DLP_COOKIES
        if YT_DLP_USER_AGENT:
            ydl_opts_fallback['user_agent'] = YT_DLP_USER_AGENT
        if YT_DLP_PROXY:
            ydl_opts_fallback['proxy'] = YT_DLP_PROXY
        if DOWNLOAD_DEBUG:
            _log_info(f"yt_dlp fallback opts: mode={mode} max_h={max_h} cookies={'yes' if 'cookiefile' in ydl_opts_fallback else 'no'}")

        try:
            with yt_dlp.YoutubeDL(ydl_opts_fallback) as ydl:
                ydl.download([url])
        except Exception as dl_err:
            _log_error(f"yt_dlp fallback ошибка скачивания: {dl_err}")
            if DOWNLOAD_DEBUG:
                _log_error(f"opts used: {ydl_opts_fallback}")
            return False

        candidates = glob.glob(os.path.join(output_dir, f'{safe_title}.*'))
        if not candidates:
            candidates = glob.glob(os.path.join(output_dir, '*'))
        if not candidates:
            return False

        if mode == 'audio':
            picked = None
            for c in candidates:
                if os.path.splitext(c)[1].lower() in ('.webm', '.m4a', '.opus', '.aac', '.mp3'):
                    picked = c
                    break
            if not picked:
                picked = candidates[0]
            if picked and find_ffmpeg() and not picked.lower().endswith('.mp3'):
                mp3_target = os.path.join(output_dir, f'{safe_title}.mp3')
                try:
                    convert_to_mp3(find_ffmpeg(), picked, mp3_target)
                    return os.path.exists(mp3_target)
                except Exception as conv_e:
                    _log_warn(f"fallback конвертация в mp3 не удалась: {conv_e}")
                    return os.path.exists(picked)
            return True
        else:
            for c in candidates:
                if os.path.splitext(c)[1].lower() in ('.mp4', '.mkv', '.webm'):
                    return True
            return True
    except Exception as e:
        _log_error(f"download_content неожиданная ошибка: {e}")
        if PYTUBE_VERBOSE:
            traceback.print_exc()
        return False

## Legacy helper placeholders removed: yt_dlp extraction methods no longer needed.
