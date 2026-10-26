"""The editor's pure helpers (static/index.html), run in Node: shortcodes and YouTube links."""
import json
import re
import shutil
import subprocess
from importlib import resources

import pytest

needs_node = pytest.mark.skipif(shutil.which('node') is None, reason='node is not installed')


def helpers(*names: str) -> str:
    """The source of top-level functions of the editor page, each up to its closing "}" line."""
    page = resources.files('hugo_writer').joinpath('static/index.html').read_text(encoding='utf-8')
    found = []
    for name in names:
        m = re.search(rf'^function {name}\(.*?^\}}$', page, re.S | re.M)
        assert m, name
        found.append(m.group(0))
    return '\n'.join(found)


def run(code: str, calls: dict[str, str]):
    script = code + '\nconsole.log(JSON.stringify({' + ','.join(f'{json.dumps(k)}: {v}' for k, v in calls.items()) + '}));'
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


@needs_node
def test_shortcodes_lose_the_escapes_toast_ui_adds():
    md = ('a\\_b\n\n{{< youtube a\\_B-c\\*d >}}\n\n{{< video src="x\\_y.mp4" >}}\n\n'
          '```\n{{< k a\\_b >}}\n```\n\n`{{< k a\\_b >}}`\n\n{{% note "a\\_b" %}}')
    out = run(helpers('unescapeShortcodes'), {'md': f'unescapeShortcodes({json.dumps(md)})'})['md']
    assert out == ('a\\_b\n\n{{< youtube a_B-c*d >}}\n\n{{< video src="x_y.mp4" >}}\n\n'
                   '```\n{{< k a\\_b >}}\n```\n\n`{{< k a\\_b >}}`\n\n{{% note "a_b" %}}')


@needs_node
def test_youtube_links():
    links = {
        'https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s': 'dQw4w9WgXcQ',
        'https://youtu.be/ab_cdEFgh-1?si=xyz': 'ab_cdEFgh-1',
        'https://m.youtube.com/shorts/ab_cdEFgh-1': 'ab_cdEFgh-1',
        'https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ': 'dQw4w9WgXcQ',
        '  dQw4w9WgXcQ ': 'dQw4w9WgXcQ',
        'https://vimeo.com/123': None,
        'https://youtube.com/watch?v=x"><script>': None,
        'not a link': None,
    }
    out = run(helpers('youtubeId'), {str(i): f'youtubeId({json.dumps(url)})' for i, url in enumerate(links)})
    assert [out[str(i)] for i in range(len(links))] == list(links.values())


@needs_node
def test_shortcode_arguments():
    args = {'abc': 'abc', 'id="a_b"': 'a_b', 'src="my clip.mp4"': 'my clip.mp4', '"/images/x.mp4"': '/images/x.mp4',
            'class="x" src=a.mp4': 'a.mp4'}
    out = run(helpers('shortcodeArg'), {str(i): f'shortcodeArg({json.dumps(a)}, {json.dumps("id" if i < 2 else "src")})'
                                        for i, a in enumerate(args)})
    assert [out[str(i)] for i in range(len(args))] == list(args.values())
