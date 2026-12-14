"""One shape for every error, as in the API list (section 14.2 of the Word document):

    {"error": {"code": "...", "message": "...", "details": {...}}}

422 invalid_data  -> details = {"fields": [{"field": "phone", "code": "invalid_format", "message": "..."}]}
409 (conflicts)   -> details = facts about the item, e.g. {"product_id": 7}
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException as StarletteHTTPException


class AppError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status, self.code, self.message, self.details = status, code, message, details or {}


def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return {"error": {"code": code, "message": message, "details": details or {}}}


def field_error(field: str, message: str, code: str = "invalid") -> AppError:
    """A 422 about one field, in the same shape FastAPI's own checks use."""
    return AppError(422, "invalid_data", "Some fields are not valid",
                    {"fields": [{"field": field, "code": code, "message": message}]})


def _path(loc) -> str:
    """('body', 'lines', 1, 'quantity') -> 'lines[1].quantity'"""
    out = ""
    for part in loc:
        if part in ("body", "query", "path", "header"):
            continue
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out or "body"


_CODES = {"missing": "required", "greater_than": "too_small", "greater_than_equal": "too_small",
          "less_than": "too_big", "less_than_equal": "too_big", "string_pattern_mismatch": "invalid_format",
          "string_too_short": "too_short", "string_too_long": "too_long", "literal_error": "not_allowed",
          "extra_forbidden": "not_allowed"}


def install(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, e: AppError):
        return JSONResponse(error_body(e.code, e.message, e.details), status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        fields = [{"field": _path(err["loc"]), "code": _CODES.get(err["type"], err["type"]),
                   "message": err["msg"]} for err in e.errors()]
        return JSONResponse(error_body("invalid_data", "Some fields are not valid", {"fields": fields}),
                            status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        code = {401: "not_logged_in", 404: "not_found", 405: "method_not_allowed"}.get(e.status_code, "error")
        return JSONResponse(error_body(code, str(e.detail)), status_code=e.status_code)

    @app.exception_handler(DBAPIError)
    async def _db(_: Request, e: DBAPIError):
        """The database's own rules are the last line of defence. Turn their errors into clear answers."""
        orig = getattr(e, "orig", None)
        state = getattr(orig, "sqlstate", None)
        diag = getattr(orig, "diag", None)
        msg = (getattr(diag, "message_primary", None) or str(orig or e)).strip()
        if state == "23505":
            return JSONResponse(error_body("already_exists", "This already exists", {"reason": msg}), status_code=409)
        if state in ("23514", "23502", "22P02", "22003", "23503"):
            return JSONResponse(error_body("invalid_data", "The database refused this data",
                                           {"fields": [{"field": getattr(diag, "constraint_name", None) or "body",
                                                        "code": "rule_broken", "message": msg}]}), status_code=422)
        if state == "P0001":                       # RAISE EXCEPTION inside our SQL functions/triggers
            return JSONResponse(error_body("refused", msg), status_code=409)
        return JSONResponse(error_body("server_error", "Something went wrong on the server"), status_code=500)
