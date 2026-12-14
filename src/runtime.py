"""Local readiness checks. No database creation, provider requests or key output."""
import importlib.util
import os
from urllib.parse import urlsplit
from src.config import missing_keys, settings
from src.errors import PublicError

BUILD = 'DARK-20261023-R6-A2'
AI_MODULES = ('openai', 'langchain_openai', 'langgraph', 'chromadb', 'langchain_text_splitters')


def configuration_issues():
    issues = []
    missing = missing_keys()
    if missing:issues.append('.env 설정 필요: ' + ', '.join(missing))
    for name in ('OPENAI_BASE_URL', 'EMBEDDING_BASE_URL'):
        value = os.getenv(name, '').strip()
        if value:
            try:
                url = urlsplit(value)
                valid=url.scheme in ('https','http') and bool(url.hostname) and not any((url.username,url.password,url.query,url.fragment))
                url.port
            except ValueError:valid=False
            if not valid:
                issues.append(f'{name}에 API 기본 주소를 입력해 주세요.')
    for name, allowed, default in [('CHAT_API', {'auto','responses','chat'}, 'auto'),
                                  ('CHAT_STRUCTURED_OUTPUT', {'native','prompt_json'}, 'native')]:
        if os.getenv(name, default).strip().lower() not in allowed:
            issues.append(name + ' 설정값을 확인해 주세요.')
    try:
        tokens = int(os.getenv('CHAT_MAX_OUTPUT_TOKENS', '4096'))
        if not 256 <= tokens <= 16384:raise ValueError()
    except ValueError:issues.append('CHAT_MAX_OUTPUT_TOKENS는 256~16384 정수입니다.')
    try:settings()
    except PublicError as error:issues.append(str(error))
    if any(importlib.util.find_spec(name) is None for name in AI_MODULES):
        issues.append('AI 패키지 설치 필요: install_ai_windows.bat를 실행해 주세요.')
    return issues


def require_ai():
    issues = configuration_issues()
    if issues:raise PublicError(' / '.join(issues), 409)
