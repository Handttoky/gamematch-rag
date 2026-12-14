from typing import Literal
from pydantic import BaseModel, Field


class Game(BaseModel):
    id: str
    name: str
    aliases: list[str] = []
    release_date: str = ''
    genres: list[str] = []
    platforms: list[str] = []
    themes: list[str] = []
    keywords: list[str] = []
    perspectives: list[str] = []
    modes: list[str] = []
    developers: list[str] = []
    summary: str = ''
    storyline: str = ''
    url: str
    websites: list[str] = []
    collected_at: str
    license: str = 'IGDB / Twitch Developer Services Agreement'
    cover_url: str = ''
    screenshots: list[str] = []

    def text(self):
        labels = {'name': '게임명', 'aliases': '대체 이름', 'release_date': '최초 출시일',
                  'genres': '장르', 'platforms': '플랫폼', 'themes': '테마',
                  'keywords': '키워드', 'perspectives': '시점', 'modes': '게임 모드',
                  'developers': '개발사', 'summary': '설명', 'storyline': '스토리'}
        lines = []
        for field, label in labels.items():
            value = getattr(self, field)
            lines.append(f'{label}: {", ".join(value) if isinstance(value, list) else value or "미확인"}')
        return '\n'.join(lines)


class SourceDoc(BaseModel):
    id: str
    game_id: str
    title: str
    url: str
    text: str
    language: str
    source_type: str = 'Wikipedia'
    query: str = ''
    collected_at: str
    license: str = 'Wikipedia text: CC BY-SA; see source history and license'
    revision_id: str = ''
    own: bool = False


class Evidence(BaseModel):
    number: int = 0
    id: str
    game_id: str
    title: str
    url: str
    text: str
    source_type: str


class QueryPlan(BaseModel):
    queries: list[str] = Field(default_factory=list, max_length=3)


class PageChoice(BaseModel):
    own_page_id: str = ''
    related_page_ids: list[str] = []
    reason: str = ''


class Clue(BaseModel):
    text: str
    certainty: Literal['certain', 'uncertain'] = 'uncertain'
    kind: Literal['platform', 'played_period', 'release_period', 'genre', 'perspective', 'theme', 'other'] = 'other'


class Clues(BaseModel):
    clues: list[Clue] = []


class Assessment(BaseModel):
    clue: str
    status: Literal['match', 'mismatch', 'unknown']
    evidence_number: int = 0
    quote: str = ''
    explanation: str = ''


class CandidateAssessment(BaseModel):
    game_id: str
    assessments: list[Assessment] = []


class SearchAssessment(BaseModel):
    candidates: list[CandidateAssessment] = []


class Answer(BaseModel):
    text: str
