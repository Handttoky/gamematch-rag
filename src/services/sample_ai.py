"""Real RAG over the bundled, attributed 20-game sample. Not IGDB collection."""
from src.config import data_dir, settings
from src.indexing.store import Store
from src.rag.llm import LLM
from src.services.match import THEMES
from src.services.filters import eligible


def sample_store(games,docs):
    store=Store(data_dir('sample_ai'),settings(),'live')
    store.index(games,docs)
    return store


def matches(games,docs,request):
    query=' '.join([request.query,*[THEMES[t]['name'] for t in request.themes],
                   '' if request.platform=='any' else request.platform,
                   {'any':'','solo':'싱글플레이','coop':'협동'}[request.play_style]]).strip() or '다양한 게임 추천'
    allowed={g.id:g for g in games if eligible(g,request)}
    if not allowed:return []
    store=sample_store(games,docs)
    from src.services.detective import Detective
    results,_=Detective(store,list(allowed.values()),LLM()).search(query)
    output=[]
    for result in results[:3]:
        matched=[a for a in result['assessments'] if a.status=='match']
        output.append({'game':result['game'],'mode':'ai',
            'editorial':{'themes':request.themes or ['adventure'],'headline':'당신이 고른 취향에서 발견한 세계.',
                'intro':' '.join(a.explanation for a in matched)[:300],
                'eyebrow':'AI가 공식 소개에서 찾은 새로운 플레이'},
            'reasons':[a.explanation+f' [근거 {a.evidence_number}]' for a in matched],
            'used':[e.model_dump() for e in result['all_evidence']]})
    return output
