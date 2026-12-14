"""Own pages precede selection limits; language candidates share one LLM request."""
import hashlib
from datetime import datetime, timezone
from urllib.parse import urlsplit, unquote

from src.config import ROOT, read_json, write_json
from src.models import SourceDoc, QueryPlan, PageChoice
from src.rag.prompts import QUERY, SELECT


def _load(wiki):
    return {d.id:d for d in (SourceDoc.model_validate(x)
            for x in read_json(wiki.folder/'documents.json', []))}


def _doc(game, lang, page, query, own):
    return SourceDoc(id=f'{game.id}:{lang}:{page["pageid"]}', game_id=game.id,
        title=page['title'], url=page['fullurl'], text=page['extract'], language=lang,
        query=query, collected_at=datetime.now(timezone.utc).isoformat(),
        revision_id=str(page.get('revisions',[{}])[0].get('revid','')), own=own)


def collect_direct(wiki, game):
    docs = _load(wiki)
    override=read_json(ROOT/'config/source-overrides.json',{}).get(game.id,{})
    for doc in docs.values():
        if doc.game_id==game.id and doc.url in override.get('related_only_urls',[]):doc.own=False
    if override:write_json(wiki.folder/'documents.json',[d.model_dump() for d in docs.values()])
    if any(d.game_id == game.id and d.own for d in docs.values()):
        return [d for d in docs.values() if d.game_id == game.id]
    # These are explicit item-to-page mappings supplied with the collected IGDB item,
    # not title guesses. Retain the source link for human identity review.
    for url in override.get('own_urls', game.websites):
        parts = urlsplit(url)
        lang = next((x for x in wiki.cfg.wiki_languages if parts.hostname == f'{x}.wikipedia.org'), None)
        if not lang or not parts.path.startswith('/wiki/'):
            continue
        title = unquote(parts.path[6:]).replace('_',' ')
        result = wiki.api(lang, {'action':'query', 'titles':title, 'redirects':1,
            'prop':'extracts|info|revisions', 'explaintext':1, 'inprop':'url', 'rvprop':'ids'})
        for page in result.get('query',{}).get('pages',[]):
            if page.get('missing') or not page.get('extract','').strip():continue
            doc = _doc(game, lang, page, 'IGDB-linked own page: '+url, True)
            docs[doc.id] = doc
            write_json(wiki.folder/'documents.json', [d.model_dump() for d in docs.values()])
            return [d for d in docs.values() if d.game_id == game.id]
    return [d for d in docs.values() if d.game_id == game.id]


def collect(wiki, game, question, progress, *, max_selections=None):
    collect_direct(wiki, game)
    docs = _load(wiki)
    completed = read_json(wiki.folder/'completed-questions.json', {})
    key = hashlib.sha256(f'{game.id}:{question}'.encode()).hexdigest()
    if key in completed and any(d.game_id == game.id and d.own for d in docs.values()):
        return [d for d in docs.values() if d.game_id == game.id]
    plan = wiki.llm.structured(QueryPlan, QUERY, {'game':game.model_dump(), 'question':question})
    queries = list(dict.fromkeys([game.name]+plan.queries))[:1+wiki.cfg.max_related_queries]
    audit = read_json(wiki.audit_path, [])
    selections = 0
    for query in queries:
        candidates = {}
        pending = []
        # Gather ALL configured languages before spending the single selection call.
        for lang in wiki.cfg.wiki_languages:
            query_key = f'{game.id}:{lang}:{query.casefold().strip()}'
            previous = next((a for a in audit if a['key']==query_key), None)
            if previous and previous.get('accepted') and all(i in docs for i in previous['accepted']):continue
            progress(f'{game.name}: {lang} 문서 후보 검색 중')
            pending.append((lang, query_key))
            for page in wiki.candidates(lang, query):
                candidates[f'{lang}:{page["pageid"]}'] = (lang, page)
        if not candidates:continue
        if max_selections is not None and selections >= max_selections:break
        selections += 1
        choice = wiki.llm.structured(PageChoice, SELECT + '\n후보 ID는 언어:숫자 형식 그대로 반환한다.',
            {'game':game.model_dump(), 'question':question, 'candidates':[
                {'id':pid, 'title':page['title'], 'summary':page.get('extract','')}
                for pid, (lang,page) in candidates.items()]})
        def resolve(pid):
            if pid in candidates:return pid
            matches=[key for key in candidates if key.split(':',1)[1]==pid]
            return matches[0] if len(matches)==1 else ''
        own = resolve(choice.own_page_id)
        related = [resolve(pid) for pid in choice.related_page_ids]
        selected = list(dict.fromkeys(([own] if own else [])+
            [pid for pid in related if pid][:wiki.cfg.max_documents_per_query]))
        accepted = {lang:[] for lang,_ in pending}
        for pid in selected:
            lang, candidate = candidates[pid]
            page = wiki.full_page(lang, str(candidate['pageid']))
            if not page or not page.get('extract','').strip():continue
            page = {**page, 'pageid':candidate['pageid']}
            doc = _doc(game, lang, page, query, pid==own)
            if doc.id in docs and docs[doc.id].own:doc.own=True
            docs[doc.id] = doc
            accepted[lang].append(doc.id)
        write_json(wiki.folder/'documents.json', [d.model_dump() for d in docs.values()])
        for lang, query_key in pending:
            if not accepted[lang]:continue
            allowed={pid for pid,(candidate_lang,_) in candidates.items() if candidate_lang==lang}
            audit.append({'key':query_key,'game_id':game.id,'query':query,'language':lang,
                'candidate_ids':sorted(allowed),'accepted':accepted[lang],
                'rejected':sorted(allowed-set(selected)),
                'own_found':any(docs[i].own for i in accepted[lang]),'reason':choice.reason})
        write_json(wiki.audit_path, audit)
        if max_selections is not None and selections >= max_selections:break
    if any(d.game_id==game.id and d.own for d in docs.values()):
        completed[key]={'queries':queries,'selection_limit':max_selections,
                        'collected_at':datetime.now(timezone.utc).isoformat()}
        write_json(wiki.folder/'completed-questions.json', completed)
    return [d for d in docs.values() if d.game_id==game.id]
