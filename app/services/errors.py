"""A business-rule error with a short code the Mini App translates (app_err_<code>)."""


class ServiceError(Exception):
    def __init__(self, code: str, status: int = 400) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
