"""Comparable, resumable RAG evaluation; never invent human accuracy scores."""
import hashlib
import time
from src.config import read_json, write_json
from src.errors import PublicError
from src.rag.graph import build_graph


def validate_questions(rows, games):
    known={g.id:g for g in games}
    if not isinstance(rows,list) or len(rows)<5:
        raise PublicError('대표 질문 5개 이상이 필요합니다.',409)
    normalized=[]
    for row in rows:
        if not isinstance(row,dict) or row.get('game_id') not in known:
            raise PublicError('평가 질문의 game_id가 실제 게임 목록에 없습니다.',409)
        question=row.get('question','')
        if not isinstance(question,str) or not question.strip() or len(question)>1000:
            raise PublicError('평가 질문은 1~1000자로 입력하세요.',409)
        game=known[row['game_id']]
        normalized.append({'game_id':game.id,'game_name':game.name,
            'question':f'{game.name} (최초 출시일: {game.release_date or "미확인"})에 대한 질문: {question.strip()}'})
    if len({r['question'] for r in normalized})!=len(normalized):
        raise PublicError('서로 다른 대표 질문을 준비하세요.',409)
    return normalized


def compare_search(store, gid, query):
    original=store.cfg.search_type
    output={}
    try:
        for method in ('similarity','mmr'):
            store.cfg.search_type=method
            output[method]=[e.model_dump() for e in store.search(query,'docs',gid)]
    finally:store.cfg.search_type=original
    left={e['id'] for e in output['similarity']};right={e['id'] for e in output['mmr']}
    output['shared_chunks']=len(left & right)
    output['changed_chunks']=len(left ^ right)
    return output


def evaluate(store, llm, questions, output, fingerprint, *, resume=False, progress=None):
    existing=read_json(output,{})
    if existing and not resume:raise PublicError('평가 결과가 이미 있습니다. 검토 후 --resume으로 이어서 실행하세요.',409)
    if existing and existing.get('fingerprint')!=fingerprint:
        raise PublicError('데이터·설정·모델이 바뀌어 이전 평가에 이어 쓸 수 없습니다. 별도 출력 경로를 사용하세요.',409)
    report=existing or {'fingerprint':fingerprint,'status':'running','results':[]}
    by_key={r['key']:r for r in report['results']}
    for question in questions:
        if progress:progress('평가: ' + question['game_name'])
        key=hashlib.sha256(question['question'].encode()).hexdigest()
        row=by_key.get(key)
        if row is None:
            row={**question,'key':key,'accuracy_review':'미검토','citation_review':'미검토',
                 'abstention_review':'미검토','reviewer_notes':''}
            report['results'].append(row)
        # Persist after each successful paid phase. A failed phase stops the run.
        if 'without_rag' not in row:
            start=time.monotonic()
            row['without_rag']=llm.answer('질문에 한국어로 답하라. 모르면 모른다고 말하라.',
                {'question':question['question']})
            row['without_rag_seconds']=round(time.monotonic()-start,3)
            write_json(output,report)
        if 'with_rag' not in row:
            start=time.monotonic()
            result=build_graph(store,llm).invoke({'game_id':question['game_id'],
                'question':question['question'],'history':[]})
            row.update(with_rag=result['answer'],sources=[e.model_dump() for e in result['used']],
                with_rag_seconds=round(time.monotonic()-start,3),
                unsupported_citations=result['unsupported_citations'])
            write_json(output,report)
        if 'search_comparison' not in row:
            row['search_comparison']=compare_search(store,question['game_id'],'\n'+question['question'])
            write_json(output,report)
    report['status']='responses_collected_review_pending'
    write_json(output,report)
    return report


def write_review_markdown(report, path):
    lines=['# RAG 전후 및 MMR 비교 결과','',
        '실제 응답과 근거를 원문과 대조하여 세 평가 항목을 작성한다. 자동으로 정확성 통과를 부여하지 않는다.','']
    for n,row in enumerate(report['results'],1):
        lines += [f'## {n}. {row["game_name"]}', '',row['question'],'',
            '### RAG 미사용','',row.get('without_rag','미실행'),'',
            '### RAG 사용','',row.get('with_rag','미실행'),'',
            f'- 사실 정확성: {row["accuracy_review"]}',f'- 근거 제시: {row["citation_review"]}',
            f'- 모름 처리: {row["abstention_review"]}',f'- 검토 메모: {row["reviewer_notes"] or "미작성"}','']
        for source in row.get('sources',[]):
            lines += [f'근거 {source["number"]}: {source["title"]} ({source["source_type"]})',
                      source['url'],'',source['text'],'']
        comp=row.get('search_comparison',{})
        for method in ('similarity','mmr'):
            lines += [f'### {method} 검색 근거','']
            lines += [f'- {e["id"]}: {e["title"]} / {e["source_type"]}' for e in comp.get(method,[])]
            lines += ['']
    path.write_text('\n'.join(lines),encoding='utf-8')
