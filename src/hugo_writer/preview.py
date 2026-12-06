"""A private `hugo server` for the preview pane: drafts and future posts included, rendered in memory."""
import collections
import os
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .site import CONFIG_FILES

# Previews must not count as visits. Hugo's embedded Google Analytics template honours this, and
# the Content-Security-Policy below catches what it can't: a gtag snippet pasted into a layout,
# or any other tracker. Their scripts may load, but fetch / sendBeacon may only reach this
# machine, so no hit leaves it. Only connect-src is locked: scripts, images, fonts and frames
# (YouTube, a CDN) still load as on the real site.
NO_ANALYTICS_ENV = {'HUGO_PRIVACY_GOOGLEANALYTICS_DISABLE': 'true'}
PREVIEW_CSP = "connect-src 'self' http://127.0.0.1:* ws://127.0.0.1:*"
PREVIEW_CONFIG = f'''# Written by hugo-writer for its private preview server; removed when it stops.
[[server.headers]]
  for = "/**"
  [server.headers.values]
    Content-Security-Policy = "{PREVIEW_CSP}"
'''


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class HugoPreview:
    def __init__(self, site, port: int | None = None):
        self.site = site
        self.port = port or free_port()
        self.base = f'http://127.0.0.1:{self.port}'
        self.proc: subprocess.Popen | None = None
        self.log = collections.deque(maxlen=40)
        self.overlay: Path | None = None

    def _config_args(self) -> list[str]:
        """--config: the site's own config file, then ours on top (config/ is still read as usual).

        Our server.headers replace any the site sets for its own `hugo server`; only the preview's.
        """
        fd, name = tempfile.mkstemp(prefix='hugo-writer-preview-', suffix='.toml')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(PREVIEW_CONFIG)
        self.overlay = Path(name)
        own = next((self.site.root / n for n in CONFIG_FILES if (self.site.root / n).is_file()), None)
        return ['--config', ','.join(str(p) for p in (own, self.overlay) if p)]

    def start(self, timeout: float = 120) -> 'HugoPreview':
        cmd = [self.site.hugo, 'server', '--buildDrafts', '--buildFuture', '--renderToMemory',
               # The user may already run their own `hugo server` in this site; don't fight over the lock.
               '--noBuildLock', '--bind', '127.0.0.1', '--port', str(self.port), '--baseURL', 'http://127.0.0.1',
               *self._config_args()]
        self.proc = subprocess.Popen(cmd, cwd=self.site.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding='utf-8', errors='replace', env={**os.environ, **NO_ANALYTICS_ENV})
        threading.Thread(target=self._drain, daemon=True).start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError('hugo server exited:\n' + '\n'.join(self.log))
            try:
                with socket.create_connection(('127.0.0.1', self.port), timeout=0.5):
                    return self
            except OSError:
                time.sleep(0.3)
        self.stop()
        raise RuntimeError(f'hugo server did not start within {timeout:.0f}s:\n' + '\n'.join(self.log))

    def nudge(self, path, delay: float = 1.0):
        """Rewrite a just-created file once hugo watches its new folders.

        A post in a brand-new folder is written before hugo has added that folder to its
        watch list; hugo sees the event but renders nothing until the file changes again.
        """
        def rewrite():
            try:
                path.write_bytes(path.read_bytes())
            except OSError:
                pass
        timer = threading.Timer(delay, rewrite)
        timer.daemon = True
        timer.start()

    def _drain(self):
        for line in self.proc.stdout:
            self.log.append(line.rstrip())

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.overlay:
            self.overlay.unlink(missing_ok=True)
            self.overlay = None
