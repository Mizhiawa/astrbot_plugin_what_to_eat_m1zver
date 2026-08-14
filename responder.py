"""回复逻辑模块。"""

from __future__ import annotations

import random

from astrbot.api import logger


class Responder:
    """处理消息回复逻辑。"""

    # 复读回复固定内容
    ECHO_FOOD = "是啊，吃什么"
    ECHO_DRINK = "是啊，喝什么"

    # 食物推荐模板
    RECOMMEND_TEMPLATES = [
        "要不吃{food}？",
        "试试{food}吧！",
        "{food}怎么样？",
        "推荐你吃{food}！",
        "今天吃{food}吧！",
        "{food}了解一下？",
    ]

    # 饮品推荐模板
    DRINK_TEMPLATES = [
        "要不喝{drink}？",
        "试试{drink}吧！",
        "{drink}怎么样？",
        "推荐你喝{drink}！",
        "今天喝{drink}吧！",
        "{drink}了解一下？",
    ]

    def __init__(self, probability: float = 1.0) -> None:
        """
        初始化回复器。

        Args:
            probability: 推荐的概率 (0.0-1.0)
                        默认为 1.0（总是推荐，不复读）
        """
        self.probability = max(0.0, min(1.0, float(probability)))
        logger.info(f"回复器初始化完成: probability={self.probability}")

    def should_recommend(self) -> bool:
        """
        根据概率决定是否推荐。

        Returns:
            推荐返回 True，复读返回 False
        
        说明:
            - probability=0.0: 从不推荐（始终复读）
            - probability=1.0: 总是推荐（从不复读）
        """
        return random.random() < self.probability

    def get_echo_response(self, kind: str = "food") -> str:
        """
        获取复读回复。

        Args:
            kind: 类别，food 为 "是啊，吃什么"，drink 为 "是啊，喝什么"

        Returns:
            固定的复读消息
        """
        if kind == "drink":
            return self.ECHO_DRINK
        return self.ECHO_FOOD

    def get_item_response(self, item: str | None, kind: str = "food") -> str:
        """
        生成推荐回复（食物或饮品）。

        Args:
            item: 项目名称（食物/饮品），None 时返回兜底消息
            kind: 类别，food / drink

        Returns:
            推荐消息
        """
        if item is None:
            return self.get_fallback_response()
        if kind == "drink":
            template = random.choice(self.DRINK_TEMPLATES)
            return template.format(drink=item)
        template = random.choice(self.RECOMMEND_TEMPLATES)
        return template.format(food=item)

    def get_food_response(self, food: str | None) -> str:
        """兼容旧方法名：生成食物推荐回复。"""
        return self.get_item_response(food, "food")

    def format_multi_response(self, items: list[str], kind: str = "food") -> str:
        """
        将多次抽取结果格式化为一次单行回复。

        结果以"序号. 项目"形式用空格分隔，避免换行被其他插件的
        分段/逐句发送逻辑拆成多条消息。

        Args:
            items: 抽取到的项目列表
            kind: 类别（food / drink），当前仅用于语义扩展

        Returns:
            单行文本，例如：🎲 连抽3次结果：1. 奶茶 2. 咖啡 3. 可乐
        """
        total = len(items)
        results = " ".join(f"{i}. {item}" for i, item in enumerate(items, 1))
        return f"🎲 连抽{total}次结果：{results}"

    def get_fallback_response(self) -> str:
        """
        获取兜底回复（当没有可用项目时）。

        Returns:
            兜底消息
        """
        return "我想不到推荐什么...你自己决定吧！"
