"""滑动窗口频率限制器模块，用于防刷屏及防止多 Bot 互相触发。"""

from __future__ import annotations

import time

from astrbot.api import logger


class RateLimiter:
    """
    按会话（群组或私聊用户）统计滑动时间窗口内的响应次数。

    当窗口内响应次数达到上限时，返回 False 表示本次应静默跳过，避免刷屏或多 Bot 互刷。
    """

    def __init__(
        self,
        max_responses: int = 8,
        window_seconds: int = 60,
    ) -> None:
        """
        初始化频率限制器。

        Args:
            max_responses: 时间窗口内最大响应次数（至少为 1）
            window_seconds: 滑动时间窗口长度（秒，至少为 1）
        """
        self.max_responses = max(1, int(max_responses))
        self.window_seconds = max(1, int(window_seconds))
        self._response_history: dict[str, list[float]] = {}
        self._last_global_cleanup: float = time.monotonic()

        logger.info(
            f"频率限制器初始化完成: max={self.max_responses}, window={self.window_seconds}s"
        )

    def _cleanup_group(self, group_id: str, now: float) -> None:
        """清理指定会话的过期时间戳。"""
        history = self._response_history.get(group_id)
        if not history:
            return
        cutoff = now - self.window_seconds
        fresh = [ts for ts in history if ts > cutoff]
        if fresh:
            self._response_history[group_id] = fresh
        else:
            self._response_history.pop(group_id, None)

    def _maybe_cleanup_all(self, now: float) -> None:
        """定期清理长时间无活动的会话桶，防止长期运行内存增长。"""
        if now - self._last_global_cleanup < max(60, self.window_seconds * 2):
            return
        self._last_global_cleanup = now
        cutoff = now - self.window_seconds
        expired_keys = [
            gid
            for gid, hist in self._response_history.items()
            if not hist or hist[-1] <= cutoff
        ]
        for gid in expired_keys:
            self._response_history.pop(gid, None)

    def can_respond(self, group_id: str) -> bool:
        """检查指定会话当前是否允许响应。"""
        if not group_id:
            return True

        now = time.monotonic()
        self._cleanup_group(group_id, now)
        current_count = len(self._response_history.get(group_id, ()))
        if current_count < self.max_responses:
            return True

        logger.debug(
            f"会话 {group_id} 触发频率限制: {current_count} >= {self.max_responses} "
            f"(window={self.window_seconds}s)"
        )
        return False

    def record_response(self, group_id: str) -> None:
        """记录一次响应。"""
        if not group_id:
            return

        now = time.monotonic()
        self._cleanup_group(group_id, now)
        self._response_history.setdefault(group_id, []).append(now)
        self._maybe_cleanup_all(now)

    def check_and_record(self, group_id: str) -> bool:
        """
        检查是否允许响应，若允许则记录本次响应。

        Returns:
            True 表示放行并已记录；False 表示超出频率限制应跳过。
        """
        if not group_id:
            return True

        now = time.monotonic()
        self._cleanup_group(group_id, now)
        history = self._response_history.get(group_id, [])
        if len(history) >= self.max_responses:
            logger.debug(
                f"会话 {group_id} 触发频率限制，本次静默跳过: "
                f"{len(history)} >= {self.max_responses}"
            )
            return False

        history.append(now)
        self._response_history[group_id] = history
        self._maybe_cleanup_all(now)
        return True

    def clear_all(self) -> None:
        """清空所有频率限制记录。"""
        self._response_history.clear()
        logger.info("频率限制器历史记录已清除")
