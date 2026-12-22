"""回复逻辑模块（已移除复读相关功能）。"""

from __future__ import annotations

import random


class Responder:
    """处理食物与饮品推荐文案格式化。"""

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

    def get_item_response(self, item: str | None, kind: str = "food") -> str:
        """
        生成单次推荐回复（食物或饮品）。

        Args:
            item: 项目名称（食物/饮品），None 时返回兜底消息
            kind: 类别，food / drink

        Returns:
            推荐消息文本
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

    def format_multi_response(
        self,
        items: list[str],
        kind: str = "food",
        brand: str | None = None,
    ) -> str:
        """
        将多次抽取结果格式化为一次单行回复。

        结果以 "序号. 项目" 形式用空格分隔，避免换行被分段发送逻辑拆成多条消息。

        Args:
            items: 抽取到的项目列表
            kind: 类别（food / drink）
            brand: 可选的品牌筛选名

        Returns:
            单行文本，例如：🎲 连抽3次结果：1. 霸王茶姬-伯牙绝弦 2. ...
        """
        total = len(items)
        results = " ".join(f"{i}. {item}" for i, item in enumerate(items, 1))
        if brand:
            return f"🎲 {brand}连抽{total}次结果：{results}"
        return f"🎲 连抽{total}次结果：{results}"

    def get_fallback_response(self) -> str:
        """获取兜底回复（当没有可用项目时）。"""
        return "我想不到推荐什么...你自己决定吧！"
