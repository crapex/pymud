"""文件级独占锁管理器。

进程内的「路径 -> 持有者」映射，提供显式锁定/解锁；
被锁定的文件仅持有者可保存，其他用户保存时由路由层返回 409 语义业务码。
"""
from __future__ import annotations


class LockError(Exception):
    """锁操作错误基类。"""


class FileLocked(LockError):
    """文件已被（他人）锁定。"""

    def __init__(self, path: str, owner: str) -> None:
        """初始化冲突信息。

        参数:
            path:  被锁定的文件路径。
            owner: 当前持有者。
        """
        super().__init__(f"文件已被锁定: {path}（持有者: {owner}）")
        self.path = path
        self.owner = owner


class NotLockOwner(LockError):
    """当前用户不是该文件的锁持有者。"""


class LockManager:
    """管理「文件路径 -> 持有者用户名」的独占锁表。"""

    def __init__(self) -> None:
        # 路径 -> 持有者用户名
        self._locks: dict[str, str] = {}

    def acquire(self, path: str, user: str) -> None:
        """锁定文件。

        规则：
          - 空闲 -> 锁定成功；
          - 已被他人锁定 -> 抛 FileLocked；
          - 已被本人锁定 -> 幂等成功。

        参数:
            path: 沙箱内相对路径。
            user: 申请锁定的用户名。
        """
        owner = self._locks.get(path)
        if owner is not None and owner != user:
            raise FileLocked(path, owner)
        self._locks[path] = user

    def release(self, path: str, user: str) -> None:
        """解锁文件（仅持有者可操作）。

        异常:
            FileLocked:   文件未被锁定（或信息不符）。
            NotLockOwner: 当前用户不是持有者。
        """
        owner = self._locks.get(path)
        if owner is None:
            raise FileLocked(path, "")
        if owner != user:
            raise NotLockOwner(f"文件由 {owner} 锁定，{user} 无权解锁")
        del self._locks[path]

    def owner_of(self, path: str) -> str | None:
        """返回文件锁持有者；未锁定返回 None。"""
        return self._locks.get(path)
