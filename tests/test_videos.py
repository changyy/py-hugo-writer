import json
import shutil
import subprocess

import pytest

from hugo_writer.videos import VideoError, process, tools

needs_ffmpeg = pytest.mark.skipif(shutil.which('ffmpeg') is None or shutil.which('ffprobe') is None,
                                  reason='ffmpeg is not installed')


def phone_video(tmp_path, size='1920x1080', seconds=2):
    """A .mov with sound and the tags a phone writes: where, when, which camera."""
    path = tmp_path / 'IMG_0001.MOV'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=size={size}:rate=30:duration={seconds}',
                    '-f', 'lavfi', '-i', f'sine=duration={seconds}', '-c:v', 'libx264', '-c:a', 'aac',
                    '-metadata', 'location=+25.0330+121.5654/', '-metadata', 'creation_time=2026-10-17T09:30:00Z',
                    '-metadata', 'com.apple.quicktime.make=Apple', '-movflags', 'use_metadata_tags', str(path)], check=True)
    return path.read_bytes()


def probe(tmp_path, data):
    path = tmp_path / 'out.mp4'
    path.write_bytes(data)
    run = subprocess.run(['ffprobe', '-v', 'error', '-print_format', 'json', '-show_format', '-show_streams', str(path)],
                         capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


@needs_ffmpeg
def test_videos_are_scaled_re_encoded_and_cleaned(tmp_path):
    data, ext, removed = process(phone_video(tmp_path), 'IMG_0001.MOV', 1280)
    info = probe(tmp_path, data)
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    assert ext == '.mp4' and removed == ['gps', 'camera', 'time']
    assert video['codec_name'] == 'h264' and (video['width'], video['height']) == (1280, 720)
    assert any(s['codec_type'] == 'audio' for s in info['streams'])
    tags = ' '.join(info['format'].get('tags', {})).lower()
    assert 'location' not in tags and 'creation' not in tags and 'make' not in tags


@needs_ffmpeg
def test_portrait_videos_are_limited_by_their_longer_side(tmp_path):
    data, _, _ = process(phone_video(tmp_path, '720x1280', 1), 'v.mov', 640)
    video = next(s for s in probe(tmp_path, data)['streams'] if s['codec_type'] == 'video')
    assert (video['width'], video['height']) == (360, 640)


@needs_ffmpeg
def test_videos_too_long_for_the_limit_are_refused(tmp_path):
    with pytest.raises(VideoError, match='too long'):
        process(phone_video(tmp_path, '320x240', 2), 'v.mov', limit=20_000)


@needs_ffmpeg
def test_non_videos_are_rejected():
    with pytest.raises(VideoError, match='not a video'):
        process(b'not a video', 'x.mp4')


def test_a_missing_ffmpeg_is_explained():
    with pytest.raises(VideoError, match='install ffmpeg'):
        tools('no-such-ffmpeg-here')
