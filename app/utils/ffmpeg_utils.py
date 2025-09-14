"""
Утилиты для работы с FFmpeg
"""

import os
import shutil
import subprocess
from typing import Optional
from pathlib import Path

def find_ffmpeg() -> Optional[str]:
    """
    Находит путь к FFmpeg
    
    Returns:
        str: Путь к FFmpeg или None если не найден
    """
    # 1. Проверяем переменную окружения
    env = os.getenv("FFMPEG_PATH")
    if env and os.path.isfile(env):
        return env

    # 2. Проверяем путь (PATH)
    ff = shutil.which("ffmpeg")
    if ff:
        return ff

    # 3. Проверяем общие места Linux
    possible_linux = [
        "/usr/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        os.path.expanduser("~/bin/ffmpeg")
    ]
    for p in possible_linux:
        if os.path.isfile(p):
            return p

    # 4. Проверяем места Windows
    if os.name == 'nt':
        possible_windows = [
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
            # Проверяем в текущей директории
            str(Path(__file__).parent.parent.parent / 'ffmpeg.exe'),
        ]
        for p in possible_windows:
            if os.path.isfile(p):
                return p

    return None

def convert_to_mp3(ffmpeg_path: str, input_path: str, output_path: str, bitrate: str = "320k") -> None:
    """
    Конвертирует аудио/видео файл в MP3
    
    Args:
        ffmpeg_path (str): Путь к FFmpeg
        input_path (str): Путь к входному файлу
        output_path (str): Путь к выходному MP3 файлу
        bitrate (str, optional): Битрейт MP3. По умолчанию "320k".
    
    Raises:
        subprocess.CalledProcessError: Если конвертация не удалась
        Exception: При других ошибках
    """
    try:
        # Конвертируем в MP3 с высоким качеством
        cmd = [
            ffmpeg_path,
            '-i', input_path,
            '-vn',  # отключаем видео
            '-acodec', 'libmp3lame',
            '-ab', bitrate,  # битрейт (напр. 320kbps)
            '-ar', '44100',  # частота дискретизации 44.1kHz
            '-y',  # перезаписываем если существует
            output_path
        ]
        result = subprocess.run(
            cmd,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        
        if result.returncode != 0:
            raise subprocess.CalledProcessError(
                result.returncode,
                cmd,
                result.stdout,
                result.stderr
            )
    except subprocess.CalledProcessError as e:
        print(f"Ошибка конвертации: {str(e)}")
        print(f"STDOUT: {e.stdout}")
        print(f"STDERR: {e.stderr}")
        raise
    except Exception as e:
        print(f"Неожиданная ошибка при конвертации: {str(e)}")
        raise