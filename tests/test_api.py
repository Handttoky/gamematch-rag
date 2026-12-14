import json
import re
import pytest
from fastapi.testclient import TestClient
from server import app
from src.runtime import BUILD
from src.services.match import load_sample


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setenv('GAMEMATCH_DATA_ROOT',str(tmp_path))
    with TestClient(app) as c:
        c.get('/api/bootstrap')
        yield c


def matched(client,**kwargs):
    r=client.post('/api/matches',json={'themes':['adventure'],**kwargs})
    assert r.status_code==200,r.text
    return r.json()['cards']


def test_windows_plain_text_associations_cannot_block_script(client,monkeypatch):
    import mimetypes
    mimetypes.init()
    monkeypatch.setitem(mimetypes.types_map,'.js','text/plain')
    monkeypatch.setitem(mimetypes.types_map,'.css','text/plain')
    monkeypatch.setitem(mimetypes.types_map,'.html','text/plain')
    url='/static/app.js?v='+BUILD
    script=client.get(url)
    assert script.status_code==200
    assert script.headers['content-type']=='text/javascript; charset=utf-8'
    assert script.headers['x-content-type-options']=='nosniff'
    assert script.headers['cache-control']=='no-store'
    assert script.headers['x-gamematch-build']==BUILD
    assert 'async function start' in script.text
    assert client.head(url).headers['content-type']=='text/javascript; charset=utf-8'
    cached=client.get(url,headers={'if-none-match':script.headers['etag']})
    assert cached.status_code==304
    assert cached.headers['content-type']=='text/javascript; charset=utf-8'
    assert client.get('/static/styles.css').headers['content-type']=='text/css; charset=utf-8'
    assert client.get('/static/styles.css').headers['content-type']=='text/css; charset=utf-8'
    assert client.get('/static/missing.js').status_code==404
    assert BUILD in client.get('/').text
    assert client.get('/').headers['content-type'].startswith('text/html')
    assert client.get('/api/bootstrap').json()['build']==BUILD


def test_real_sample_provenance(client):
    data=client.get('/api/bootstrap').json()
    assert data['sample_count']==20 and data['live_count']==0
    games,docs,ed=load_sample()
    assert len(games)==len(docs)==20
    assert all(g.id.startswith('steam-') and g.url.startswith('https://store.steampowered.com/app/') for g in games)
    assert all(not g.release_date for g in games)
    assert all(d.own for d in docs)


def test_blind_payload_does_not_leak_titles_or_images(client):
    cards=matched(client)
    text=json.dumps(cards,ensure_ascii=False).casefold()
    games,_,_=load_sample()
    assert cards and 'cover_url' not in text and 'game_id' not in text and 'steam-' not in text
    for game in games:
        for name in [game.name]+game.aliases:
            assert name.casefold() not in text
    assert all('ticket' in c and 'intro' in c for c in cards)


def test_reveal_save_delete_and_session_isolation(client):
    cards=matched(client,themes=['cozy'])
    assert len(cards)==1
    token=cards[0]['ticket']
    assert client.post('/api/saved',json={'ticket':token}).status_code==409
    game=client.post('/api/reveal',json={'ticket':token}).json()
    assert game['name']=='Stardew Valley'
    assert game['sources']
    response=client.post('/api/saved',json={'ticket':token})
    assert response.json()['count']==1
    assert client.post('/api/saved',json={'ticket':token}).json()['count']==1
    with TestClient(app) as other:
        other.get('/api/bootstrap')
        assert other.get('/api/saved').json()['games']==[]
        assert other.post('/api/reveal',json={'ticket':token}).status_code==404
    assert client.delete('/api/saved/sample/'+game['id']).json()['count']==0


def test_chat_reveal_required_and_histories_separate(client):
    cards=matched(client)
    token=cards[0]['ticket']
    assert client.post('/api/chat',json={'ticket':token,'question':'어떤 게임이야?'}).status_code==409
    game=client.post('/api/reveal',json={'ticket':token}).json()
    reply=client.post('/api/chat',json={'ticket':token,'question':'어떤 게임이야?'}).json()
    assert '[근거 2]' in reply['answer'] and len(reply['sources'])==1
    assert reply['sources'][0]['number']==2
    repeat=client.post('/api/reveal',json={'ticket':token}).json()
    assert len(repeat['history'])==2
    token2=cards[1]['ticket']
    assert client.post('/api/reveal',json={'ticket':token2}).json()['history']==[]


def test_unsupported_question_no_fabrication(client):
    token=matched(client,themes=['cozy'])[0]['ticket']
    client.post('/api/reveal',json={'ticket':token})
    answer=client.post('/api/chat',json={'ticket':token,'question':'차기작 결말과 판매량은?'}).json()
    assert '확인되지' in answer['answer'] and answer['sources']==[]


def test_platform_and_coop_filters(client):
    cards=matched(client,themes=['together'],platform='PC',play_style='coop')
    assert cards
    for c in cards:
        assert 'PC' in c['facts'][0]['value'] and '협동' in c['facts'][1]['value']
    assert matched(client,themes=['cozy'],platform='Switch')==[]


def test_unknown_query_empty_state(client):
    r=client.post('/api/matches',json={'query':'자동차로 축구하는 게임','themes':[]})
    assert r.status_code==200 and r.json()['cards']==[]


def test_common_free_text_constraints(client):
    r=client.post('/api/matches',json={'query':'PC에서 혼자 우주 탐험을 하고 싶어','themes':[]})
    assert r.status_code==200 and r.json()['cards']
    for c in r.json()['cards']:
        assert 'PC' in c['facts'][0]['value'] and '싱글플레이' in c['facts'][1]['value']
    r=client.post('/api/matches',json={'query':'스위치로 우주 탐험','themes':[]})
    assert r.json()['cards']==[]


def test_bad_input_and_cross_origin(client):
    assert client.post('/api/matches',json={'themes':['not-a-theme']}).status_code==422
    assert client.post('/api/matches',json={'query':'x'*701}).status_code==422
    assert client.post('/api/matches',json={},headers={'origin':'https://other.example'}).status_code==403


def test_live_missing_keys_and_no_secret_response(client,monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY','private-test-key')
    monkeypatch.delenv('CHAT_MODEL',raising=False)
    r=client.post('/api/matches',json={'mode':'live'})
    assert r.status_code==409 and 'private-test-key' not in r.text


def test_catalog_selection_and_persistence(client):
    games=client.get('/api/games').json()['games']
    assert len(games)==20
    chosen=client.post('/api/open/sample/'+games[0]['id'],json={}).json()
    assert chosen['game']['id']==games[0]['id']
    assert chosen['ticket']
    client.post('/api/saved',json={'ticket':chosen['ticket']})
    assert client.get('/api/bootstrap').json()['saved_count']==1


def test_security_headers_and_assets(client):
    home=client.get('/')
    assert home.status_code==200 and "frame-ancestors 'none'" in home.headers['content-security-policy']
    assert client.get('/assets/meadow.svg').status_code==200
    assert client.get('/static/app.js').status_code==200
    assert client.get('/api/bootstrap').headers['cache-control']=='no-store'
