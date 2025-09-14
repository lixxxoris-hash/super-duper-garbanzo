import os
import json
import time
import argparse
import tempfile
import requests
from pathlib import Path

# Allow running as script from repo root without installing as package
import sys
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.utils.youtube_downloader import get_video_info, download_audio, download_video

API_INFO = "http://127.0.0.1:5000/api/info"
API_DOWNLOAD = "http://127.0.0.1:5000/api/download"
API_PROGRESS = "http://127.0.0.1:5000/api/progress/{job_id}"
API_FILE = "http://127.0.0.1:5000/api/file/{job_id}"


def print_header(title: str):
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)


def internal_checks(url: str, workdir: Path):
    print_header("1. INTERNAL FUNCTION CHECKS")
    info = get_video_info(url)
    if not info:
        print("[FAIL] get_video_info returned None")
    else:
        print("[OK] get_video_info:")
        for k, v in info.items():
            print(f"  - {k}: {v}")

    audio_dir = workdir / "audio"
    video_dir = workdir / "video"
    audio_dir.mkdir(parents=True, exist_ok=True)
    video_dir.mkdir(parents=True, exist_ok=True)

    print("\n[TEST] download_audio() -> mp3")
    ok_audio = download_audio(url, str(audio_dir))
    if ok_audio:
        mp3_files = list(audio_dir.glob("*.mp3"))
        if mp3_files:
            print(f"[OK] audio downloaded: {mp3_files[0].name}")
        else:
            print("[WARN] audio path success=True but no .mp3 file found; listing:")
            for f in audio_dir.iterdir():
                print("  *", f.name)
    else:
        print("[FAIL] download_audio returned False")

    print("\n[TEST] download_video() -> mp4")
    ok_video = download_video(url, str(video_dir))
    if ok_video:
        mp4_files = [p for p in video_dir.glob("*.*") if p.suffix.lower() in (".mp4", ".mkv", ".webm")]
        if mp4_files:
            print(f"[OK] video downloaded: {mp4_files[0].name}")
        else:
            print("[WARN] video success=True but no media file found; listing:")
            for f in video_dir.iterdir():
                print("  *", f.name)
    else:
        print("[FAIL] download_video returned False")


def api_checks(url: str, workdir: Path):
    print_header("2. API ENDPOINT CHECKS")
    try:
        r = requests.post(API_INFO, json={"url": url}, timeout=40)
        print(f"[API /info] status={r.status_code}")
        try:
            info_json = r.json()
            print("  keys:", list(info_json.keys()))
        except Exception:
            print("  raw:", r.text[:300])
    except Exception as e:
        print(f"[FAIL] /api/info request failed: {e}")
        return

    for fmt in ("mp3", "mp4"):
        print(f"\n[API /download] Requesting format={fmt}")
        try:
            r = requests.post(API_DOWNLOAD, json={"url": url, "format": fmt}, timeout=40)
        except Exception as e:
            print(f"[FAIL] /api/download error: {e}")
            continue
        if r.status_code != 200:
            print(f"[FAIL] /api/download status={r.status_code} body={r.text[:200]}")
            continue
        try:
            job_id = r.json().get("job_id")
        except Exception:
            print("[FAIL] cannot parse JSON:", r.text[:200])
            continue
        if not job_id:
            print("[FAIL] no job_id returned")
            continue
        print(f"  job_id={job_id}")

        # Poll progress
        final_status = None
        for _ in range(120):  # up to ~120 * 1s = 2 min
            time.sleep(1)
            pr = requests.get(API_PROGRESS.format(job_id=job_id), timeout=20)
            if pr.status_code != 200:
                print(f"  [WARN] progress status={pr.status_code}")
                continue
            try:
                pdata = pr.json()
            except Exception:
                print("  [WARN] non-json progress")
                continue
            status = pdata.get("status")
            prog = pdata.get("progress")
            print(f"  progress: status={status} progress={prog}")
            if status in ("finished", "error"):
                final_status = status
                break
        if final_status != "finished":
            print(f"[FAIL] job {job_id} ended with status={final_status}")
            continue

        # Get file
        try:
            fr = requests.get(API_FILE.format(job_id=job_id), timeout=60)
            if fr.status_code == 200:
                ext = ".mp3" if fmt == "mp3" else ".mp4"
                out_file = workdir / f"api_result_{fmt}{ext}"
                with open(out_file, "wb") as fh:
                    fh.write(fr.content)
                print(f"[OK] downloaded via API -> {out_file.name} size={out_file.stat().st_size/1024:.1f} KB")
            else:
                print(f"[FAIL] /api/file status={fr.status_code}")
        except Exception as e:
            print(f"[FAIL] /api/file request error: {e}")


def main():
    parser = argparse.ArgumentParser(description="Check YouTube download pipeline (internal + API)")
    parser.add_argument("url", help="YouTube video URL")
    parser.add_argument("--api", action="store_true", help="Also test HTTP API endpoints (server must be running)")
    parser.add_argument("--keep", action="store_true", help="Keep temp directory (default deletes)")
    args = parser.parse_args()

    tmp_base = Path(tempfile.mkdtemp(prefix="check_video_"))
    print_header(f"WORKDIR: {tmp_base}")

    try:
        internal_checks(args.url, tmp_base)
        if args.api:
            api_dir = tmp_base / "api"
            api_dir.mkdir(exist_ok=True)
            api_checks(args.url, api_dir)
    finally:
        if not args.keep:
            # best effort cleanup
            import shutil
            try:
                shutil.rmtree(tmp_base)
                print(f"\n[INFO] temp directory removed: {tmp_base}")
            except Exception as ce:
                print(f"[WARN] cannot remove temp directory: {ce}")
        else:
            print(f"[INFO] keeping temp directory: {tmp_base}")


if __name__ == "__main__":
    main()
