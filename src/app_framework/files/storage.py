"""文件管理：安全的文件存储层。

所有文件操作被限制在沙箱根目录（files_root_dir）内，通过路径规范化 +
前缀校验防御路径穿越；文本文件采用「扩展名白名单 + UTF-8 编码探测」双检查；
写入时执行单文件大小上限与目录总配额两项限制。
"""
from __future__ import annotations

import shutil
from collections.abc import Iterable
from pathlib import Path

# 允许在线编辑的文本扩展名白名单（小写，含点）
TEXT_EXTENSIONS: frozenset[str] = frozenset({
    ".txt", ".md", ".rst", ".py", ".pyw", ".json", ".yaml", ".yml", ".toml",
    ".ini", ".cfg", ".conf", ".env", ".sh", ".bash", ".sql", ".html", ".htm",
    ".css", ".js", ".ts", ".jsx", ".tsx", ".xml", ".csv", ".tsv", ".log",
    ".gitignore", ".dockerignore", ".lock",
})


class FileStorageError(Exception):
    """文件存储层错误基类。"""


class PathError(FileStorageError):
    """路径非法：穿越、绝对路径、空字节或逃逸出沙箱。"""


class BinaryFileError(FileStorageError):
    """内容不是合法 UTF-8 文本（含 NUL 字节或解码失败）。"""


class SizeLimitError(FileStorageError):
    """超过单文件大小上限。"""


class QuotaExceededError(FileStorageError):
    """超过目录总配额。"""


class FileNotFound(FileStorageError):
    """目标文件不存在。"""


class FileTargetExists(FileStorageError):
    """重命名目标已存在。"""


class FileStorage:
    """沙箱化文件存储：所有路径操作限制在根目录内。"""

    def __init__(
        self,
        root_dir: str,
        max_file_size_bytes: int,
        quota_bytes: int,
        extra_text_extensions: Iterable[str] | None = None,
    ) -> None:
        """初始化存储层。

        参数:
            root_dir:             沙箱根目录（不存在时自动创建）。
            max_file_size_bytes:  单文件大小上限（字节）。
            quota_bytes:          根目录总配额（字节）。
            extra_text_extensions: 追加的文本扩展名（含点）。
        """
        self.root = Path(root_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_file_size = max_file_size_bytes
        self.quota = quota_bytes
        self.text_extensions = TEXT_EXTENSIONS.union(
            ext.lower() for ext in (extra_text_extensions or ())
        )

    # ------------------------------------------------------------------ #
    # 路径安全
    # ------------------------------------------------------------------ #
    def resolve(self, rel_path: str) -> Path:
        """把用户提供的相对路径解析为沙箱内的绝对路径。

        安全规则（任一命中即抛 PathError）：
          - 含空字节或控制字符（含 \\n \\r \\t 等 C0 与 DEL）；
          - 是绝对路径；
          - 规范化后逃逸出根目录（../ 穿越或符号链接逃逸）。

        参数:
            rel_path: 相对路径（如 "docs/a.txt"）。
        返回:
            Path: 沙箱内的绝对路径。
        异常:
            PathError: 路径非法。
        """
        if "\x00" in rel_path:
            raise PathError("路径含空字节")
        # 拒绝控制字符（C0: 0x00-0x1F、ESC: 0x1B、DEL: 0x7F）。
        # 防御 HTTP/Form 字段注入 \n \r \t 等以伪造日志行或绕过列表展示。
        for ch in rel_path:
            code = ord(ch)
            if code < 0x20 or code == 0x7F:
                raise PathError(f"路径含控制字符（U+{code:04X}）")
        candidate = Path(rel_path)
        if candidate.is_absolute():
            raise PathError("不允许绝对路径")
        resolved = (self.root / candidate).resolve()
        # 前缀校验：规范化后必须仍在根目录内（防 ../ 与符号链接逃逸）
        if not resolved.is_relative_to(self.root):
            raise PathError("路径穿越被拒绝")
        return resolved

    # ------------------------------------------------------------------ #
    # 文本判定
    # ------------------------------------------------------------------ #
    def is_text_file(self, rel_path: str) -> bool:
        """按扩展名判断是否属于允许的文本类型。"""
        return Path(rel_path).suffix.lower() in self.text_extensions

    @staticmethod
    def _ensure_utf8(data: bytes | str) -> str:
        """校验内容为合法 UTF-8 文本（拒绝 NUL 字节与解码失败）。

        参数:
            data: 原始字节或文本。
        返回:
            str: 解码后的文本。
        异常:
            BinaryFileError: 非文本内容。
        """
        if isinstance(data, str):
            if "\x00" in data:
                raise BinaryFileError("内容含 NUL 字节，不是文本文件")
            return data
        if b"\x00" in data:
            raise BinaryFileError("内容含 NUL 字节，不是文本文件")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise BinaryFileError("内容不是合法 UTF-8 文本") from exc

    # ------------------------------------------------------------------ #
    # 配额
    # ------------------------------------------------------------------ #
    def _current_usage(self) -> int:
        """统计根目录当前已用字节数（仅普通文件）。"""
        return sum(
            p.stat().st_size for p in self.root.rglob("*") if p.is_file()
        )

    def _check_limits(self, size: int) -> None:
        """写入前检查单文件上限与目录配额。

        异常:
            SizeLimitError:    超过单文件上限。
            QuotaExceededError: 超过目录总配额。
        """
        if size > self.max_file_size:
            raise SizeLimitError(
                f"文件大小 {size} 超过上限 {self.max_file_size}"
            )
        if self._current_usage() + size > self.quota:
            raise QuotaExceededError(
                f"目录配额 {self.quota} 不足（当前已用 {self._current_usage()}）"
            )

    # ------------------------------------------------------------------ #
    # 基础操作
    # ------------------------------------------------------------------ #
    def write(self, rel_path: str, data: bytes | str) -> Path:
        """写入（上传或保存）文本文件。

        执行顺序：路径安全 -> 文本校验 -> 限额检查 -> 落盘。

        参数:
            rel_path: 沙箱内相对路径。
            data:     文件内容（str 或 UTF-8 bytes）。
        返回:
            Path: 实际写入的路径。
        """
        target = self.resolve(rel_path)
        if not self.is_text_file(rel_path):
            raise BinaryFileError(f"扩展名不在文本白名单内: {rel_path}")
        text = self._ensure_utf8(data)
        payload = text.encode("utf-8")
        self._check_limits(len(payload))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def read(self, rel_path: str) -> str:
        """读取文本文件内容。

        异常:
            PathError:        路径非法。
            FileNotFound:     文件不存在。
            BinaryFileError:  非文本内容。
        """
        target = self.resolve(rel_path)
        if not target.is_file():
            raise FileNotFound(f"文件不存在: {rel_path}")
        return self._ensure_utf8(target.read_bytes())

    def delete(self, rel_path: str) -> Path:
        """删除文件或递归删除目录，但不允许删除沙箱本身。"""
        target = self.resolve(rel_path)
        if target == self.root:
            raise PathError("不允许删除沙箱根目录")
        if not target.exists():
            raise FileNotFound(f"文件不存在: {rel_path}")
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        return target

    def rename(self, from_path: str, to_path: str) -> Path:
        """重命名或移动文件、目录，目标存在时拒绝覆盖。"""
        source = self.resolve(from_path)
        target = self.resolve(to_path)
        if source == self.root or target == self.root:
            raise PathError("不允许移动沙箱根目录")
        if not source.exists():
            raise FileNotFound(f"文件不存在: {from_path}")
        if target.exists() or target.is_symlink():
            raise FileTargetExists(f"目标已存在: {to_path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        return source.rename(target)

    def list_tree(self) -> list[dict]:
        """列出根目录下全部文件（含子目录），返回相对路径、大小与可编辑标志。

        返回:
            list[dict]: 每项含 path、size、editable，按路径排序。
        """
        items = [
            {
                "path": p.relative_to(self.root).as_posix(),
                "size": p.stat().st_size,
                "editable": self.is_text_file(p.name),
            }
            for p in self.root.rglob("*")
            if p.is_file()
        ]
        return sorted(items, key=lambda x: x["path"])
