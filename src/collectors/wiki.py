import os
from src.collectors.http import Http, PublicError


class Wiki:
    def __init__(self, folder, cfg, llm):
        agent = os.getenv('WIKI_USER_AGENT', '')
        if not agent or 'YOUR_EMAIL' in agent:
            raise PublicError('외부 문서 새로 찾기는 WIKI_USER_AGENT에 연락처 설정이 필요합니다. 저장된 문서로 질문하려면 새로 찾기를 해제해 주세요.',409)
        self.folder, self.cfg, self.llm = folder, cfg, llm
        self.http = Http(folder / 'cache/wiki', cfg.request_timeout, 0.5)
        self.headers = {'User-Agent': agent}
        self.audit_path = folder / 'selection-audit.json'

    def api(self, lang, params):
        return self.http.request('GET', f'https://{lang}.wikipedia.org/w/api.php', headers=self.headers,
            params={'format': 'json', 'formatversion': 2, **params}, ttl=self.cfg.cache_hours * 3600)

    def candidates(self, lang, query):
        result = self.api(lang, {'action': 'query', 'generator': 'search', 'gsrsearch': query,
            'gsrnamespace': 0, 'gsrlimit': 5, 'prop': 'extracts|info', 'exintro': 1,
            'explaintext': 1, 'exchars': 1500, 'inprop': 'url'})
        return [p for p in result.get('query', {}).get('pages', []) if not p.get('missing')]

    def full_page(self, lang, page_id):
        result = self.api(lang, {'action': 'query', 'pageids': page_id,
            'prop': 'extracts|info|revisions', 'explaintext': 1, 'inprop': 'url', 'rvprop': 'ids'})
        pages = result.get('query', {}).get('pages', [])
        return pages[0] if pages and not pages[0].get('missing') else None

    def collect(self, game, question, progress=lambda x: None, *, max_selections=None):
        from src.collectors.wiki_flow import collect
        return collect(self, game, question, progress, max_selections=max_selections)

    def collect_direct(self, game):
        """Fetch the item pages linked by IGDB, without any model calls."""
        from src.collectors.wiki_flow import collect_direct
        return collect_direct(self, game)
