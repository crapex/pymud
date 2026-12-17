"""会话库路径解析：会话名 → slug → ``{root}/{slug}/session.db``。

slug 冲突（``a/b`` 与字面量 ``a_b`` 落到同一个 slug）时，后到者改用
``{slug}-{sha1(name)[:8]}``，靠库内 ``meta.session_name`` 判定归属。
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from pathlib import Path

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def sessions_root(files_root_dir: str | Path, dir_name: str = "sessions") -> Path:
    """会话库根目录：``dir_name`` 为绝对路径时直接使用，否则相对 ``files_root_dir``。"""
    candidate = Path(dir_name)
    if candidate.is_absolute():
        return candidate
    return Path(files_root_dir) / candidate


def session_slug(name: str) -> str:
    """会话名 → 安全文件名片段（保留字母数字与 ``._-``，其余压成 ``_``）。"""
    slug = _UNSAFE.sub("_", name).strip("._-")
    return slug or "session"


def _hashed_slug(name: str) -> str:
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"{session_slug(name)}-{digest}"


def _meta_session_name(db_path: Path) -> str | None:
    """读取库内 ``meta.session_name``；库不存在 / 损坏 / 无该键都返回 None。"""
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(
            f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=1.0
        )
    except sqlite3.Error:
        return None
    try:
        row = conn.execute(
            "SELECT value FROM meta WHERE key = 'session_name'"
        ).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def session_db_path(root: Path, name: str) -> Path:
    """会话名对应的库路径；若基础 slug 已被别的会话占用则退回 hash 后缀路径。"""
    base = root / session_slug(name) / "session.db"
    if base.exists():
        owner = _meta_session_name(base)
        if owner is not None and owner != name:
            return root / _hashed_slug(name) / "session.db"
    return base


def find_session_db(root: Path, name: str) -> Path | None:
    """按会话名查找已有库：先基础 slug，再 hash 后缀；meta 里是别人则不认领。"""
    for slug in (session_slug(name), _hashed_slug(name)):
        path = root / slug / "session.db"
        if not path.is_file():
            continue
        owner = _meta_session_name(path)
        if owner is None or owner == name:
            return path
    return None
