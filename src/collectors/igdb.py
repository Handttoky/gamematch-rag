import os
from datetime import datetime, timezone
from src.models import Game
from src.collectors.http import Http, PublicError


class IGDB:
    def __init__(self, folder, cfg):
        self.http = Http(folder / 'cache/igdb', cfg.request_timeout)
        self.ttl = cfg.cache_hours * 3600
        cid, secret = os.getenv('IGDB_CLIENT_ID'), os.getenv('IGDB_CLIENT_SECRET')
        if not cid or not secret:
            raise PublicError('IGDB_CLIENT_ID와 IGDB_CLIENT_SECRET을 .env에 입력하세요.')
        token = self.http.request('POST', 'https://id.twitch.tv/oauth2/token',
            params={'client_id': cid, 'client_secret': secret, 'grant_type': 'client_credentials'}, cache=False)
        self.headers = {'Client-ID': cid, 'Authorization': f'Bearer {token["access_token"]}'}

    def collect(self, limit=200, progress=lambda x: None):
        # Stratified by first-release era; rotate age strata instead of only top-rated titles.
        eras = [(0, 631152000), (631152000, 946684800), (946684800, 1262304000),
                (1262304000, 1577836800), (1577836800, int(datetime.now(timezone.utc).timestamp()) + 1)]
        buckets = [[] for _ in eras]
        fields = ('name,alternative_names.name,first_release_date,genres.name,platforms.name,'
                  'themes.name,keywords.name,player_perspectives.name,game_modes.name,'
                  'involved_companies.developer,involved_companies.company.name,summary,storyline,url,websites.url,'
                  'cover.url,screenshots.url')
        per_era = max(4, (limit + len(eras) - 1) // len(eras))
        for i, (start, end) in enumerate(eras):
            for offset in range(0, per_era, 100):
                count = min(100, per_era - offset)
                query = (f'fields {fields}; where first_release_date >= {start} & first_release_date < {end}'
                         f' & summary != null; sort total_rating_count desc; limit {count}; offset {offset};')
                records = self.http.request('POST', 'https://api.igdb.com/v4/games',
                    headers=self.headers, data=query, ttl=self.ttl)
                for g in records:
                    names = lambda key: [x['name'] for x in g.get(key, []) if x.get('name')]
                    buckets[i].append(Game(id=str(g['id']), name=g['name'], aliases=names('alternative_names'),
                        release_date=datetime.fromtimestamp(g['first_release_date'], timezone.utc).date().isoformat(),
                        genres=names('genres'), platforms=names('platforms'), themes=names('themes'),
                        keywords=names('keywords'), perspectives=names('player_perspectives'), modes=names('game_modes'),
                        developers=[x['company']['name'] for x in g.get('involved_companies', [])
                                    if x.get('developer') and x.get('company', {}).get('name')],
                        summary=g.get('summary', ''), storyline=g.get('storyline', ''), url=g.get('url', ''),
                        websites=[x['url'] for x in g.get('websites', []) if x.get('url')],
                        cover_url=('https:' + g['cover']['url'] if g.get('cover',{}).get('url','').startswith('//') else g.get('cover',{}).get('url','')),
                        screenshots=[('https:' + x['url']) if x.get('url','').startswith('//') else x.get('url','') for x in g.get('screenshots',[])],
                        collected_at=datetime.now(timezone.utc).isoformat()))
                progress(f'시대별 수집 {i+1}/{len(eras)}: 현재 {sum(map(len, buckets))}개')
        result, seen = [], set()
        for j in range(max(map(len, buckets), default=0)):
            for b in buckets:
                if j < len(b) and b[j].id not in seen:
                    result.append(b[j]); seen.add(b[j].id)
        return result[:limit]
