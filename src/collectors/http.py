import hashlib
import time
import requests
from src.config import read_json, write_json
from src.errors import PublicError


class Http:
    def __init__(self, folder, timeout=30, interval=0.3):
        self.folder, self.timeout, self.interval = folder, timeout, interval
        self.session = requests.Session()
        self.last = 0.0
        self.calls = 0
        self.max_attempts = 3

    def request(self, method, url, *, headers=None, params=None, data=None, ttl=86400, cache=True):
        # Credentials are never written into cache keys or files.
        key = hashlib.sha256(repr((method, url, params, data)).encode()).hexdigest()
        path = self.folder / f'{key}.json'
        saved = read_json(path, {}) if cache else {}
        if saved and time.time() - saved.get('time', 0) < ttl:
            return saved['value']
        for attempt in range(self.max_attempts):
            time.sleep(max(0, self.interval - (time.monotonic() - self.last)))
            try:
                self.last = time.monotonic()
                self.calls += 1
                r = self.session.request(method, url, headers=headers, params=params, data=data, timeout=self.timeout)
                if r.status_code == 429 or r.status_code >= 500:
                    if attempt < self.max_attempts - 1:
                        try:
                            delay = min(float(r.headers.get('Retry-After', 2 ** attempt)), 15)
                        except ValueError:
                            delay = 2 ** attempt
                        time.sleep(delay)
                        continue
                if r.status_code >= 400:
                    raise PublicError(f'외부 서비스 HTTP {r.status_code}. 인증·요청 제한을 확인하세요.')
                value = r.json()
                if isinstance(value, dict) and 'error' in value:
                    raise PublicError('외부 문서 서비스가 오류를 반환했습니다. 잠시 후 다시 시도하세요.')
                if cache:
                    write_json(path, {'time': time.time(), 'value': value})
                return value
            except (requests.RequestException, ValueError):
                if attempt == self.max_attempts - 1:
                    raise PublicError('외부 서비스에 연결하지 못했습니다. 네트워크와 설정을 확인하세요.') from None
                time.sleep(2 ** attempt)
        raise PublicError('외부 서비스 재시도 횟수를 초과했습니다.')
