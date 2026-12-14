"""Local launcher: reserve our own port before opening the browser."""
import argparse
import os
from pathlib import Path
import socket
import threading
import time
import webbrowser
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

import uvicorn
from src.runtime import BUILD

ROOT = Path(__file__).resolve().parent


def verify_browser_assets(url):
    parts=urlsplit(url)
    base=f'{parts.scheme}://{parts.netloc}'
    for path,allowed in [('/static/app.js',{'text/javascript','application/javascript'}),
                         ('/static/styles.css',{'text/css'})]:
        with urlopen(Request(base+path+'?build='+BUILD,method='HEAD'),timeout=5) as response:
            if (response.status!=200 or response.headers.get_content_type() not in allowed
                    or response.headers.get('X-GameMatch-Build')!=BUILD):
                raise RuntimeError('Wrong static asset Content-Type: '+path)


def reserve_port(preferred):
    for port in range(preferred, min(preferred + 50, 65536)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == 'nt':
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(('127.0.0.1', port))
            sock.listen(128)
            return sock
        except OSError:
            sock.close()
    raise RuntimeError('No free local port. Close an old server and try again.')


def open_when_ready(server, url, done):
    while not done.wait(.15):
        if server.started:
            try:
                verify_browser_assets(url)
            except Exception:
                print('Static asset check failed. Browser was not opened. Check the project folder and server.py.',flush=True)
                return
            webbrowser.open(url)
            return


def main():
    parser = argparse.ArgumentParser(description='GameMatch local server')
    parser.add_argument('--port', type=int, default=8875)
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--env-file', type=Path, help='Optional private .env location')
    parser.add_argument('--advanced', action='store_true', help='Use the verified advanced data copy')
    args = parser.parse_args()
    if args.env_file:
        if not args.env_file.is_file():parser.error('--env-file does not exist')
        from dotenv import load_dotenv
        load_dotenv(args.env_file, encoding='utf-8-sig', override=True)
    submission = ROOT/'data/submission/live'
    if args.advanced or (submission/'completion-verification.json').is_file():
        import json
        folder=submission if (submission/'completion-verification.json').is_file() else ROOT/'data/advanced/live'
        result=folder/'advanced-index-result.json'
        if not result.is_file():parser.error('Advanced indexing is not complete. Review docs/advanced-call-plan.json first.')
        verified = (json.loads((folder/'completion-verification.json').read_text('utf-8'))['prepared_hash']
                    if folder==submission else json.loads((folder/'prepared-manifest.json').read_text('utf-8'))['hash'])
        if json.loads(result.read_text('utf-8'))['prepared_hash'] != verified:
            parser.error('Advanced data/index version mismatch')
        os.environ['GAMEMATCH_DATA_ROOT']=str(folder.parent)
    if not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    required = ['web/index.html', 'web/app.js', 'web/styles.css', 'sample/catalog.json', 'src/config.py']
    missing = [p for p in required if not (ROOT / p).is_file()]
    if missing:
        raise SystemExit('Incomplete project. Extract the entire ZIP first. Missing: ' + ', '.join(missing))
    page = (ROOT / 'web/index.html').read_text('utf-8')
    if BUILD not in page:
        raise SystemExit('Old web folder detected. Extract the entire updated ZIP into a new folder.')
    # Absolute import root: never accidentally load an app from another directory.
    import sys
    sys.path.insert(0, str(ROOT))
    sock = reserve_port(args.port)
    port = sock.getsockname()[1]
    url = f'http://127.0.0.1:{port}/?build={BUILD}'
    print(f'\nGameMatch {BUILD}\nProject: {ROOT}\n.env: {"FOUND" if (ROOT / ".env").is_file() else "MISSING (demo still works)"}', flush=True)
    print('Data: '+os.getenv('GAMEMATCH_DATA_ROOT',str(ROOT/'data')),flush=True)
    if port != args.port:
        print(f'Port {args.port} is occupied. Using {port}; the old server is left untouched.', flush=True)
    server = uvicorn.Server(uvicorn.Config('server:app', host='127.0.0.1', port=port, log_level='info'))
    done = threading.Event()
    if args.open:
        threading.Thread(target=open_when_ready, args=(server, url, done), daemon=True).start()
    print(f'Open: {url}\nKeep this window open. Stop: Ctrl+C\n', flush=True)
    try:
        server.run(sockets=[sock])
    finally:
        done.set()
        sock.close()


if __name__ == '__main__':
    main()
