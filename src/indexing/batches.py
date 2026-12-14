"""Bounded, resumable embedding writes with credential-safe diagnostics."""


class EmbeddingBatchError(RuntimeError):
    pass


def upsert_changed(collection, embeddings, ids, texts, metas, batch_size=8, progress=None):
    if not 1 <= batch_size <= 64:
        raise ValueError('batch_size must be between 1 and 64')
    report = progress or (lambda message: None)
    label = collection.name
    for offset in range(0, len(ids), batch_size):
        batch_ids = ids[offset:offset + batch_size]
        old = collection.get(ids=batch_ids, include=['documents', 'metadatas'])
        previous = {i: (t, m) for i, t, m in zip(old['ids'], old['documents'], old['metadatas'])}
        changed = [(i, t, m) for i, t, m in
                   zip(batch_ids, texts[offset:offset + batch_size], metas[offset:offset + batch_size])
                   if previous.get(i) != (t, m)]
        if not changed:
            continue
        changed_ids, part, changed_metas = map(list, zip(*changed))
        report(f'{label}: {offset + 1}~{offset + len(batch_ids)}/{len(ids)} 중 '
               f'변경 {len(part)}개 · {sum(map(len, part))}자 임베딩 요청')
        try:
            vectors = embeddings.embed_documents(part)
        except Exception as error:
            status = getattr(error, 'status_code', None)
            code = f'HTTP {status}' if isinstance(status, int) and 100 <= status <= 599 else '상태 코드 없음'
            if status in (401, 403):
                hint = '임베딩 키와 모델 이용 권한을 확인하세요.'
            elif status == 404:
                hint = '임베딩 모델명과 API 기본 주소를 확인하세요.'
            elif status == 429:
                hint = '크레딧 또는 요청 한도를 확인하세요.'
            elif isinstance(status, int) and status >= 500:
                hint = 'GMS 또는 연결된 임베딩 서비스의 서버 오류입니다. 반복 실행을 멈추고 서비스 상태를 확인하세요.'
            else:
                hint = '임베딩 연결 또는 응답 형식을 확인하세요.'
            # Never print exception text, request bodies, URLs, or headers.
            raise EmbeddingBatchError(
                f'임베딩 단계 실패 · {code} · {label} · 입력 {len(part)}개. {hint} '
                '이전에 저장된 묶음은 유지됩니다. 자동 재시도하지 않았습니다.') from None
        if len(vectors) != len(part) or any(not vector for vector in vectors):
            raise EmbeddingBatchError('임베딩 응답의 벡터 수 또는 내용이 잘못되어 현재 묶음을 저장하지 않았습니다.')
        collection.upsert(ids=changed_ids, documents=part, embeddings=vectors, metadatas=changed_metas)
        report(f'{label}: {len(part)}개 저장 완료')
