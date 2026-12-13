from fastapi import HTTPException


class UfsError(HTTPException):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        retryable: bool = False,
        details: dict | None = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(
            status,
            detail={
                "code": code,
                "message": message,
                "retryable": retryable,
                "details": details or {},
            },
            headers=headers,
        )
