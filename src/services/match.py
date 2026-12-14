"""Blind matching: source-backed facts, separate editorial themes, server-held reveal tickets."""
import re
from src.models import Game, SourceDoc
from src.config import ROOT, read_json

THEMES = {
    'cozy': {'name':'느긋한 힐링','tag':'조금 느리게, 나만의 속도로','art':'meadow','color':'#647c51',
             'words':['힐링','편안','느긋','농장','생활','농사','cozy','farming']},
    'adventure': {'name':'낯선 세계 탐험','tag':'지도 밖에서 시작되는 이야기','art':'horizon','color':'#607c8b',
             'words':['탐험','모험','오픈월드','자유','세계','adventure','exploration']},
    'challenge': {'name':'짜릿한 도전','tag':'한 번만 더, 이번에는 할 수 있어','art':'ember','color':'#9a664d',
             'words':['도전','어려운','액션','전투','싸움','로그라이크','보스','action','roguelike']},
    'story': {'name':'이야기 속으로','tag':'엔딩 후에도 남을 한 장면','art':'horizon','color':'#7c6b90',
             'words':['스토리','이야기','서사','선택','rpg','롤플레잉','story']},
    'puzzle': {'name':'생각의 전환','tag':'머릿속에서 불이 켜지는 순간','art':'orbit','color':'#738373',
             'words':['퍼즐','생각','추리','전략','덱','카드','puzzle','strategy']},
    'together': {'name':'함께라서 즐거운','tag':'혼자보다 좋은, 우리라는 플레이','art':'meadow','color':'#bd9464',
             'words':['함께','친구','협동','멀티','여럿','같이','co-op','multiplayer']},
    'space': {'name':'우주로 떠나기','tag':'오늘은 지구를 잠깐 벗어나요','art':'orbit','color':'#627b87',
             'words':['우주','외계','행성','공상과학','sf','space']},
    'survival': {'name':'살아남는 재미','tag':'아무것도 없는 곳에서, 나의 세계를','art':'horizon','color':'#617462',
             'words':['생존','건설','제작','자원','바다','survival','crafting']}
}


def load_sample():
    raw = read_json(ROOT / 'sample/catalog.json', [])
    games = [Game.model_validate(x['game']) for x in raw]
    docs = [SourceDoc.model_validate(x['document']) for x in raw]
    editorial = {x['game']['id']:x['editorial'] for x in raw}
    return games,docs,editorial


def sample_matches(games, editorial, request):
    """Explicit offline rules; not claimed to be semantic LLM inference."""
    query=request.query.casefold()
    inferred = [key for key,t in THEMES.items() if any(w in query for w in t['words'])]
    themes=list(dict.fromkeys(request.themes+inferred))
    want_coop = request.play_style=='coop' or 'together' in themes
    solo_words=['혼자','싱글','single-player','single player']
    want_solo = request.play_style=='solo' or any(w in query for w in solo_words)
    effective_platform=request.platform
    platform_words={'PC':['pc','컴퓨터','윈도우'],'Mac':['mac','맥북'],'Linux':['linux','리눅스'],
                    'Switch':['스위치','switch'],'PlayStation':['플레이스테이션','playstation','플스'],'Xbox':['xbox','엑스박스']}
    if effective_platform=='any':
        mentioned=[p for p,words in platform_words.items() if any(w in query for w in words)]
        if len(mentioned)==1:effective_platform=mentioned[0]
    results=[]
    for game in games:
        profile=editorial.get(game.id,{})
        modes=' '.join(game.modes).casefold()
        if effective_platform!='any' and not any(effective_platform.casefold() == p.casefold() for p in game.platforms):
            continue
        if want_coop and not any(x in modes for x in ['협동','co-operative','co-op','cooperative']):
            continue
        if want_solo and not any(x in modes for x in ['싱글','single']):
            continue
        if themes and not any(t in profile.get('themes',[]) for t in themes):
            continue
        haystack=game.text().casefold()
        recognized_words=[w for t in THEMES.values() for w in t['words'] if w in query]
        title_search=any(n.casefold() in query for n in [game.name]+game.aliases if len(n)>1)
        # Unrecognized text does not become a fabricated match. Explicit form choices can still be honored.
        known_constraints=want_solo or want_coop or effective_platform!='any'
        if query and not recognized_words and not title_search and not request.themes and not known_constraints:
            continue
        score=3*sum(t in profile.get('themes',[]) for t in themes)+sum(w in haystack for w in recognized_words)
        if title_search: score+=10
        reasons=[]
        if effective_platform!='any': reasons.append(f'{effective_platform} 지원 정보가 확인돼요.')
        if want_coop: reasons.append('협동 플레이 지원 정보가 확인돼요.')
        if want_solo: reasons.append('싱글플레이 지원 정보가 확인돼요.')
        matched=[THEMES[t]['name'] for t in themes if t in profile.get('themes',[])]
        if matched: reasons.append('선택한 분위기와 연결되는 소개: '+', '.join(matched))
        if not reasons: reasons.append('새로운 취향을 발견할 수 있도록 준비한 에디터 셀렉션이에요.')
        results.append({'game':game,'editorial':profile,'score':score,'reasons':reasons,'mode':'sample','used':[]})
    results.sort(key=lambda r:(-r['score'],r['game'].id))
    return results


def redact(text, game):
    for name in sorted([game.name]+game.aliases,key=len,reverse=True):
        if name: text=re.sub(re.escape(name),'이 게임',text,flags=re.I)
    return text


def blind_card(result, number):
    g=result['game']; e=result['editorial']
    theme=next((t for t in e.get('themes',[]) if t in THEMES),'adventure')
    return {'number':number,'eyebrow':e.get('eyebrow','당신을 기다리는 새로운 세계'),
            'headline':redact(e.get('headline','아직 만나지 못한, 당신의 다음 게임.'),g),
            'intro':redact(e.get('intro',g.summary[:220]),g),
            'art':THEMES[theme]['art'],'color':THEMES[theme]['color'],
            'tags':[THEMES[t]['name'] for t in e.get('themes',[]) if t in THEMES][:3],
            'facts':[{'label':'플랫폼','value':', '.join(g.platforms) or '미확인'},
                     {'label':'플레이','value':', '.join(g.modes) or '미확인'},
                     {'label':'장르','value':', '.join(g.genres) or '미확인'}],
            'reasons':[redact(r,g) for r in result['reasons']],
            'caption':'제목은 잠깐 비밀. 어떤 경험인지 먼저 만나보세요.'}


def sample_answer(game, docs, question):
    own=next((d for d in docs if d.game_id==game.id and d.own),None)
    meta={'number':1,'title':f'{game.name} · 기본 정보','url':game.url,'source_type':'공식 스토어 기반 메타데이터','text':game.text()}
    source={'number':2,'title':own.title,'url':own.url,'source_type':own.source_type,'text':own.text} if own else None
    q=question.casefold()
    if any(w in q for w in ['추천','어떤','특징','설명','내용','재미']):
        text=game.summary+' [근거 2]' if source else game.summary+' [근거 1]'
        used=[source or meta]
    elif any(w in q for w in ['함께','협동','멀티','혼자','싱글','모드','친구']):
        text='확인된 플레이 모드는 '+', '.join(game.modes)+'입니다. [근거 1]';used=[meta]
    elif any(w in q for w in ['플랫폼','pc','맥','기기','스위치','플스']):
        text='이 체험 자료에서 확인한 플랫폼: '+', '.join(game.platforms)+'. 다른 기기의 지원 여부는 이 자료만으로 확인할 수 없어요. [근거 1]';used=[meta]
    elif any(w in q for w in ['개발','만든']):
        text='개발사: '+', '.join(game.developers)+' [근거 1]';used=[meta]
    elif '장르' in q:
        text='장르: '+', '.join(game.genres)+' [근거 1]';used=[meta]
    elif '출시' in q:
        text='체험 자료의 출시 날짜는 확인되지 않습니다. 원문 스토어에서 해당 플랫폼의 출시일을 확인해 주세요.';used=[]
    else:
        text='현재 체험 자료에서는 확인되지 않아요. 「어떤 게임이야?」, 「협동으로 할 수 있어?」처럼 물어보세요. 실제 AI 연결 모드에서는 수집한 문서를 더 넓게 검색해요.';used=[]
    return {'answer':text,'sources':used,'engine':'source-extract'}
