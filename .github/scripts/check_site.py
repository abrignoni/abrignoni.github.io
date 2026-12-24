"""Checks for abrignoni.github.io. Standard library only.

    python3 .github/scripts/check_site.py files          local files, exits 1 on a problem
    python3 .github/scripts/check_site.py links OUT.md   links, videos and podcast feed

"links" writes a Markdown report and prints dead=N. It only calls a link dead when the
site answers that the page is gone, or YouTube answers that the video is not available.
Blocked, slow and failing sites are listed as "could not check".
"""
import concurrent.futures
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from html.parser import HTMLParser

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PAGES = ('index.html', 'links.html', '404.html')
SITE = 'https://abrignoni.github.io'
AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
         '(KHTML, like Gecko) Chrome/140.0 Safari/537.36')
TIMEOUT = 20


class Page(HTMLParser):
    """Collects ids, outgoing links and local references."""

    def __init__(self, name):
        super().__init__()
        self.ids, self.links, self.refs = [], [], []
        with open(os.path.join(ROOT, name), encoding='utf-8') as handle:
            self.feed(handle.read())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids.append(attrs['id'])
        for key in ('href', 'src', 'data-img'):
            value = attrs.get(key)
            if not value:
                continue
            if tag == 'a' and value.startswith(('http://', 'https://')):
                self.links.append(value)
            elif not re.match(r'[a-z][a-z0-9+.-]*:|//', value, re.I):
                self.refs.append(value)


def read_json(name):
    with open(os.path.join(ROOT, name), encoding='utf-8') as handle:
        return json.load(handle)


def check_files():
    problems = []
    pages = {name: Page(name) for name in PAGES}
    with open(os.path.join(ROOT, 'icons.svg'), encoding='utf-8') as handle:
        icons = set(re.findall(r'\bid="([^"]+)"', handle.read()))

    for name, page in pages.items():
        for value, count in Counter(page.ids).items():
            if count > 1:
                problems.append(f'{name}: id "{value}" is used {count} times')
        for ref in page.refs:
            path, _, anchor = ref.partition('#')
            path = urllib.parse.unquote(path.split('?')[0]).lstrip('/')
            if not path:
                target = 'index.html' if ref.startswith('/') else name
            else:
                target = path
            full = os.path.join(ROOT, target)
            if not os.path.isfile(full) and os.path.isfile(full + '.html'):
                target, full = target + '.html', full + '.html'
            if not os.path.isfile(full):
                problems.append(f'{name}: {ref} does not exist')
            elif anchor and target == 'icons.svg' and anchor not in icons:
                problems.append(f'{name}: icons.svg has no "{anchor}" icon')
            elif anchor and target in pages and anchor not in pages[target].ids:
                problems.append(f'{name}: {ref} points to a missing id')

    for name in ('manifest.json', 'featured.json'):
        try:
            data = read_json(name)
        except ValueError as error:
            problems.append(f'{name}: not valid JSON ({error})')
            continue
        if name != 'featured.json':
            continue
        # site.js leaves out an item that fails one of these, with no message.
        for number, item in enumerate(data.get('items', []), 1):
            if not isinstance(item.get('title'), str) or not item['title'].strip():
                problems.append(f'{name}: item {number} has no title')
            if not str(item.get('url', '')).startswith('https://'):
                problems.append(f'{name}: item {number} needs an https url')
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(item.get('date'))):
                    raise ValueError
                datetime.date.fromisoformat(item['date'])
            except ValueError:
                problems.append(f'{name}: item {number} needs a date as YYYY-MM-DD')

    for problem in problems:
        print('PROBLEM', problem)
    print(f'{len(problems)} problem(s) in the site files')
    return 1 if problems else 0


def request(url, headers=None):
    """Return (status, final url, headers, body start). Network failures raise."""
    query = urllib.request.Request(url, headers={
        'User-Agent': AGENT, 'Accept': '*/*', 'Accept-Language': 'en-US,en;q=0.9', **(headers or {})})
    try:
        with urllib.request.urlopen(query, timeout=TIMEOUT) as reply:
            return reply.status, reply.url, reply.headers, reply.read(2_000_000)
    except urllib.error.HTTPError as error:
        return error.code, error.url, error.headers, b''


def youtube_target(url):
    """The address to ask YouTube about, or None when it is not a video or playlist."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or '').removeprefix('www.').removeprefix('m.')
    query = urllib.parse.parse_qs(parts.query)
    video = None
    if host == 'youtu.be':
        video = parts.path.strip('/').split('/')[0]
    elif host == 'youtube.com':
        match = re.match(r'/(?:shorts|live|embed)/([\w-]+)', parts.path)
        video = match.group(1) if match else query.get('v', [None])[0]
        if not video and query.get('list'):
            return 'https://www.youtube.com/playlist?list=' + query['list'][0]
    return 'https://www.youtube.com/watch?v=' + video if video else None


def check_link(url):
    """Return (state, reason), state being ok, dead or unknown."""
    target = youtube_target(url)
    if target:
        ask = 'https://www.youtube.com/oembed?format=json&url=' + urllib.parse.quote(target, safe='')
        gone = {400: 'YouTube says it does not exist', 403: 'private on YouTube',
                404: 'YouTube says it does not exist'}
    else:
        ask = url.split('#')[0]
        gone = {404: 'page not found (404)', 410: 'page removed (410)'}
    state, reason = 'unknown', ''
    for _ in range(2):  # a second try, so one bad moment does not report a link
        try:
            status = request(ask)[0]
        except Exception as error:  # any network failure means "could not check"
            state, reason = 'unknown', f'no answer ({type(error).__name__})'
            continue
        if 200 <= status < 300:
            return 'ok', ''
        state = 'dead' if status in gone else 'unknown'
        reason = gone.get(status, f'answered {status}')
    return state, reason


def check_podcast():
    """The page reads the feed from the browser, so it must answer directly and allow that."""
    with open(os.path.join(ROOT, 'index.html'), encoding='utf-8') as handle:
        match = re.search(r"fetch\('(https://[^']+\.rss)'\)", handle.read())
    if not match:
        return '', 'unknown', 'no podcast feed address found in index.html'
    url = match.group(1)
    try:
        status, final, headers, body = request(url, {'Origin': SITE})
    except Exception as error:  # any network failure means "could not check"
        return url, 'unknown', f'podcast feed: no answer ({type(error).__name__})'
    if status in (404, 410):
        return url, 'dead', f'podcast feed: answered {status}'
    if status != 200:
        return url, 'unknown', f'podcast feed: answered {status}'
    if final != url:
        return url, 'dead', f'podcast feed: moved to {final}, so the episode count may not load'
    if headers.get('Access-Control-Allow-Origin') not in ('*', SITE):
        return url, 'dead', 'podcast feed: no longer readable from this site'
    if b'<item>' not in body:
        return url, 'dead', 'podcast feed: no episodes found'
    return url, 'ok', ''


def check_links(out):
    where = {}
    for name in PAGES:
        for url in Page(name).links:
            where.setdefault(url, set()).add(name)
    for item in read_json('featured.json').get('items', []):
        where.setdefault(item['url'], set()).add('featured.json')

    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        results = dict(zip(where, pool.map(check_link, where)))
    feed, state, reason = check_podcast()
    where.setdefault(feed, set()).add('index.html')
    results[feed] = (state, reason)

    def lines(wanted):
        return [f'- <{url}> {why} ({", ".join(sorted(where[url]))})'
                for url, (state, why) in sorted(results.items()) if state == wanted]

    dead, unknown = lines('dead'), lines('unknown')
    videos = sum(1 for url in where if youtube_target(url))
    report = [f'Checked {len(results)} links on {datetime.date.today()}, '
              f'{videos} of them YouTube videos or playlists.', '',
              f'**Not working: {len(dead)}**', '', *(dead or ['None.']), '',
              f'<details><summary>Could not check: {len(unknown)}</summary>', '',
              'These sites blocked the check or did not answer. They may be fine in a browser.', '',
              *(unknown or ['None.']), '', '</details>', '']
    with open(out, 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(report))
    print(f'dead={len(dead)}')
    return 0


if __name__ == '__main__':
    if sys.argv[1:] == ['files']:
        sys.exit(check_files())
    if len(sys.argv) == 3 and sys.argv[1] == 'links':
        sys.exit(check_links(sys.argv[2]))
    sys.exit(__doc__)
