"""会话库路径解析：会话名 → slug → ``{root}/{slug}.db``。

slug 冲突（``a/b`` 与字面量 ``a_b`` 落到同一个 slug）时，后到者改用
``{slug}-{sha1(name)[:8]}.db``，靠库内 ``meta.session_name`` 判定归属。

兼容旧布局 ``{root}/{slug}/session.db``：首次解析/列表扫描时自动迁移为
扁平文件（连同 ``-wal`` / ``-shm`` 副文件），不覆盖已有他名库。
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
from pathlib import Path

logger = logging.getLogger("pymud.persistence")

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


def _move_legacy_db(legacy: Path, target: Path) -> bool:
    """把旧目录库（及副文件）迁到扁平目标；失败只告警返回 False。"""
    if target.exists() or not legacy.is_file():
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    # 先 checkpoint，避免 WAL 内容留在旧 -wal 文件里随迁移丢失
    try:
        conn = sqlite3.connect(str(legacy), timeout=1.0)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    try:
        os.replace(legacy, target)
        for suffix in ("-wal", "-shm"):
            src = legacy.with_name(legacy.name + suffix)
            if src.exists():
                try:
                    os.replace(src, target.with_name(target.name + suffix))
                except OSError:
                    try:
                        src.unlink()
                    except OSError:
                        pass
    except OSError as exc:
        logger.warning("迁移旧会话库失败：%s -> %s (%r)", legacy, target, exc)
        return False
    try:
        legacy.parent.rmdir()
    except OSError:
        pass
    return True


def _migrate_one(root: Path, name: str, slug: str, legacy_hashed: bool) -> Path | None:
    """尝试把指定旧布局目录库迁到扁平路径；返回迁移后的扁平路径或 None。"""
    if legacy_hashed:
        legacy = root / _hashed_slug(name) / "session.db"
    else:
        legacy = root / slug / "session.db"
    if not legacy.is_file():
        return None
    owner = _meta_session_name(legacy)
    if owner is not None and owner != name:
        return None

    if legacy_hashed:
        target = root / f"{_hashed_slug(name)}.db"
    else:
        target = root / f"{slug}.db"
        if target.exists():
            target_owner = _meta_session_name(target)
            if target_owner == name:
                return None
            target = root / f"{_hashed_slug(name)}.db"
    if target.exists():
        target_owner = _meta_session_name(target)
        if target_owner == name:
            return None
        return None
    return target if _move_legacy_db(legacy, target) else None


def migrate_legacy_session_db(root: Path, name: str) -> Path | None:
    """迁移单个会话名的旧布局库；没有可迁移项返回 None。"""
    root = Path(root)
    slug = session_slug(name)
    migrated = _migrate_one(root, name, slug, False)
    if migrated is not None:
        return migrated
    return _migrate_one(root, name, slug, True)


def migrate_legacy_session_dbs(root: Path) -> None:
    """扫描并迁移根目录下所有旧布局子目录库（容错，不抛异常）。"""
    root = Path(root)
    if not root.is_dir():
        return
    for child in list(root.iterdir()):
        if not child.is_dir():
            continue
        legacy = child / "session.db"
        if not legacy.is_file():
            continue
        owner = _meta_session_name(legacy)
        name = owner or child.name
        try:
            _migrate_one(root, name, session_slug(name), _hashed_slug(name) == child.name)
        except Exception:  # noqa: BLE001 - 单个旧库迁移失败不影响列表
            logger.exception("迁移旧会话库异常：%s", legacy)


def session_db_path(root: Path, name: str) -> Path:
    """会话名对应的库路径；若基础 slug 已被别的会话占用则退回 hash 后缀路径。"""
    root = Path(root)
    migrate_legacy_session_db(root, name)
    base = root / f"{session_slug(name)}.db"
    if base.exists():
        owner = _meta_session_name(base)
        if owner is not None and owner != name:
            return root / f"{_hashed_slug(name)}.db"
    return base


def find_session_db(root: Path, name: str) -> Path | None:
    """按会话名查找已有库：先基础 slug，再 hash 后缀；meta 里是别人则不认领。"""
    root = Path(root)
    migrate_legacy_session_db(root, name)
    for filename in (f"{session_slug(name)}.db", f"{_hashed_slug(name)}.db"):
        path = root / filename
        if not path.is_file():
            continue
        owner = _meta_session_name(path)
        if owner is None or owner == name:
            return path
    return None
