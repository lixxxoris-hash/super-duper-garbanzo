import os
import uuid
import types
from unittest import mock

from app.utils import youtube_downloader as yd
from app.utils.download_manager import DownloadManager

# We will mock pytube.YouTube object

class DummyStream:
    def __init__(self, path, resolution=None, abr=None, progressive=True, is_progressive=True):
        self.default_filename = os.path.basename(path)
        self.resolution = resolution
        self.abr = abr
        self.is_progressive = is_progressive
        self._path = path

    def download(self, output_path=None):
        target = output_path or self._path
        # create a dummy file
        with open(target, 'wb') as f:
            f.write(b'dummy-data')
        return target

class DummyStreams(list):
    def filter(self, **kwargs):
        # naive filter ignoring keys for test simplicity
        return self
    def order_by(self, key):
        return self
    def desc(self):
        return self
    def first(self):
        return self[0] if self else None

class DummyYouTube:
    def __init__(self, url):
        self.title = 'Test Video'
        self.thumbnail_url = 'http://example.com/thumb.jpg'
        self.length = 123
        self.author = 'Author'
        self.views = 456
        # Provide two streams: one audio, one video progressive
        base_dir = os.getcwd()
        self._audio = DummyStream(os.path.join(base_dir, 'audio.mp4'), abr='160kbps')
        self._video = DummyStream(os.path.join(base_dir, 'video.mp4'), resolution='720p')
        self.streams = DummyStreams([self._audio, self._video])

# Patch target

@mock.patch.object(yd, 'YouTube', DummyYouTube)
@mock.patch.object(yd, 'find_ffmpeg', lambda: None)  # skip ffmpeg conversion
def test_download_audio(tmp_path):
    ok = yd.download_audio('https://youtu.be/dummy', output_dir=tmp_path.as_posix())
    assert ok
    files = os.listdir(tmp_path)
    assert any(f.endswith('.mp4') or f.endswith('.mp3') for f in files)

@mock.patch.object(yd, 'YouTube', DummyYouTube)
@mock.patch.object(yd, 'find_ffmpeg', lambda: None)
def test_download_video(tmp_path):
    ok = yd.download_video('https://youtu.be/dummy', output_dir=tmp_path.as_posix(), quality='1080p')
    assert ok
    files = os.listdir(tmp_path)
    assert any(f.endswith('.mp4') for f in files)

@mock.patch.object(yd, 'YouTube', DummyYouTube)
def test_get_video_info():
    info = yd.get_video_info('https://youtu.be/dummy')
    assert info['title'] == 'Test Video'
    assert info['duration'] == 123
