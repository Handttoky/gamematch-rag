import hashlib
import math
import os
import re
from collections import Counter

import chromadb
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.config import read_json, write_json
from src.models import Evidence
from src.collectors.http import PublicError
from src.indexing.batches import EmbeddingBatchError, upsert_changed
from src.indexing.paths import chroma_path
from src.indexing.checkpoint import CheckpointEmbeddings


class DemoEmbeddings:
    """Stable character/token hashing for UI tests; NOT a semantic embedding model."""
    def embed_documents(self, texts):
        result = []
        for text in texts:
            text = text.casefold()
            words = re.findall(r'[a-z0-9]+|[가-힣]+', text)
            tokens = words + [text[i:i+2] for i in range(len(text) - 1) if not text[i:i+2].isspace()]
            vector = [0.0] * 512
            for token, count in Counter(tokens).items():
                n = int.from_bytes(hashlib.sha256(token.encode()).digest()[:4], 'big')
                vector[n % 512] += count
            norm = math.sqrt(sum(x*x for x in vector)) or 1
            result.append([x / norm for x in vector])
        return result

    def embed_query(self, text):
        return self.embed_documents([text])[0]


def number_evidence(items):
    seen, result = set(), []
    for e in items:
        identity = (e.id, e.game_id)
        if identity not in seen:
            seen.add(identity)
            result.append(e.model_copy(update={'number': len(result) + 1}))
    return result


class Store:
    def __init__(self, folder, cfg, mode='live', embeddings=None):
        self.folder, self.cfg = folder, cfg
        paid_embeddings = embeddings is None and mode != 'demo'
        self.progress = None
        if embeddings is None:
            if mode == 'demo':
                embeddings = DemoEmbeddings()
            else:
                key = os.getenv('EMBEDDING_API_KEY') or os.getenv('OPENAI_API_KEY')
                if not key or not os.getenv('EMBEDDING_MODEL'):
                    raise PublicError('임베딩 API 키와 EMBEDDING_MODEL을 .env에 입력하세요.')
                embeddings = OpenAIEmbeddings(model=os.environ['EMBEDDING_MODEL'], api_key=key,
                    base_url=os.getenv('EMBEDDING_BASE_URL') or os.getenv('OPENAI_BASE_URL') or None,
                    request_timeout=45, max_retries=0, check_embedding_ctx_length=False,
                    chunk_size=cfg.embedding_batch_size)
        self.embeddings = embeddings
        self.query_vectors = {}
        signature = ('demo-hash-v1' if mode == 'demo' else
                     f'{os.getenv("EMBEDDING_BASE_URL") or os.getenv("OPENAI_BASE_URL", "")}/{os.getenv("EMBEDDING_MODEL", "custom")}')
        # A different model/endpoint must never silently query an older embedding space.
        existing = read_json(folder / 'embedding-manifest.json', {})
        if existing and (not isinstance(existing,dict) or existing.get('signature') != signature):
            raise PublicError('임베딩 설정이 기존 DB와 다릅니다. 기존 데이터는 보존하고 원래 모델·주소 설정을 확인하거나 별도 복사본에서 검토하세요.')
        try:
            self.client = chromadb.PersistentClient(path=chroma_path(folder / 'chroma'))
            self.meta = self.client.get_or_create_collection('game_meta', metadata={'hnsw:space': 'cosine'})
            self.docs = self.client.get_or_create_collection('game_docs', metadata={'hnsw:space': 'cosine'})
        except Exception:
            raise PublicError('벡터 DB를 열지 못했습니다. GameMatch 서버를 하나만 실행하고 데이터 폴더의 권한과 설치 버전을 확인해 주세요. DB를 자동 삭제하거나 재생성하지 않았습니다.',409) from None
        write_json(folder / 'embedding-manifest.json', {'signature': signature})
        if paid_embeddings:
            self.embeddings = CheckpointEmbeddings(embeddings, folder / 'embedding-checkpoint.sqlite3', signature)

    def counts(self):
        return {'game_meta': self.meta.count(), 'game_docs': self.docs.count()}

    def _upsert(self, collection, ids, texts, metas):
        try:
            upsert_changed(collection, self.embeddings, ids, texts, metas,
                           self.cfg.embedding_batch_size, self.progress)
        except EmbeddingBatchError as error:
            raise PublicError(str(error)) from None

    def index(self, games, documents, progress=None):
        self.progress = progress
        ids = [f'game:{g.id}' for g in games]
        self._upsert(self.meta, ids, [g.text() for g in games],
            [{'game_id': g.id, 'title': g.name, 'url': g.url, 'source_type': '게임 메타데이터', 'license': g.license} for g in games])
        splitter = RecursiveCharacterTextSplitter(chunk_size=self.cfg.chunk_size, chunk_overlap=self.cfg.chunk_overlap)
        for doc in documents:
            if progress:progress(f'설명 문서 색인: {doc.id}')
            self.index_document(doc, splitter)
        # JSON is authoritative: remove sources/games no longer present, without changing stable IDs.
        all_meta = self.meta.get(include=[])
        stale_meta = set(all_meta['ids']) - set(ids)
        if stale_meta:
            self.meta.delete(ids=sorted(stale_meta))
        allowed_docs = {d.id for d in documents}
        indexed = self.docs.get(include=['metadatas'])
        stale_docs = [i for i, m in zip(indexed['ids'], indexed['metadatas']) if m['document_id'] not in allowed_docs]
        if stale_docs:
            self.docs.delete(ids=stale_docs)
        write_json(self.folder / 'index-manifest.json', {'games': len(games), 'documents': len(documents),
            'chunk_size': self.cfg.chunk_size, 'chunk_overlap': self.cfg.chunk_overlap})
        return self.counts()

    def index_document(self, doc, splitter=None):
        """Index one source without pruning other games or documents."""
        splitter = splitter or RecursiveCharacterTextSplitter(chunk_size=self.cfg.chunk_size, chunk_overlap=self.cfg.chunk_overlap)
        chunks = splitter.split_text(doc.text)
        if not chunks:return
        new_ids = [f'{doc.id}:{i}' for i in range(len(chunks))]
        old = set(self.docs.get(where={'document_id': doc.id}, include=[])['ids'])
        self._upsert(self.docs, new_ids, chunks, [{'game_id': doc.game_id, 'document_id': doc.id,
            'title': doc.title, 'url': doc.url, 'source_type': doc.source_type, 'language': doc.language,
            'revision_id': doc.revision_id, 'license': doc.license, 'own': doc.own,
            'chunk_size': self.cfg.chunk_size, 'chunk_overlap': self.cfg.chunk_overlap} for _ in chunks])
        stale = old - set(new_ids)
        if stale:self.docs.delete(ids=sorted(stale))

    @staticmethod
    def _evidence(ids, texts, metas):
        return [Evidence(id=i, game_id=m['game_id'], title=m['title'], url=m['url'],
            text=t, source_type=m['source_type']) for i, t, m in zip(ids, texts, metas)]

    def index_plan(self, games, documents):
        """Read-only changed-text/batch estimate using the current index format."""
        report={'changed_texts':0,'characters':0,'embedding_requests':0,'new_document_chunks':0}
        def inspect(collection, ids, texts, metas):
            size=self.cfg.embedding_batch_size
            for offset in range(0,len(ids),size):
                batch=ids[offset:offset+size]
                old=collection.get(ids=batch,include=['documents','metadatas'])
                previous={i:(t,m) for i,t,m in zip(old['ids'],old['documents'],old['metadatas'])}
                changed=[t for i,t,m in zip(batch,texts[offset:offset+size],metas[offset:offset+size]) if previous.get(i)!=(t,m)]
                report['changed_texts']+=len(changed)
                report['characters']+=sum(map(len,changed))
                report['embedding_requests']+=bool(changed)
        inspect(self.meta,[f'game:{g.id}' for g in games],[g.text() for g in games],
            [{'game_id':g.id,'title':g.name,'url':g.url,'source_type':'게임 메타데이터','license':g.license} for g in games])
        splitter=RecursiveCharacterTextSplitter(chunk_size=self.cfg.chunk_size,chunk_overlap=self.cfg.chunk_overlap)
        for doc in documents:
            chunks=splitter.split_text(doc.text)
            report['new_document_chunks']+=len(chunks)
            inspect(self.docs,[f'{doc.id}:{i}' for i in range(len(chunks))],chunks,
                [{'game_id':doc.game_id,'document_id':doc.id,'title':doc.title,'url':doc.url,
                  'source_type':doc.source_type,'language':doc.language,'revision_id':doc.revision_id,
                  'license':doc.license,'own':doc.own,'chunk_size':self.cfg.chunk_size,
                  'chunk_overlap':self.cfg.chunk_overlap} for _ in chunks])
        return report

    def meta_evidence(self, game_id):
        rows = self.meta.get(ids=[f'game:{game_id}'], include=['documents', 'metadatas'])
        return self._evidence(rows['ids'], rows['documents'], rows['metadatas'])

    def search(self, query, collection='meta', game_id=None, limit=None, game_ids=None):
        coll = self.meta if collection == 'meta' else self.docs
        if not coll.count():
            return []
        limit = limit or self.cfg.top_k
        take = min(coll.count(), limit * self.cfg.mmr_fetch_multiplier if self.cfg.search_type == 'mmr' else limit)
        where = {'game_id': game_id} if game_id else None
        if game_ids is not None:
            if not game_ids:return []
            where={'game_id':{'$in':list(game_ids)}}
        if query not in self.query_vectors:
            try:self.query_vectors[query] = self.embeddings.embed_query(query)
            except Exception as error:
                status=getattr(error,'status_code',None)
                code=f'HTTP {status}' if isinstance(status,int) and 100<=status<=599 else '연결·응답 오류'
                raise PublicError(f'검색어 임베딩 실패 · {code}. 임베딩 모델·키·API 주소를 확인해 주세요. 자동 재시도하지 않았습니다.') from None
        vector = self.query_vectors[query]
        try:
            r = coll.query(query_embeddings=[vector], n_results=take, where=where,
                include=['documents', 'metadatas', 'embeddings'])
        except Exception:
            raise PublicError('벡터 DB 검색에 실패했습니다. 서버를 하나만 실행하고 DB 파일·권한을 확인해 주세요. 데이터 변경이나 자동 재시도는 하지 않았습니다.',409) from None
        records = self._evidence(r['ids'][0], r['documents'][0], r['metadatas'][0])
        if self.cfg.search_type != 'mmr' or len(records) <= limit:
            return records[:limit]
        vectors = r['embeddings'][0]
        def cosine(a, b):
            dot = sum(float(x)*float(y) for x, y in zip(a,b))
            return dot / ((math.sqrt(sum(float(x)**2 for x in a))*math.sqrt(sum(float(x)**2 for x in b))) or 1)
        selected, remaining = [], list(range(len(records)))
        while remaining and len(selected) < limit:
            weight = self.cfg.mmr_lambda
            idx = max(remaining, key=lambda i: weight*cosine(vector,vectors[i]) - (1-weight)*max(
                (cosine(vectors[i],vectors[j]) for j in selected), default=0))
            selected.append(idx); remaining.remove(idx)
        return [records[i] for i in selected]

    def retrieve(self, game_id, query):
        return number_evidence(self.meta_evidence(game_id) + self.search(query, 'docs', game_id, self.cfg.top_k))
