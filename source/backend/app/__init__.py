"""Tensaku Studio のバックエンド。"""
from __future__ import annotations

from pathlib import Path


class StudioError(Exception):
    """画面へ返す誤り。API の層が `ApiError` と HTTP の状態に直す。

    `str(e)` は `code` だけにする。`message` には答案の字が入ることがあり、ログへ流さないため。
    """

    def __init__(self, code: str, message: str, fix: str = "", *, status: int = 422,
                 where: dict | None = None, current_revision: int | None = None, detail: str | None = None):
        super().__init__(code)
        self.code = code
        self.message = message
        self.fix = fix
        self.status = status
        self.where = where
        self.current_revision = current_revision
        self.detail = detail

    def to_api_error(self):
        from .models import ApiError, Where

        empty = dict.fromkeys(("answer_id", "page", "question_id", "issue_id", "field_id"))
        where = Where(**{**empty, **self.where}) if self.where is not None else None
        return ApiError(code=self.code, message=self.message, fix=self.fix, where=where,
                        current_revision=self.current_revision, detail=self.detail)


def failure_place(error: BaseException) -> str:
    """例外の種類と場所。例外の文には答案の字が入りうるので入れない。"""
    trace, place = error.__traceback__, ""
    while trace is not None:
        place = f"{Path(trace.tb_frame.f_code.co_filename).name}:{trace.tb_lineno}"
        trace = trace.tb_next
    return f"type={type(error).__name__} at={place}"
