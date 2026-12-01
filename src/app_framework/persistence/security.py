"""密码安全辅助：基于 bcrypt 的哈希与校验。"""
from __future__ import annotations

import bcrypt


def hash_password(plain: str) -> str:
    """对明文密码进行 bcrypt 哈希。

    参数:
        plain: 明文密码。
    返回:
        str: bcrypt 哈希字符串（含 salt）。
    """
    # 转为字节并生成哈希，最终结果解码为字符串存储
    hashed = bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文与 bcrypt 哈希是否匹配。

    参数:
        plain:   待校验明文。
        hashed:  已存储的 bcrypt 哈希。
    返回:
        bool: 匹配返回 True。
    """
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
