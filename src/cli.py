import argparse
import json
import os
import sys
import time
from src.config import settings, data_dir, missing_keys, write_json
from src.services.project import load_data, save_games, statistics
from src.errors import PublicError


def main():
    parser = argparse.ArgumentParser(description='GameMatch 수집·색인·진단')
    sub = parser.add_subparsers(dest='command', required=True)
    collect = sub.add_parser('collect')
    collect.add_argument('--limit', type=int, default=20)
    docs = sub.add_parser('docs')
    docs.add_argument('--limit', type=int, default=20)
    index = sub.add_parser('index')
    index.add_argument('--sample', action='store_true')
    index.add_argument('--batch-size', type=int, choices=range(1, 65), default=None,
                       help='한 번에 임베딩할 텍스트 수(기본 8, 1~64)')
    index.add_argument('--check-only', action='store_true', help='자료와 묶음 설정만 확인(API 호출·DB 변경 없음)')
    sub.add_parser('doctor')
    sub.add_parser('status')
    search = sub.add_parser('search')
    search.add_argument('query')
    search.add_argument('--sample', action='store_true')
    sub.add_parser('graph')
    ev = sub.add_parser('evaluate')
    ev.add_argument('--questions', default='config/evaluation.json')
    ev.add_argument('--execute', action='store_true', help='Run paid evaluation after reviewing the plan')
    ev.add_argument('--resume', action='store_true')
    args = parser.parse_args()
    cfg = settings()
    if args.command == 'doctor':
        keys = ['IGDB_CLIENT_ID','IGDB_CLIENT_SECRET','OPENAI_API_KEY','CHAT_MODEL','EMBEDDING_MODEL','WIKI_USER_AGENT']
        for key in keys:
            value = os.getenv(key)
            ok = bool(value) and (key != 'WIKI_USER_AGENT' or 'YOUR_EMAIL' not in value)
            print(f'{key}: {"설정됨" if ok else "설정 필요"}')
        print('실제 비밀값은 출력하지 않습니다.')
        return
    mode = 'sample' if getattr(args, 'sample', False) else 'live'
    folder = data_dir(mode)
    games, documents = load_data(mode)
    if args.command == 'status':
        print(json.dumps(statistics(games, documents), ensure_ascii=False, indent=2)); return
    if args.command == 'collect':
        from src.collectors.igdb import IGDB
        if not 1 <= args.limit <= 2000:
            raise PublicError('--limit는 1~2000입니다.')
        records = IGDB(folder, cfg).collect(args.limit, print)
        # Merge so a small sample run never destroys a larger existing catalog.
        merged = {g.id:g for g in games}
        merged.update({g.id:g for g in records})
        save_games(list(merged.values()))
        print(f'이번 수집 {len(records)}개 / 전체 메타데이터 {len(merged)}개. 설명 문서 확보는 별도입니다.'); return
    if args.command == 'docs':
        from src.rag.llm import LLM
        from src.collectors.wiki import Wiki
        wiki = Wiki(folder, cfg, LLM())
        failures = []
        linked = {d.game_id for d in documents if d.own}
        targets = [g for g in games if g.id not in linked][:args.limit]
        for game in targets:
            try:
                found = wiki.collect(game, '이 게임의 플레이 방식과 배경을 설명해줘.', print)
                if not any(d.own for d in found):
                    failures.append({'game_id':game.id, 'reason':'자체 문서 미확보'})
            except PublicError as e:
                failures.append({'game_id':game.id,'reason':str(e)})
        write_json(folder / 'collection-failures.json', failures)
        print(json.dumps(statistics(*load_data(mode)), ensure_ascii=False, indent=2)); return
    if args.command == 'index':
        if not games:
            raise PublicError('데이터가 없습니다. collect 또는 --sample를 사용하세요.')
        if args.batch_size is not None:cfg.embedding_batch_size=args.batch_size
        print(f'색인 준비: 게임 {len(games)}개 / 문서 {len(documents)}개 / 묶음 {cfg.embedding_batch_size}개', flush=True)
        if args.check_only:
            print('검사 완료: API 호출과 DB 변경 없이 종료했습니다.'); return
        from src.indexing.store import Store
        print(Store(folder, cfg, 'demo' if mode=='sample' else 'live').index(
            games, documents, progress=lambda message: print(message, flush=True))); return
    if args.command == 'search':
        from src.indexing.store import Store
        from src.services.detective import Detective
        from src.rag.llm import LLM
        results, clues = Detective(Store(folder,cfg,'demo' if mode=='sample' else 'live'), games, None if mode=='sample' else LLM()).search(args.query)
        print(json.dumps({'clues':[c.model_dump() for c in clues], 'candidates':[
            {'game':r['game'].name,'assessments':[a.model_dump() for a in r['assessments']]} for r in results]}, ensure_ascii=False, indent=2)); return
    if args.command == 'graph':
        from src.rag.graph import build_graph
        # Graph structure does not need a database or credentials.
        print(build_graph(None).get_graph().draw_mermaid()); return
    if args.command == 'evaluate':
        from pathlib import Path
        from src.indexing.store import Store
        from src.rag.llm import LLM
        from src.rag.graph import build_graph
        import hashlib
        from src.services.evaluation import validate_questions, evaluate, write_review_markdown
        questions = validate_questions(json.loads(Path(args.questions).read_text('utf-8-sig')),games)
        print(f'평가 계획: 질문 {len(questions)}개, 채팅 최대 {2*len(questions)}회, 검색어 임베딩 최대 {len(questions)}회. MMR 비교는 같은 검색어 벡터 재사용.')
        if not args.execute:
            print('실제 호출 없음. 승인 후 --execute를 지정하세요.');return
        fingerprint=hashlib.sha256(repr((questions,cfg.model_dump(),
            [(g.id,g.text()) for g in games],[d.model_dump() for d in documents],
            [os.getenv(k,'') for k in ('CHAT_MODEL','CHAT_API','CHAT_STRUCTURED_OUTPUT','OPENAI_BASE_URL','EMBEDDING_MODEL','EMBEDDING_BASE_URL')])).encode()).hexdigest()
        report=evaluate(Store(folder,cfg,'live'),LLM(),questions,
            folder/'evaluation-results.json',fingerprint,resume=args.resume)
        write_review_markdown(report,folder/'evaluation-results.md')
        print('실제 비교 응답 저장 완료. 정확성·근거·모름 처리는 사람이 원문과 대조해야 합니다.')


if __name__ == '__main__':
    try:
        main()
    except PublicError as e:
        print(str(e), file=sys.stderr); sys.exit(1)
    except Exception as e:
        print(f'실행 실패({type(e).__name__}). API·모델·네트워크·설정 파일을 확인하세요.', file=sys.stderr)
        sys.exit(1)
