"""吃什么/喝什么推荐插件主文件（适配 AstrBot + SnowLuma）。"""

from __future__ import annotations

import os
import re

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.provider import ProviderRequest
from astrbot.api.star import Context, Star

from .food_data import DrinkDataManager, FoodDataManager
from .image_manager import ImageManager
from .rate_limiter import RateLimiter
from .responder import Responder
from .utils import parse_pull_count

# 触发类别常量
KIND_FOOD = "food"
KIND_DRINK = "drink"

# @bot / 唤醒消息处理模式常量
WAKE_MODE_COEXIST = "coexist"
WAKE_MODE_SKIP_GROUP = "skip_group_wake"
WAKE_MODE_SKIP_ALL = "skip_all_wake"
VALID_WAKE_MODES = {WAKE_MODE_COEXIST, WAKE_MODE_SKIP_GROUP, WAKE_MODE_SKIP_ALL}

# 事件附加字段键名（用于共存模式下把本次抽签结果同步提示给主链 LLM）
EXTRA_PICK_KEY = "_what_to_eat_pick_summary"


class WhatToEatPlugin(Star):
    """
    吃什么/喝什么推荐插件。

    核心特性：
    - 识别消息中的"吃什么"/"喝什么"关键词并随机推荐（无复读逻辑）
    - 支持关键词后跟 x数字（如"吃什么x5""瑞幸喝什么x3"）无重复连抽
    - 饮品支持自然语言品牌筛选（如"霸王茶姬喝什么""瑞幸喝啥"）
    - 完全不阻断 AstrBot 事件管道与上下文记录，不调用 stop_event() / should_call_llm(True)
    - 通过 context.send_message 发送推荐，避免置位 _has_send_oper 导致 @bot 主链 LLM 被拦截
    """

    def __init__(self, context: Context, config: AstrBotConfig) -> None:
        super().__init__(context)
        self.config = config

        # ---------- 吃什么关键词 ----------
        food_keywords = config.get("trigger_keywords", ["吃什么", "吃啥"])
        self.food_keywords = self._sanitize_keywords(food_keywords, ["吃什么", "吃啥"])
        self.food_keyword_pattern = self._build_keyword_pattern(self.food_keywords)
        logger.info(f"吃什么关键词: {self.food_keywords}")

        # ---------- 喝什么关键词 ----------
        drink_keywords = config.get("drink_keywords", ["喝什么", "喝啥"])
        self.drink_keywords = self._sanitize_keywords(drink_keywords, ["喝什么", "喝啥"])
        self.drink_keyword_pattern = self._build_keyword_pattern(self.drink_keywords)
        logger.info(f"喝什么关键词: {self.drink_keywords}")

        # ---------- @bot / 唤醒消息与上下文策略 ----------
        raw_wake_mode = str(config.get("wake_message_mode", WAKE_MODE_COEXIST)).strip()
        if raw_wake_mode not in VALID_WAKE_MODES:
            logger.warning(
                f"无效的 wake_message_mode={raw_wake_mode!r}，回退为 {WAKE_MODE_COEXIST}"
            )
            raw_wake_mode = WAKE_MODE_COEXIST
        self.wake_message_mode = raw_wake_mode
        self.inject_pick_to_llm = bool(config.get("inject_pick_to_llm", True))
        self.brand_filter_enabled = bool(config.get("brand_filter_enabled", True))
        logger.info(
            f"唤醒联动配置: wake_message_mode={self.wake_message_mode}, "
            f"inject_pick_to_llm={self.inject_pick_to_llm}, "
            f"brand_filter_enabled={self.brand_filter_enabled}"
        )

        # ---------- 连抽配置 ----------
        self.multi_pull_enabled = bool(config.get("multi_pull_enabled", True))
        self.multi_pull_max = max(2, int(config.get("multi_pull_max", 10)))
        logger.info(
            f"连抽配置: enabled={self.multi_pull_enabled}, max={self.multi_pull_max}"
        )

        # ---------- 防刷屏频率限制 ----------
        rate_limit_enabled = bool(config.get("rate_limit_enabled", True))
        rate_limit_max = int(config.get("rate_limit_max", 8))
        rate_limit_window = int(config.get("rate_limit_window_seconds", 60))
        if rate_limit_enabled:
            self.rate_limiter: RateLimiter | None = RateLimiter(
                max_responses=rate_limit_max,
                window_seconds=rate_limit_window,
            )
        else:
            self.rate_limiter = None

        # ---------- 数据管理器 ----------
        self.food_manager = FoodDataManager(config)
        self.drink_manager = DrinkDataManager(config)

        # ---------- 回复器与图片管理 ----------
        self.responder = Responder()
        plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.image_manager = ImageManager(config, plugin_dir)

        logger.info("吃什么/喝什么插件初始化成功")

    # ---------- 辅助方法 ----------

    @staticmethod
    def _sanitize_keywords(raw_keywords, default: list[str]) -> list[str]:
        """清理关键词配置，过滤空串并去重，为空时回退默认值。"""
        if not raw_keywords or not isinstance(raw_keywords, list):
            return list(default)
        keywords = [k.strip() for k in raw_keywords if isinstance(k, str) and k.strip()]
        return list(dict.fromkeys(keywords)) or list(default)

    @staticmethod
    def _build_keyword_pattern(keywords: list[str]) -> re.Pattern:
        """按长度降序构建关键词正则模式，避免短关键词抢先截断长关键词。"""
        sorted_keywords = sorted(keywords, key=len, reverse=True)
        escaped_keywords = [re.escape(k) for k in sorted_keywords]
        return re.compile("|".join(escaped_keywords))

    def _match_trigger(
        self, message_text: str
    ) -> tuple[str, list[str], FoodDataManager] | None:
        """匹配消息触发类别。若同时命中食物与饮品关键词，优先采用先出现的类别。"""
        food_match = self.food_keyword_pattern.search(message_text)
        drink_match = self.drink_keyword_pattern.search(message_text)

        if food_match and drink_match:
            if drink_match.start() < food_match.start():
                return KIND_DRINK, self.drink_keywords, self.drink_manager
            return KIND_FOOD, self.food_keywords, self.food_manager
        if food_match:
            return KIND_FOOD, self.food_keywords, self.food_manager
        if drink_match:
            return KIND_DRINK, self.drink_keywords, self.drink_manager
        return None

    def _should_skip_for_wake_mode(self, event: AstrMessageEvent) -> bool:
        """根据 wake_message_mode 判断是否应跳过本次抽签、完全让位给主链 LLM。"""
        if not getattr(event, "is_at_or_wake_command", False):
            return False

        if self.wake_message_mode == WAKE_MODE_SKIP_ALL:
            return True

        if self.wake_message_mode == WAKE_MODE_SKIP_GROUP:
            is_private = (
                event.is_private_chat()
                if hasattr(event, "is_private_chat")
                else not bool(event.get_group_id())
            )
            return not is_private

        return False

    async def _send_non_blocking(
        self,
        event: AstrMessageEvent,
        text: str,
        image_path: str | None = None,
    ) -> bool:
        """
        以不阻断主链 LLM 的方式发送消息。

        原理：
        AstrBot 的 ProcessStage 在进入默认 LLM 流程前会检查 `not event._has_send_oper`。
        无论是 `yield event.plain_result(...)` 还是 `await event.send(...)` 都会将
        `event._has_send_oper` 置为 True，从而跳过主链 LLM。
        通过 `self.context.send_message(event.unified_msg_origin, chain)` 主动发送：
        1. 完美适配 SnowLuma / OneBot v11 (aiocqhttp) 等平台；
        2. 不会置位 `event._has_send_oper`，@bot / 唤醒消息可继续正常进入主链 LLM；
        3. 若开启了 AstrBot 群聊消息历史，框架还会自动将该条推荐记录为 bot 历史消息。
        """
        chain = MessageChain().message(text)
        if image_path:
            chain.file_image(image_path)

        try:
            sent = await self.context.send_message(event.unified_msg_origin, chain)
            if sent:
                return True
            logger.warning(
                f"context.send_message 返回 False (umo={event.unified_msg_origin})"
            )
        except Exception as e:
            logger.warning(f"context.send_message 发送失败，尝试安全处理: {e}")

        return False

    # ---------- 事件监听 ----------

    @filter.event_message_type(filter.EventMessageType.ALL, priority=-10)
    async def on_what_to_eat(self, event: AstrMessageEvent, *args, **kwargs):
        """
        处理消息，识别食物/饮品触发词并发送推荐。

        注意：
        - 优先级设为 -10，确保内置群聊历史记录（LTM）与常规指令/上下文插件先执行；
        - 全程不调用 event.stop_event() 与 event.should_call_llm(True)，确保消息正常进入
          bot 上下文，且 @bot 消息可继续触发主链 LLM 回复。
        """
        # 防止机器人自身消息触发循环
        self_id = event.get_self_id()
        sender_id = event.get_sender_id()
        if self_id and sender_id and str(self_id) == str(sender_id):
            return

        message_text = (event.message_str or "").strip()
        if not message_text:
            return

        matched = self._match_trigger(message_text)
        if not matched:
            return

        # 若配置了唤醒消息让位策略，直接放行给主链 LLM
        if self._should_skip_for_wake_mode(event):
            logger.debug(
                f"命中唤醒让位策略 ({self.wake_message_mode})，跳过抽签并交由主链 LLM 处理"
            )
            return

        kind, keywords, manager = matched
        pull_count = (
            parse_pull_count(message_text, keywords) if self.multi_pull_enabled else 0
        )

        # 防刷屏 / 防多 Bot 互刷频率限制（超限时静默跳过，且同样不阻断事件与 LLM）
        group_id = event.get_group_id() or event.get_sender_id()
        if self.rate_limiter and not self.rate_limiter.check_and_record(group_id):
            return

        # 饮品场景支持自然品牌筛选（如 "瑞幸喝什么" / "霸王茶姬喝啥x3"）
        brand: str | None = None
        if kind == KIND_DRINK and self.brand_filter_enabled:
            brand = manager.detect_brand_in_text(message_text)

        try:
            image_path: str | None = None
            pick_summary: str | None = None

            if pull_count >= 2:
                # ---------- 无重复连抽模式 ----------
                count = min(pull_count, self.multi_pull_max)
                items = manager.get_random_items(count, brand=brand)
                if items:
                    response_text = self.responder.format_multi_response(
                        items, kind, brand=brand
                    )
                    pick_summary = "、".join(items)
                else:
                    response_text = self.responder.get_fallback_response()
            else:
                # ---------- 单抽推荐模式 ----------
                item = manager.get_random_item(brand=brand)
                if item is not None:
                    response_text = self.responder.get_item_response(item, kind)
                    image_path = self.image_manager.get_random_image(item)
                    pick_summary = item
                else:
                    response_text = self.responder.get_fallback_response()

            sent = await self._send_non_blocking(event, response_text, image_path)

            if sent:
                # 若本次消息将进入主链 LLM，记录本次抽签结果供 on_llm_request 注入参考
                if (
                    pick_summary
                    and self.inject_pick_to_llm
                    and getattr(event, "is_at_or_wake_command", False)
                ):
                    event.set_extra(EXTRA_PICK_KEY, pick_summary)
                return

            # 仅当平台不支持 context.send_message（如 qq_official）且当前非唤醒消息时，
            # 才降级使用 yield 发送，避免唤醒场景下意外阻断主链 LLM。
            if not getattr(event, "is_at_or_wake_command", False):
                if image_path:
                    yield event.make_result().message(response_text).file_image(image_path)
                else:
                    yield event.plain_result(response_text)
            else:
                logger.warning(
                    "当前平台不支持主动发送，为保证 @bot 主链 LLM 正常回复，已放弃降级 yield"
                )

        except Exception:
            logger.exception("吃什么/喝什么插件处理消息时发生异常")

    @filter.on_llm_request()
    async def on_llm_request_inject_pick(
        self, event: AstrMessageEvent, req: ProviderRequest
    ) -> None:
        """
        在 coexist 模式下，将本条消息刚刚抽出的推荐结果作为临时系统提示同步给主链 LLM，
        让大模型回复能自然承接插件刚刚发送的推荐，且不污染持久化对话历史。
        """
        if not self.inject_pick_to_llm:
            return

        pick_summary = event.get_extra(EXTRA_PICK_KEY)
        if not pick_summary:
            return

        # 消费后移除，确保只作用于当前这次 LLM 请求
        if hasattr(event, "_extras") and isinstance(event._extras, dict):
            event._extras.pop(EXTRA_PICK_KEY, None)
        else:
            event.set_extra(EXTRA_PICK_KEY, None)

        hint = (
            f"\n[插件上下文补充：你刚刚已经通过随机抽签向用户推荐了「{pick_summary}」。"
            "请结合用户的具体需求和上下文自然回应，可以顺着这个推荐点评或延伸，也可以按用户情况给出其他建议，不必机械重复推荐原话。]"
        )
        req.system_prompt = (req.system_prompt or "") + hint

    async def terminate(self) -> None:
        """插件卸载时调用。"""
        logger.info("吃什么/喝什么插件已终止")
