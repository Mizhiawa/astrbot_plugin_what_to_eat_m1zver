"""吃什么/喝什么推荐插件主文件。"""

from __future__ import annotations

import os
import re

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

from .food_data import DrinkDataManager, FoodDataManager
from .image_manager import ImageManager
from .rate_limiter import RateLimiter
from .responder import Responder
from .utils import parse_pull_count

# 触发类别常量
KIND_FOOD = "food"
KIND_DRINK = "drink"


class WhatToEatPlugin(Star):
    """
    吃什么/喝什么推荐插件。

    识别消息中的关键词，根据配置概率：
    - "吃什么"类关键词 -> 推荐食物或复读"是啊，吃什么"
    - "喝什么"类关键词 -> 推荐饮品或复读"是啊，喝什么"
    - 关键词后跟 x数字（如"吃什么x5"）-> 连抽，一次回复多行、一行一个结果

    同时保留频率限制功能，防止多Bot循环触发。
    """

    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        """
        Initialize the plugin.

        Args:
            context: AstrBot context
            config: Plugin configuration
        """
        super().__init__(context)
        self.config = config

        # ---------- 吃什么关键词 ----------
        food_keywords = config.get("trigger_keywords", ["吃什么"])
        self.food_keywords = self._sanitize_keywords(food_keywords, ["吃什么"])
        self.food_keyword_pattern = self._build_keyword_pattern(self.food_keywords)
        logger.info(f"吃什么关键词: {self.food_keywords}")

        # ---------- 喝什么关键词 ----------
        drink_keywords = config.get("drink_keywords", ["喝什么", "喝啥"])
        self.drink_keywords = self._sanitize_keywords(drink_keywords, ["喝什么", "喝啥"])
        self.drink_keyword_pattern = self._build_keyword_pattern(self.drink_keywords)
        logger.info(f"喝什么关键词: {self.drink_keywords}")

        # ---------- 连抽配置 ----------
        self.multi_pull_enabled = bool(config.get("multi_pull_enabled", True))
        self.multi_pull_max = max(2, int(config.get("multi_pull_max", 10)))
        logger.info(
            f"连抽配置: enabled={self.multi_pull_enabled}, max={self.multi_pull_max}"
        )

        # ---------- 推荐概率 ----------
        probability = config.get("recommend_probability", 1.0)

        # ---------- 频率限制 ----------
        rate_limit_enabled = config.get("rate_limit_enabled", True)
        rate_limit_max = config.get("rate_limit_max", 3)
        rate_limit_window = config.get("rate_limit_window_seconds", 60)
        echo_cooldown_enabled = config.get("echo_cooldown_enabled", True)
        echo_cooldown_seconds = config.get("echo_cooldown_seconds", 15)
        if rate_limit_enabled:
            self.rate_limiter = RateLimiter(
                max_responses=rate_limit_max,
                window_seconds=rate_limit_window,
                echo_cooldown_enabled=echo_cooldown_enabled,
                echo_cooldown_seconds=echo_cooldown_seconds,
            )
        else:
            self.rate_limiter = None

        # ---------- 数据管理器 ----------
        self.food_manager = FoodDataManager(config)
        self.drink_manager = DrinkDataManager(config)

        # ---------- 回复器与图片管理 ----------
        self.responder = Responder(probability)
        plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.image_manager = ImageManager(config, plugin_dir)

        logger.info("吃什么/喝什么插件初始化成功")

    # ---------- 辅助方法 ----------

    @staticmethod
    def _sanitize_keywords(raw_keywords, default: list[str]) -> list[str]:
        """清理关键词配置，过滤空串，为空时回退默认值。"""
        if not raw_keywords or not isinstance(raw_keywords, list):
            return list(default)
        keywords = [k for k in raw_keywords if isinstance(k, str) and k.strip()]
        return keywords or list(default)

    @staticmethod
    def _build_keyword_pattern(keywords: list[str]) -> re.Pattern:
        """根据关键词列表构建正则模式。"""
        escaped_keywords = [re.escape(k) for k in keywords]
        return re.compile("|".join(escaped_keywords))

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_what_to_eat(self, event: AstrMessageEvent, *args, **kwargs):
        """
        处理消息，根据关键词决定是推荐食物、饮品还是连抽。

        Args:
            event: 消息事件
            **kwargs: AstrBot 框架传入的额外参数
        """
        # 获取消息文本内容
        message_text = event.message_str
        if not message_text:
            return

        # 判断触发类别（食物优先）
        if self.food_keyword_pattern.search(message_text):
            kind, keywords, manager = KIND_FOOD, self.food_keywords, self.food_manager
        elif self.drink_keyword_pattern.search(message_text):
            kind, keywords, manager = KIND_DRINK, self.drink_keywords, self.drink_manager
        else:
            return

        # 解析连抽次数（如 "吃什么x5"）
        pull_count = parse_pull_count(message_text, keywords) if self.multi_pull_enabled else 0

        try:
            # 立即阻止默认 LLM 请求
            event.should_call_llm(True)

            # 获取群组 ID 用于频率限制（私聊使用发送者 ID）
            group_id = event.get_group_id() or event.get_sender_id()

            # ---------- 连抽模式 ----------
            if pull_count >= 2:
                count = min(pull_count, self.multi_pull_max)
                items: list[str] = []
                for _ in range(count):
                    item = manager.get_random_item()
                    if item is None:
                        break
                    items.append(item)

                if items:
                    response_text = self.responder.format_multi_response(items, kind)
                    yield event.plain_result(response_text)
                else:
                    yield event.plain_result(self.responder.get_fallback_response())

                # 连抽整体只记录一次响应
                if self.rate_limiter:
                    self.rate_limiter.record_response(group_id)
                event.stop_event()
                return

            # ---------- 单抽模式 ----------
            force_recommend = False
            echo_cooldown_active = False
            if self.rate_limiter:
                # 使用原子操作检查并记录，避免竞态条件
                _, force_recommend = self.rate_limiter.check_and_record(group_id)
                echo_cooldown_active = self.rate_limiter.is_in_echo_cooldown(group_id)

            # 决定是否推荐
            should_recommend = force_recommend or echo_cooldown_active or self.responder.should_recommend()

            if should_recommend:
                # 推荐（强制或按概率）
                if manager.has_items():
                    item = manager.get_random_item()
                    response_text = self.responder.get_item_response(item, kind)

                    # 尝试获取图片
                    image_path = self.image_manager.get_random_image(item)

                    if image_path:
                        # 发送图文消息
                        yield event.make_result().message(response_text).file_image(image_path)
                    else:
                        # 无图片，只发送文字
                        yield event.plain_result(response_text)
                else:
                    yield event.plain_result(self.responder.get_fallback_response())
            else:
                # 复读回复（不发送图片，保持简洁）
                response_text = self.responder.get_echo_response(kind)
                yield event.plain_result(response_text)
                # 记录复读时间用于冷却追踪
                if self.rate_limiter:
                    self.rate_limiter.record_echo(group_id)

            event.stop_event()

        except Exception as e:
            logger.exception("吃什么/喝什么插件发生错误")
            try:
                yield event.plain_result("哎呀，出错了...")
                event.stop_event()
            except Exception as inner_e:
                # 区分原始异常和发送失败异常
                logger.error(f"发送错误消息失败: {inner_e}")
                # 检测可能的系统性错误（事件系统故障等）
                error_msg = str(inner_e).lower()
                if any(kw in error_msg for kw in ["event", "yield", "generator", "async"]):
                    logger.critical(f"检测到事件系统错误: {inner_e}")

    async def terminate(self) -> None:
        """插件卸载时调用。"""
        logger.info("吃什么/喝什么插件已终止")
