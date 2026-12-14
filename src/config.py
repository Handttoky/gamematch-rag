import json
import os
import tempfile
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, model_validator
from src.errors import LocalDataError, PublicError

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env', encoding='utf-8-sig')


class Settings(BaseModel):
    chunk_size: int = Field(default=1000, ge=100)
    chunk_overlap: int = Field(default=200, ge=0)
    top_k: int = Field(default=5, ge=1, le=30)
    candidate_pool: int = Field(default=5, ge=3, le=50)
    search_type: str = 'similarity'
    mmr_fetch_multiplier: int = Field(default=3, ge=2, le=10)
    mmr_lambda: float = Field(default=0.7, ge=0, le=1)
    wiki_languages: list[str] = ['ko', 'en']
    request_timeout: int = 30
    cache_hours: int = 24
    max_related_queries: int = 2
    max_documents_per_query: int = 2
    embedding_batch_size: int = Field(default=8, ge=1, le=64)

    @model_validator(mode='after')
    def validate_config(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError('chunk_overlap must be smaller than chunk_size')
        if self.search_type not in ('similarity', 'mmr'):
            raise ValueError('search_type must be similarity or mmr')
        if any(x not in ('ko', 'en') for x in self.wiki_languages):
            raise ValueError('wiki_languages: ko/en only')
        return self


def settings():
    path = ROOT / 'config/settings.json'
    try:
        return Settings.model_validate(read_json(path, {}))
    except PublicError:
        raise
    except ValueError:
        raise PublicError('settings.json 설정이 올바르지 않습니다. 청크 크기·중복 길이·Top-k 값을 확인해 주세요.', 409) from None


def data_dir(mode):
    completed = ROOT / 'data/submission'
    default = completed if (completed / 'live/completion-verification.json').is_file() else ROOT / 'data'
    p = Path(os.getenv('GAMEMATCH_DATA_ROOT', str(default))) / mode
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(path, default):
    try:
        return json.loads(path.read_text('utf-8-sig')) if path.exists() else default
    except (OSError, ValueError, UnicodeError):
        raise LocalDataError(path.name) from None


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix=path.name+'.', suffix='.tmp', delete=False) as stream:
            temp = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2)
        temp.replace(path)
    finally:
        if temp and temp.exists():temp.unlink()


def missing_keys():
    return [k for k in ('OPENAI_API_KEY', 'CHAT_MODEL', 'EMBEDDING_MODEL') if not os.getenv(k, '').strip()]


def structured_output_mode():
    return os.getenv('CHAT_STRUCTURED_OUTPUT', 'native').strip().lower()
