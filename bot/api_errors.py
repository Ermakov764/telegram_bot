"""HTTP projections of shared errors and API v1 validation failures."""
from fastapi import HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from bot.domain_errors import DomainError, ErrorCode


_API_CONTRACT_ERROR_CODES = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHORIZED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    409: ErrorCode.CONFLICT,
    410: ErrorCode.GONE,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    422: ErrorCode.VALIDATION_ERROR,
    429: ErrorCode.RATE_LIMITED,
    502: ErrorCode.DELIVERY_FAILED,
    503: ErrorCode.UNAVAILABLE,
}


_DOMAIN_HTTP_STATUS = {code: status for status, code in _API_CONTRACT_ERROR_CODES.items()}

async def api_contract_http_error(request: Request, exc: StarletteHTTPException):
    if request.url.path.startswith("/internal/v1"):
        from bot.observability import request_id

        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return JSONResponse(
            {
                "success": False,
                "data": None,
                "error": {
                    "code": detail.get("code") or _API_CONTRACT_ERROR_CODES.get(exc.status_code, f"HTTP_{exc.status_code}"),
                    "message": detail.get("message") or str(exc.detail),
                    "request_id": request_id() or None,
                },
            },
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )
    if request.url.path.startswith("/api/v1"):
        return JSONResponse(
            {
                "success": False,
                "data": None,
                "error": {
                    "code": _API_CONTRACT_ERROR_CODES.get(exc.status_code, f"HTTP_{exc.status_code}"),
                    "message": str(exc.detail),
                },
            },
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )
    return JSONResponse(
        {"detail": exc.detail},
        status_code=exc.status_code,
        headers=getattr(exc, "headers", None),
    )


async def api_contract_validation_error(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/v1"):
        details = [
            {"loc": list(error.get("loc") or []), "msg": error.get("msg"), "type": error.get("type")}
            for error in exc.errors()
        ]
        return JSONResponse(
            {
                "success": False,
                "data": None,
                "error": {
                    "code": ErrorCode.VALIDATION_ERROR,
                    "message": "Проверьте параметры запроса",
                    "details": details,
                },
            },
            status_code=422,
        )
    return await request_validation_exception_handler(request, exc)

async def domain_error_response(request: Request, exc: DomainError):
    status = _DOMAIN_HTTP_STATUS[exc.code]
    return await api_contract_http_error(request, HTTPException(status, exc.message))


def call_domain(operation, *args, **kwargs):
    """Adapt domain errors for HTTP callers that also invoke handlers directly."""
    try:
        return operation(*args, **kwargs)
    except DomainError as exc:
        status = _DOMAIN_HTTP_STATUS[exc.code]
        raise HTTPException(status, exc.message) from exc


async def call_domain_async(operation, *args, **kwargs):
    """Project asynchronous service errors at the HTTP boundary."""
    try:
        return await operation(*args, **kwargs)
    except DomainError as exc:
        raise HTTPException(_DOMAIN_HTTP_STATUS[exc.code], exc.message) from exc
