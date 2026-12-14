class PublicError(RuntimeError):
    """A message safe for the UI. Never include provider bodies or credentials."""

    def __init__(self, message, status_code=502):
        super().__init__(message)
        self.status_code = status_code


class LocalDataError(PublicError):
    def __init__(self, filename):
        super().__init__(f'{filename} 파일을 읽지 못했습니다. 파일을 백업하고 JSON 형식과 읽기 권한을 확인해 주세요. 기존 데이터는 수정하지 않았습니다.', 409)
