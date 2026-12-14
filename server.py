from contextlib import contextmanager
import json
import logging
import os
import secrets
import re
import threading
import time
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Request, Response, HTTPException, Depends
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, Field

from src.config import ROOT, data_dir, read_json, settings, missing_keys
from src.models import Game, SourceDoc
from src.services.match import THEMES, load_sample, sample_matches, blind_card, sample_answer, redact
from src import session as sessions
from src.errors import PublicError, LocalDataError
from src.runtime import BUILD, configuration_issues, require_ai
from src.services.filters import eligible

app=FastAPI(title='GameMatch',docs_url='/api/docs',redoc_url=None)


class WebStaticFiles(StaticFiles):
    """Do not trust Windows registry MIME associations for executable assets."""
    async def get_response(self,path,scope):
        response=await super().get_response(path,scope)
        media={'.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8',
               '.svg':'image/svg+xml','.woff2':'font/woff2','.jpg':'image/jpeg',
               '.jpeg':'image/jpeg','.png':'image/png'}
        suffix=Path(path).suffix.lower()
        if response.status_code in (200,206,304) and suffix in media:
            response.headers['Content-Type']=media[suffix]
        return response


app.mount('/assets',WebStaticFiles(directory=str(ROOT/'web/assets')),name='assets')
app.mount('/static',WebStaticFiles(directory=str(ROOT/'web')),name='static')
lock=threading.RLock()
job_lock=threading.Lock()
match_cache={}

@contextmanager
def job_slot():
    if not job_lock.acquire(blocking=False):
        raise HTTPException(409,'이미 처리 중인 요청이 있어요. 완료될 때까지 기다려 주세요. 추가 AI 호출은 하지 않았어요.')
    try:yield
    finally:job_lock.release()



def identity(request:Request,response:Response):
    token=request.cookies.get('gamematch_session','')
    if len(token)!=43 or not all(c.isalnum() or c in '-_' for c in token):
        token=secrets.token_urlsafe(32)
        response.set_cookie('gamematch_session',token,max_age=60*60*24*30,httponly=True,samesite='strict')
    return token


@app.middleware('http')
async def headers_and_origin(request,call_next):
    if request.method not in ('GET','HEAD','OPTIONS'):
        origin=request.headers.get('origin')
        if origin and origin.rstrip('/')!=str(request.base_url).rstrip('/'):
            return JSONResponse({'error':'다른 사이트에서 보낸 요청은 허용하지 않습니다.'},status_code=403)
    response=await call_next(request)
    response.headers['X-GameMatch-Build']=BUILD
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Referrer-Policy']='strict-origin-when-cross-origin'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' https: data:; style-src 'self'; script-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'self'"
    if request.url.path == '/' or request.url.path.startswith(('/api/', '/static/')):
        response.headers['Cache-Control']='no-store'
    return response


@app.exception_handler(Exception)
async def safe_error(request,error):
    logging.getLogger('gamematch').warning('Request failed: %s',type(error).__name__)
    return JSONResponse({'error':'지금 요청을 처리하지 못했어요. 설정과 연결을 확인한 후 다시 시도해 주세요.'},status_code=500)


@app.exception_handler(PublicError)
async def public_error(request,error):
    return JSONResponse({'error':str(error),'detail':str(error)},status_code=error.status_code)


@app.exception_handler(StarletteHTTPException)
async def request_error(request,error):
    message=error.detail if isinstance(error.detail,str) else '요청을 확인해 주세요.'
    return JSONResponse({'error':message,'detail':message},status_code=error.status_code,headers=error.headers)


@app.exception_handler(RequestValidationError)
async def invalid_input(request,error):
    return JSONResponse({'error':'입력값을 확인해 주세요. 검색은 700자, 질문은 1000자 이내이며 분위기는 최대 3개입니다.'},status_code=422)


def catalog(mode):
    if mode in ('sample','ai'):return load_sample()
    folder=data_dir('live')
    records=[]
    for name,model in [('games.json',Game),('documents.json',SourceDoc)]:
        try:
            raw=read_json(folder/name,[])
            if not isinstance(raw,list):raise ValueError()
            records.append([model.model_validate(row) for row in raw])
        except (ValueError,TypeError):raise LocalDataError(name) from None
    games,docs=records
    return games,docs,{}


@app.get('/')
def home():return FileResponse(ROOT/'web/index.html',media_type='text/html')


@app.get('/api/bootstrap')
def bootstrap(response:Response,sid=Depends(identity)):
    games,docs,_=load_sample()
    data_issue=''
    try:live,live_docs,_=catalog('live')
    except PublicError as error:
        live,live_docs=[],[];data_issue=str(error)
    issues=configuration_issues()
    linked={d.game_id for d in live_docs if d.own}
    return {'build':BUILD,'chat_model':os.getenv('CHAT_MODEL','미설정'),
            'chat_api':os.getenv('CHAT_API','auto'),'embedding_model':os.getenv('EMBEDDING_MODEL','미설정'),
            'brand':'GameMatch','sample_count':len(games),'sample_documents':len(docs),
            'sample_note':'실제 게임의 공식 소개를 확인해 정리한 체험 자료 · 체험 검색은 규칙 기반',
            'live_count':len(live),'live_linked_count':sum(g.id in linked for g in live),
            'live_ready':bool(live and not issues and not data_issue),'live_missing':missing_keys(),'ai_configured':not issues,
            'ai_issues':issues,'data_issue':data_issue,'env_present':(ROOT/'.env').is_file(),
            'themes':[{'id':k,'name':t['name'],'tag':t['tag'],'art':t['art']} for k,t in THEMES.items()],
            'saved_count':len(sessions.saved(sid))}


@app.get('/api/health')
def health():
    return {'ok':True,'build':BUILD,'ai_calls':False}


class MatchRequest(BaseModel):
    mode:Literal['sample','ai','live']='sample'
    query:str=Field(default='',max_length=700)
    themes:list[str]=Field(default_factory=list,max_length=3)
    platform:Literal['any','PC','Mac','Linux','PlayStation','Switch','Xbox']='any'
    play_style:Literal['any','solo','coop']='any'


class BlindIntro(BaseModel):
    headline:str=Field(max_length=60)
    intro:str=Field(max_length=300)


def live_matches(games,docs,request):
    require_ai()
    from src.indexing.store import Store
    from src.services.detective import Detective
    from src.rag.llm import LLM
    from src.collectors.http import PublicError
    if not games:raise HTTPException(409,'IGDB 게임 데이터가 없습니다. 먼저 수집·색인해 주세요.')
    games=[g for g in games if eligible(g,request)]
    if not games:return []
    cfg=settings();llm=LLM();store=Store(data_dir('live'),cfg,'live')
    if not store.counts()['game_meta']:raise HTTPException(409,'색인이 없습니다. python -m src.cli index를 실행해 주세요.')
    theme_query=' '.join(THEMES[t]['name'] for t in request.themes)
    pieces=[request.query,theme_query]
    if request.platform!='any':pieces.append(request.platform)
    if request.play_style!='any':pieces.append('싱글플레이' if request.play_style=='solo' else '협동')
    query=' '.join(pieces).strip() or '다양한 장르의 입문 게임'
    try:
        results,clues=Detective(store,games,llm).search(query)
        output=[]
        for result in results:
            g=result['game']
            ptext=' '.join(g.platforms).casefold()
            pmap={'PC':['pc','windows'],'Mac':['mac'],'Linux':['linux'],'PlayStation':['playstation'],
                  'Switch':['switch'],'Xbox':['xbox']}
            if request.platform!='any' and not any(x in ptext for x in pmap[request.platform]):continue
            mtext=' '.join(g.modes).casefold()
            if request.play_style=='coop' and not any(x in mtext for x in ['co-operative','co-op','협동']):continue
            if request.play_style=='solo' and not any(x in mtext for x in ['single','싱글']):continue
            evidence=result['all_evidence']
            # The verified reason already describes the experience. Do not pay for
            # another generated introduction per game or silently translate facts.
            introduction=' '.join(a.explanation for a in result['assessments'] if a.status=='match')
            editorial={'themes':request.themes or ['adventure'],'headline':'당신이 고른 취향에서 발견한 세계.',
                       'intro':introduction[:300],
                       'eyebrow':'당신의 조건에서 발견한 새로운 세계'}
            reasons=[a.explanation+f' [근거 {a.evidence_number}]' for a in result['assessments'] if a.status=='match']
            output.append({'game':g,'editorial':editorial,'reasons':reasons,'mode':'live',
                           'used':[e.model_dump() for e in evidence]})
        return output[:3]
    except PublicError:raise


@app.post('/api/matches')
def match(body:MatchRequest,sid=Depends(identity)):
    if any(t not in THEMES for t in body.themes):raise HTTPException(422,'선택한 분위기를 확인해 주세요.')
    games,docs,editorial=catalog(body.mode)
    cache_key=(sid,body.model_dump_json(),os.getenv('CHAT_MODEL'),os.getenv('OPENAI_BASE_URL'),
               os.getenv('EMBEDDING_MODEL'),os.getenv('EMBEDDING_BASE_URL'),
               os.getenv('CHAT_API'),os.getenv('CHAT_STRUCTURED_OUTPUT'),str(data_dir(body.mode)),
               tuple((p.stat().st_mtime_ns,p.stat().st_size) if p.exists() else None
                     for p in [data_dir(body.mode)/'games.json',data_dir(body.mode)/'documents.json',ROOT/'config/settings.json']))
    with job_slot():
        cached=match_cache.get(cache_key)
        if cached and time.monotonic()-cached[0]<600:
            return {**cached[1],'cached':True}

        if body.mode=='sample':results=sample_matches(games,editorial,body)
        elif body.mode=='ai':
            require_ai()
            try:
                from src.services.sample_ai import matches
                from src.collectors.http import PublicError
                results=matches(games,docs,body)
            except ImportError:raise HTTPException(409,'AI 패키지가 없습니다. 새 start_windows.bat로 다시 실행해 주세요.') from None
            except PublicError:raise
        else:results=live_matches(games,docs,body)
        cards=[]
        for n,r in enumerate(results[:8],1):
            payload={'editorial':r['editorial'],'reasons':r['reasons'],'used':r.get('used',[])}
            token=sessions.ticket_create(sid,body.mode,r['game'].id,payload)
            cards.append({'ticket':token,**blind_card(r,n)})
        result={'cards':cards,'count':len(cards),'mode':body.mode,
                'message':'취향과 연결되는 게임을 찾았어요.' if cards else '현재 자료에서 조건을 뒷받침할 추천 근거를 확보하지 못했어요. 조건을 바꾸거나 게임 목록에서 직접 살펴보세요.',
                'engine':'curated-rules' if body.mode=='sample' else 'embedding-and-llm','cached':False}
        with lock:
            if len(match_cache)>=128:match_cache.pop(next(iter(match_cache)))
            match_cache[cache_key]=(time.monotonic(),result)
        return result


class TicketRequest(BaseModel):
    ticket:str=Field(max_length=100)


def get_ticket(sid,token,reveal=False):
    record=sessions.ticket_get(sid,token,reveal)
    if not record:raise HTTPException(404,'이 소개 카드를 찾을 수 없어요. 다시 매칭해 주세요.')
    return record


def game_payload(game,mode,editorial,docs,sid):
    own=next((d for d in docs if d.game_id==game.id and d.own),None)
    theme=next((t for t in editorial.get('themes',[]) if t in THEMES),'adventure')
    return {'id':game.id,'mode':mode,'name':game.name,'korean_name':game.aliases[0] if game.aliases else game.name,
            'summary':game.summary+' [근거 1]','genres':game.genres,'platforms':game.platforms,'modes':game.modes,
            'developers':game.developers,'release_date':game.release_date,'url':game.url,'cover_url':game.cover_url,
            'art':THEMES[theme]['art'],'tags':[THEMES[t]['name'] for t in editorial.get('themes',[]) if t in THEMES],
            'saved':any(r['game_id']==game.id and r['mode']==mode for r in sessions.saved(sid)),
            'sources':[{'number':1,'title':game.name+' · 기본 정보','url':game.url,'text':game.text(),
                        'source_type':'게임 메타데이터'}]+([{'number':2,'title':own.title,'url':own.url,
                        'text':own.text,'source_type':own.source_type}] if own else [])}


@app.post('/api/reveal')
def reveal(body:TicketRequest,sid=Depends(identity)):
    ticket=get_ticket(sid,body.ticket,True)
    games,docs,ed=catalog(ticket['mode']);game=next((g for g in games if g.id==ticket['game_id']),None)
    if not game:raise HTTPException(404,'게임 데이터가 변경되었어요. 새로 매칭해 주세요.')
    profile=ticket['payload']['editorial']
    payload=game_payload(game,ticket['mode'],profile,docs,sid)
    if ticket['mode']=='sample':
        payload['reasons']=[r+' [근거 1]' for r in ticket['payload']['reasons'] if '확인' in r]
        payload['reasons'] += ['분위기 분류는 에디터의 해석이에요. 공식 소개와 함께 살펴보고 취향에 맞는지 확인해 보세요. [근거 2]']
    else:
        payload['reasons']=ticket['payload']['reasons'];payload['sources']=ticket['payload']['used'] or payload['sources']
        used_numbers={1}|{int(x) for x in re.findall(r'\[근거\s+(\d+)\]',' '.join(payload['reasons']))}
        payload['sources']=[e for e in payload['sources'] if e['number'] in used_numbers]
    payload['history']=sessions.history(sid,ticket['mode'],game.id)
    return payload


@app.post('/api/saved')
def save_game(body:TicketRequest,sid=Depends(identity)):
    record=get_ticket(sid,body.ticket)
    if not record['revealed']:raise HTTPException(409,'게임을 먼저 공개해 주세요.')
    sessions.save(sid,record['mode'],record['game_id'])
    return {'saved':True,'count':len(sessions.saved(sid))}


@app.get('/api/saved')
def get_saved(sid=Depends(identity)):
    output=[]
    warnings=[]
    for record in sessions.saved(sid):
        try:games,docs,ed=catalog(record['mode'])
        except PublicError as error:
            warnings.append(str(error));continue
        game=next((g for g in games if g.id==record['game_id']),None)
        if game:output.append(game_payload(game,record['mode'],ed.get(game.id,{}),docs,sid))
    return {'games':output,'warnings':list(dict.fromkeys(warnings))}


@app.delete('/api/saved/{mode}/{gid}')
def remove_saved(mode:Literal['sample','ai','live'],gid:str,sid=Depends(identity)):
    sessions.unsave(sid,mode,gid)
    return {'saved':False,'count':len(sessions.saved(sid))}


@app.get('/api/games')
def list_games(mode:Literal['sample','ai','live']='sample',sid=Depends(identity)):
    games,docs,ed=catalog(mode)
    return {'games':[game_payload(g,mode,ed.get(g.id,{}),docs,sid) for g in games]}


@app.post('/api/open/{mode}/{gid}')
def open_game(mode:Literal['sample','ai','live'],gid:str,sid=Depends(identity)):
    games,docs,ed=catalog(mode);game=next((g for g in games if g.id==gid),None)
    if not game:raise HTTPException(404,'게임을 찾을 수 없어요.')
    ticket=sessions.ticket_create(sid,mode,gid,{'editorial':ed.get(gid,{}),'reasons':[],'used':[]})
    payload=reveal(TicketRequest(ticket=ticket),sid)
    return {'ticket':ticket,'game':payload}


class ChatRequest(TicketRequest):
    question:str=Field(min_length=1,max_length=1000)
    refresh_sources:bool=False


@app.post('/api/chat')
def chat(body:ChatRequest,sid=Depends(identity)):
    if not body.question.strip():raise HTTPException(422,'질문을 입력해 주세요.')
    record=get_ticket(sid,body.ticket)
    if not record['revealed']:raise HTTPException(409,'게임 공개 후 질문할 수 있어요.')
    mode,gid=record['mode'],record['game_id']
    if mode!='sample':require_ai()
    games,docs,ed=catalog(mode);game=next((g for g in games if g.id==gid),None)
    if not game:raise HTTPException(404,'게임을 찾을 수 없어요.')
    with job_slot():
        if mode=='sample':result=sample_answer(game,docs,body.question)
        elif mode=='ai':
            try:
                from src.services.sample_ai import sample_store
                from src.rag.llm import LLM
                from src.rag.graph import build_graph
                from src.collectors.http import PublicError
                store=sample_store(games,docs)
                answer=build_graph(store,LLM()).invoke({'game_id':gid,'question':body.question,
                    'history':[{'role':m['role'],'content':m['content']} for m in sessions.history(sid,mode,gid)[-8:]]})
                result={'answer':answer['answer'],'sources':[e.model_dump() for e in answer['used']],
                        'engine':'langgraph-rag-sample-data'}
            except ImportError:raise HTTPException(409,'AI 패키지를 설치한 후 다시 실행해 주세요.') from None
            except PublicError:raise
        else:
            from src.rag.llm import LLM
            from src.rag.graph import build_graph
            from src.indexing.store import Store
            from src.collectors.wiki import Wiki
            from src.collectors.http import PublicError
            try:
                cfg=settings();llm=LLM()
                collected=[d for d in docs if d.game_id==gid]
                source_warning=''
                if body.refresh_sources:
                    wiki=Wiki(data_dir('live'),cfg,llm)
                    collected=wiki.collect(game,body.question,max_selections=1)
                elif not collected:
                    source_warning='이 게임의 외부 설명 문서가 없어 기본 정보에서만 답했습니다. 필요하면 외부 문서 찾기를 선택해 주세요.'
                store=Store(data_dir('live'),cfg,'live')
                all_games,all_docs,_=catalog('live');store.index(all_games,all_docs)
                answer=build_graph(store,llm).invoke({'game_id':gid,'question':body.question,
                    'history':[{'role':m['role'],'content':m['content']} for m in sessions.history(sid,mode,gid)[-8:]]})
                result={'answer':answer['answer'],'sources':[e.model_dump() for e in answer['used']],
                        'engine':'langgraph-rag','own_document_found':any(d.own for d in collected),
                        'source_warning':source_warning,'refreshed_sources':body.refresh_sources}
            except PublicError:raise
        sessions.add_exchange(sid,mode,gid,body.question,result['answer'],result['sources'])
    return result
