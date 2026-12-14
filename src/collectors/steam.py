"""Official store descriptions from a game's explicit IGDB Steam link."""
import hashlib
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit

from src.models import SourceDoc
from src.errors import PublicError
from src.collectors.http import Http


class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'):self.hidden+=1
        if tag in ('p','br','li','h1','h2','h3','div'):self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('script','style'):self.hidden=max(0,self.hidden-1)
        if tag in ('p','li','div'):self.parts.append('\n')

    def handle_data(self, value):
        if not self.hidden:self.parts.append(value)


def app_id(game):
    for url in game.websites:
        parts=urlsplit(url)
        match=re.match(r'^/app/(\d+)(?:/|$)',parts.path)
        if parts.hostname=='store.steampowered.com' and match:return match.group(1)
    return None


def from_payload(game, payload, collected_at, language='ko'):
    expected=app_id(game)
    if not expected or str(payload.get('steam_appid'))!=expected or payload.get('type')!='game':
        raise PublicError('Steam 문서의 앱 ID·종류가 게임 링크와 일치하지 않습니다.',409)
    parser=TextParser()
    parser.feed(payload.get('detailed_description') or payload.get('about_the_game') or '')
    text='\n'.join(line.strip() for line in ''.join(parser.parts).splitlines() if line.strip())
    if not text:raise PublicError('Steam 공식 소개 본문이 비어 있습니다.',409)
    return SourceDoc(id=f'{game.id}:steam:{expected}',game_id=game.id,
        title=payload['name']+' · Steam 공식 소개',url=f'https://store.steampowered.com/app/{expected}/',
        text=text,language=language,source_type='Steam 공식 소개 (JSON API)',
        query='IGDB-linked Steam app '+expected,collected_at=collected_at,
        revision_id='sha256:'+hashlib.sha256(text.encode()).hexdigest(),own=True,
        license='Copyright respective publisher/developer. Steam site terms: https://store.steampowered.com/legal/ ; not an open license.')


class Steam:
    def __init__(self, folder, cfg):
        self.http=Http(folder/'cache/steam', cfg.request_timeout, 1.0)

    def collect(self, game):
        aid=app_id(game)
        if not aid:return None
        result=self.http.request('GET','https://store.steampowered.com/api/appdetails',
            params={'appids':aid,'l':'korean'},headers={'User-Agent':'GameMatch/1.0'})
        record=result.get(aid,{})
        if not record.get('success'):raise PublicError('Steam 공식 소개를 제공받지 못했습니다.',409)
        return from_payload(game,record['data'],datetime.now(timezone.utc).isoformat())
