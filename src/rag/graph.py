import re
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from src.rag.prompts import GENERATE


class QAState(TypedDict, total=False):
    game_id: str
    question: str
    history: list[dict]
    evidence: list
    answer: str
    used: list
    unsupported_citations: bool


def cited_evidence(answer, evidence):
    ids = {int(x) for x in re.findall(r'\[근거\s+(\d+)\]', answer)}
    valid = {e.number for e in evidence}
    if ids - valid:
        # Reject whole malformed answer instead of hiding unsupported references.
        return '인용 검증에 실패했습니다. 수집한 자료에서는 확인되지 않습니다.', [], True
    return answer, [e for e in evidence if e.number in ids], False


def build_graph(store, llm=None):
    def retrieve(state):
        # Include history only as search context; evidence always filtered to selected game.
        context = ' '.join(x['content'] for x in state.get('history', [])[-4:] if x['role'] == 'user')
        return {'evidence': store.retrieve(state['game_id'], context + '\n' + state['question'])}

    def generate(state):
        evidence = state['evidence']
        if not evidence:
            return {'answer':'수집한 자료에서는 확인되지 않습니다. 이 게임의 문서를 먼저 수집·색인해 주세요.',
                    'used':[], 'unsupported_citations':False}
        if llm:
            answer = llm.answer(GENERATE, {'question': state['question'], 'history': state.get('history', [])[-8:],
                'evidence': [e.model_dump() for e in evidence]})
        else:
            # Extractive demonstration only; never claim a live LLM response.
            q = state['question']
            fields = [('출시', '최초 출시일'), ('플랫폼', '플랫폼'), ('시점', '시점'),
                      ('모드', '게임 모드'), ('장르', '장르'), ('이름', '게임명')]
            answer = ''
            for token, label in fields:
                if token in q:
                    for e in evidence:
                        line = next((x for x in e.text.splitlines() if x.startswith(label + ':')), '')
                        if line and not line.endswith('미확인'):
                            answer = f'{line} [근거 {e.number}]'; break
                    break
            if not answer and any(t in q for t in ('설명', '어떤 게임', '특징')):
                for e in evidence:
                    line = next((x for x in e.text.splitlines() if x.startswith('설명:')), '')
                    if line:
                        answer = f'{line} [근거 {e.number}]'; break
            answer = answer or '수집한 자료에서는 확인되지 않습니다. 데모는 정해진 정보의 발췌만 제공합니다.'
        answer, used, invalid = cited_evidence(answer, evidence)
        if llm and not used and not invalid:
            answer='수집한 자료에서는 확인되지 않습니다. AI가 근거 번호를 제시하지 않아 답변을 표시하지 않았습니다.'
            invalid=True
        return {'answer': answer, 'used': used, 'unsupported_citations': invalid}

    graph = StateGraph(QAState)
    graph.add_node('retrieve', retrieve)
    graph.add_node('generate', generate)
    graph.add_edge(START, 'retrieve')
    graph.add_edge('retrieve', 'generate')
    graph.add_edge('generate', END)
    return graph.compile()
