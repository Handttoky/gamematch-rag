import re
from src.models import Clues, Clue, Assessment, CandidateAssessment, SearchAssessment
from src.indexing.store import number_evidence
from src.rag.prompts import EXTRACT, ASSESS

LABELS = {'match': '일치', 'mismatch': '불일치', 'unknown': '미확인'}


def verify_assessments(raw, clues, evidence):
    """Only exact quoted, same-game evidence may substantiate a clue assessment."""
    by_number = {e.number: e for e in evidence}
    output = []
    for clue in clues:
        a = next((a for a in raw if a.clue == clue.text), None)
        if not a:
            a = Assessment(clue=clue.text, status='unknown', explanation='자료에서 확인되지 않음')
        e = by_number.get(a.evidence_number)
        if a.status != 'unknown' and (not e or not a.quote.strip() or a.quote not in e.text):
            a = Assessment(clue=clue.text, status='unknown', explanation='판정 근거를 검증하지 못함')
        if a.status == 'unknown':
            a = a.model_copy(update={'evidence_number': 0, 'quote': ''})
        output.append(a)
    return output


class Detective:
    def __init__(self, store, games, llm=None):
        self.store, self.games, self.llm = store, {g.id: g for g in games}, llm

    def extract(self, query):
        if self.llm:
            return self.llm.structured(Clues, EXTRACT, {'input': query}).clues[:8]
        # Deliberately small rule-based demo vocabulary, not production NLP.
        terms = ['블록', '건축', '집', '좀비', '농장', '우주', '퍼즐', '동물', '레이싱', '추리',
                 '탑다운', '1인칭', '횡스크롤', '협동', '싱글플레이', '턴제', '실시간', 'PC', '콘솔']
        clues = [Clue(text=t, certainty='uncertain', kind='other') for t in terms if t.casefold() in query.casefold()]
        return clues[:8] or [Clue(text=query[:150])]

    def search(self, query, clues=None):
        clues = self.extract(query) if clues is None else clues
        hits = self.store.search(query, limit=self.store.cfg.candidate_pool,
                                 **({'game_ids':list(self.games)} if self.llm else {}))
        evidence_by_game = {}
        raw_by_game = {}
        if self.llm:
            # One bounded comparison instead of a paid request for each game.
            # Preserve all extracted conditions, including later hard exclusions.
            for hit in hits[:5]:
                if hit.game_id in self.games and hit.game_id not in evidence_by_game:
                    evidence_by_game[hit.game_id] = [e.model_copy(update={'text':e.text[:1800]})
                        for e in self.store.retrieve(hit.game_id, query)[:3]]
            if evidence_by_game:
                raw = self.llm.structured(SearchAssessment, ASSESS +
                    '\n각 후보 안에 있는 evidence만 사용한다. 설명과 인용은 각각 80자 이내로 간결하게 쓴다.',
                    {'clues':[c.model_dump() for c in clues],
                     'candidates':[{'game_id':gid,'evidence':[e.model_dump() for e in evidence]}
                                   for gid,evidence in evidence_by_game.items()]})
                raw_by_game = {c.game_id:c for c in raw.candidates if c.game_id in evidence_by_game}
        result = []
        for hit in hits:
            game = self.games.get(hit.game_id)
            if not game:
                continue
            if self.llm and game.id not in evidence_by_game:continue
            evidence = evidence_by_game[game.id] if self.llm else self.store.retrieve(game.id, query)
            if self.llm:
                assessment = raw_by_game.get(game.id, CandidateAssessment(game_id=game.id))
                checked = verify_assessments(assessment.assessments, clues, evidence)
            else:
                checked = []
                for c in clues:
                    if c.text == '좀비' and '좀비는 등장하지 않는다' in hit.text:
                        checked.append(Assessment(clue=c.text, status='mismatch', evidence_number=1,
                            quote='좀비는 등장하지 않는다', explanation='데모 설명에 명시됨')); continue
                    text = c.text
                    if text in hit.text and text not in ('미확인',):
                        checked.append(Assessment(clue=text, status='match', evidence_number=1,
                            quote=text, explanation='데모 메타데이터에 기록됨'))
                    else:
                        checked.append(Assessment(clue=text, status='unknown', explanation='자료에서 확인되지 않음'))
                checked = verify_assessments(checked, clues, evidence)
            matches = sum(a.status == 'match' for a in checked)
            certain_bad = any(a.status != 'match' and c.certainty == 'certain' for a,c in zip(checked, clues))
            if matches == 0 or certain_bad:
                continue
            strict = all(a.status == 'match' for a,c in zip(checked,clues) if c.certainty == 'certain')
            used_ids = {a.evidence_number for a in checked if a.evidence_number}
            result.append({'game': game, 'assessments': checked,
                'evidence': [e for e in evidence if e.number in used_ids], 'all_evidence': evidence,
                'matches': matches, 'strict': strict})
        result.sort(key=lambda x: (x['strict'], x['matches'], -sum(a.status=='mismatch' for a in x['assessments'])), reverse=True)
        return result[:5], clues

    @staticmethod
    def followup(candidates, asked):
        # Field values come from candidate metadata, never an invented visual detail.
        fields = [('perspectives', '화면을 어떤 시점에서 봤나요?'), ('modes', '어떤 플레이 방식이 기억나나요?'),
                  ('platforms', '어떤 기기에서 플레이했나요?'), ('genres', '어떤 장르였나요?')]
        for field, question in fields:
            if field in asked:
                continue
            options = sorted({v for c in candidates for v in getattr(c['game'], field)})
            signatures = {tuple(sorted(getattr(c['game'],field))) for c in candidates}
            if len(options) > 1 and len(signatures) > 1:
                return {'field': field, 'question': question, 'options': options + ['모르겠어요']}
        return None
