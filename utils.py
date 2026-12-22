"""通用工具函数模块。"""

from __future__ import annotations

import re


def parse_pull_count(message_text: str, keywords: list[str]) -> int:
    """
    从消息中解析连抽次数。

    关键词后紧跟 xN / ×N / XN / *N（允许中间有空白）即触发连抽，
    例如 "今天吃什么x5"、"喝什么×3"、"吃啥 * 7"。

    Args:
        message_text: 消息文本
        keywords: 触发关键词列表

    Returns:
        连抽次数；无连抽标记时返回 0。
        返回 1 表示 x1（按单抽处理），>=2 表示连抽。
    """
    if not message_text or not keywords:
        return 0

    max_count = 0
    for kw in sorted(keywords, key=len, reverse=True):
        if not kw:
            continue
        pattern = re.compile(re.escape(kw) + r"\s*[x×X*]\s*(\d+)")
        for match in pattern.finditer(message_text):
            max_count = max(max_count, int(match.group(1)))

    return max_count
