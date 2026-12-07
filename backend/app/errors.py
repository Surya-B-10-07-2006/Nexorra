from fastapi import Request
from fastapi.responses import JSONResponse


class APIError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


def error_payload(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


async def api_error_handler(_request: Request, exc: APIError) -> JSONResponse:
    return JSONResponse(error_payload(exc.code, exc.message, exc.details), status_code=exc.status)
