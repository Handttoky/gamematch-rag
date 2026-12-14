"""Use an ASCII junction for Chroma's Windows native HNSW file operations."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess

from src.errors import PublicError


def chroma_path(folder):
    target = Path(folder).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt' or str(target).isascii():
        return str(target)
    base = Path(os.getenv('GAMEMATCH_CHROMA_ALIAS_ROOT',
                        str(Path(os.environ['LOCALAPPDATA']) / 'GameMatch' / 'chroma-paths')))
    if not base.is_absolute() or not str(base).isascii():
        raise PublicError('Windows Chroma에는 영문 저장 경로가 필요합니다. GAMEMATCH_CHROMA_ALIAS_ROOT를 쓰기 가능한 영문 절대 경로로 지정하세요.', 409)
    base.mkdir(parents=True, exist_ok=True)
    alias = base / hashlib.sha256(str(target).casefold().encode()).hexdigest()[:24]
    if not alias.exists():
        # EncodedCommand avoids shell interpolation of the user's directory name.
        quote = lambda value: "'" + str(value).replace("'", "''") + "'"
        script = ("$ErrorActionPreference='Stop'; New-Item -ItemType Junction -Path "
                  + quote(alias) + ' -Target ' + quote(target) + ' | Out-Null')
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                                 '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()],
                                capture_output=True, timeout=30,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode and not alias.exists():
            raise PublicError('Chroma 영문 경로 연결을 만들지 못했습니다. 로컬 폴더 쓰기 권한을 확인하세요. 데이터는 이동하거나 삭제하지 않았습니다.', 409)
    if not os.path.samefile(alias, target):
        raise PublicError('Chroma 경로 연결 대상이 다릅니다. 기존 연결을 덮어쓰지 않았습니다.', 409)
    # Do not resolve(): the native library must receive the ASCII spelling.
    return str(alias)
