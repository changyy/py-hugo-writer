"""Videos dropped into the editor: shrink, re-encode as MP4 (H.264 / AAC), strip metadata, with ffmpeg."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

# What a stored video may weigh at most; the bitrate is picked from the length to stay under it.
MAX_STORED = 25 * 1024 * 1024
VIDEO_SUFFIXES = {'.mp4', '.mov', '.m4v', '.webm', '.mkv', '.avi', '.3gp'}
AUDIO_KBPS = 128
VIDEO_KBPS = 3000                                     # plenty for 1280 px; short clips get this


class VideoError(ValueError):
    """Something the user should see: no ffmpeg, not a video, too long to fit."""


def tools(ffmpeg: str = 'ffmpeg') -> tuple[str, str]:
    """ffmpeg and the ffprobe next to it (or on PATH)."""
    path = shutil.which(ffmpeg)
    if path is None:
        raise VideoError(f'cannot find "{ffmpeg}": install ffmpeg (https://ffmpeg.org/download.html) to add videos')
    probe = Path(path).with_name('ffprobe')
    probe = str(probe) if probe.is_file() else shutil.which('ffprobe')
    if probe is None:
        raise VideoError('cannot find ffprobe (it comes with ffmpeg)')
    return path, probe


def probe(ffprobe: str, file: Path) -> dict:
    run = subprocess.run([ffprobe, '-v', 'error', '-print_format', 'json', '-show_format', '-show_streams', str(file)],
                         capture_output=True, text=True)
    info = json.loads(run.stdout or '{}')
    if run.returncode or not any(s.get('codec_type') == 'video' for s in info.get('streams', [])):
        raise VideoError(f'not a video: {file.name}')
    return info


def metadata(info: dict) -> list[str]:
    """What a video carries about where, when, with what and by whom it was taken (as images.metadata)."""
    keys = {k.lower() for k in info.get('format', {}).get('tags', {})}
    for stream in info.get('streams', []):
        keys |= {k.lower() for k in stream.get('tags', {})}
    found = []
    if any('location' in k or 'gps' in k for k in keys):
        found.append('gps')                                     # e.g. com.apple.quicktime.location.ISO6709
    if any(k.endswith(('make', 'model', 'software')) for k in keys):
        found.append('camera')
    if any('creation' in k or k == 'date' for k in keys):
        found.append('time')
    if any(k.endswith(('artist', 'author', 'copyright')) for k in keys):
        found.append('author')
    return found


def scale_filter(max_size: int) -> str:
    # The longer side at most max_size, both sides even (H.264 needs that); never scaled up.
    w = f"if(gte(iw,ih),min({max_size},iw),-2)"
    h = f"if(gte(iw,ih),-2,min({max_size},ih))"
    return f"scale='{w}':'{h}',scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"


def process(data: bytes, filename: str, max_size: int = 1280, strip: bool = True, ffmpeg: str = 'ffmpeg',
            limit: int = MAX_STORED) -> tuple[bytes, str, list[str]]:
    """Return (MP4 bytes, '.mp4', metadata removed).

    Scaled so the longer side is at most `max_size`, re-encoded as H.264 / AAC with the bitrate
    picked from the length so the file stays under `limit`, and the moov atom in front so it
    starts playing before it has all loaded. Location, camera, time and other tags are dropped
    unless strip is False.
    """
    ffmpeg, ffprobe = tools(ffmpeg)
    with tempfile.TemporaryDirectory(prefix='hugo-writer-') as tmp:
        src = Path(tmp) / ('in' + (Path(filename).suffix.lower() or '.mp4'))
        out = Path(tmp) / 'out.mp4'
        src.write_bytes(data)
        info = probe(ffprobe, src)
        found = metadata(info)
        duration = float(info.get('format', {}).get('duration') or 0) or 1.0
        # Bits per second the limit allows, with some room for the container and rate control.
        budget = int(limit * 8 / 1000 / duration * 0.9) - AUDIO_KBPS
        if budget < 150:
            raise VideoError(f'{filename} is too long to fit in {limit // 2**20} MB; trim it first')
        kbps = min(VIDEO_KBPS, budget)
        for _ in range(3):
            cmd = [ffmpeg, '-nostdin', '-v', 'error', '-y', '-i', str(src),
                   '-map', '0:v:0', '-map', '0:a:0?', '-map_chapters', '-1',
                   '-map_metadata', '-1' if strip else '0',
                   '-vf', scale_filter(max_size),
                   '-c:v', 'libx264', '-preset', 'medium', '-crf', '23', '-maxrate', f'{kbps}k', '-bufsize', f'{kbps * 2}k',
                   '-c:a', 'aac', '-b:a', f'{AUDIO_KBPS}k', '-ac', '2',
                   '-movflags', '+faststart']
            if strip:
                cmd += ['-fflags', '+bitexact', '-flags:v', '+bitexact', '-flags:a', '+bitexact']
            run = subprocess.run(cmd + [str(out)], capture_output=True, text=True)
            if run.returncode:
                raise VideoError(f'ffmpeg could not convert {filename}: {run.stderr.strip()[-300:]}')
            if out.stat().st_size <= limit:
                return out.read_bytes(), '.mp4', (found if strip else [])
            kbps = int(kbps * 0.7)
        raise VideoError(f'{filename} does not fit in {limit // 2**20} MB; trim it first')
