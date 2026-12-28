"""置き場所と `data/settings.json`（添削者の姓・返却の形・OCR）。"""
from __future__ import annotations

import errno
import os
import threading
import uuid
from pathlib import Path

from pydantic import ValidationError

from . import StudioError
from .models import Settings

ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = ROOT / "engine"
SAMPLES_DIR = ROOT / "samples"
DATA_DIR = Path(os.environ.get("TENSAKU_DATA_DIR") or ROOT / "data")

# MuPDF は同時に使えない。描画も含めて、API のプロセスで PDF を開く所は全部この鍵を取る。
PDF_LOCK = threading.RLock()
_settings_lock = threading.Lock()


def private_dir(path: Path) -> Path:
    """フォルダを 700 で作る。"""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def atomic_write(path: Path, data: bytes) -> None:
    """同じフォルダの一時ファイル（600）に書き、fsync してから差し替える。"""
    try:
        _atomic_write(path, data)
    except OSError as e:
        fix = "パソコンの空き容量を作ってください。" if e.errno in (errno.ENOSPC, errno.EDQUOT) else "保存先のフォルダに書き込めるか確かめてください。"
        raise StudioError("STORAGE_FAILED", "パソコンに保存できません。", fix, status=507) from e


def _atomic_write(path: Path, data: bytes) -> None:
    private_dir(path.parent)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def default_settings() -> Settings:
    return Settings(schema_version=1, grader_surname="", return_form="まとめた形", ocr_enabled=True)


def load_settings(data_dir: Path | None = None) -> Settings:
    path = (data_dir or DATA_DIR) / "settings.json"
    with _settings_lock:
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return default_settings()
    try:
        return Settings.model_validate_json(raw)
    except ValidationError:
        raise StudioError("SETTINGS_INVALID", "設定ファイルを読めません。", "設定を開いて保存し直してください。", status=500) from None


def save_settings(settings: Settings, data_dir: Path | None = None) -> Settings:
    settings = settings.model_copy(update={"grader_surname": settings.grader_surname.strip()})
    with _settings_lock:
        atomic_write((data_dir or DATA_DIR) / "settings.json", settings.model_dump_json(indent=1).encode())
    return settings
