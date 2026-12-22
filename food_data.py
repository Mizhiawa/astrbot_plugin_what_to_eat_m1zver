"""食物/饮品数据管理模块。"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING, Any

from astrbot.api import logger

from .default_data import BRAND_ALIASES, DEFAULT_DRINKS, DEFAULT_FOODS

if TYPE_CHECKING:
    from astrbot.api import AstrBotConfig


class FoodDataManager:
    """管理数据列表（内置 + 自定义），支持去重随机抽取与品牌定向筛选。

    默认管理食物列表（builtin_foods / custom_foods）；
    通过参数化配置键支持饮品等其他类别（见 DrinkDataManager）。
    """

    def __init__(
        self,
        config: AstrBotConfig,
        builtin_key: str = "builtin_foods",
        custom_key: str = "custom_foods",
        label: str = "食物",
        fallback_defaults: list[str] | None = None,
    ) -> None:
        """
        初始化数据管理器。

        Args:
            config: 插件配置 (AstrBotConfig)
            builtin_key: 内置列表的配置键名
            custom_key: 自定义列表的配置键名
            label: 类别名称（用于日志），如 "食物" / "饮品"
            fallback_defaults: 当配置中完全缺少内置键时的默认回退列表
        """
        self.config = config
        self.label = label
        if fallback_defaults is None and builtin_key == "builtin_foods":
            fallback_defaults = DEFAULT_FOODS
        self.fallback_defaults = list(fallback_defaults or [])

        # 当配置未提供 builtin_key（值为 None）时，回退至内置默认列表；
        # 若用户显式将其配置为空列表 []，则尊重用户配置。
        builtin_foods_raw = config.get(builtin_key, None)
        if builtin_foods_raw is None:
            self.builtin_foods = list(self.fallback_defaults)
        else:
            self.builtin_foods = self._sanitize_food_list(builtin_foods_raw, builtin_key)

        custom_foods_raw = config.get(custom_key, [])
        self.custom_foods = self._sanitize_food_list(custom_foods_raw, custom_key)

        self._cached_foods: list[str] | None = None
        self._cached_brands: dict[str, list[str]] | None = None

        logger.info(
            f"{label}数据管理器初始化完成: builtin={len(self.builtin_foods)}, "
            f"custom={len(self.custom_foods)}, total={len(self.get_all_foods())}"
        )

    def _sanitize_food_list(self, raw_value: Any, field_name: str) -> list[str]:
        """清理配置文件中的列表，过滤空值和非字符串项。"""
        if raw_value is None:
            return []

        if isinstance(raw_value, str):
            logger.warning(f"{field_name} 是字符串，正在转换为列表")
            return [raw_value.strip()] if raw_value.strip() else []

        if not isinstance(raw_value, list):
            logger.warning(
                f"{field_name} 类型异常 {type(raw_value).__name__}，使用空列表"
            )
            return []

        result: list[str] = []
        for item in raw_value:
            if isinstance(item, str) and item.strip():
                result.append(item.strip())
            else:
                logger.warning(f"跳过 {field_name} 中的无效项: {item!r}")

        return result

    def clear_cache(self) -> None:
        """清除缓存的数据列表。配置热重载时调用。"""
        self._cached_foods = None
        self._cached_brands = None
        logger.debug(f"{self.label}缓存已清除")

    def get_all_foods(self) -> list[str]:
        """获取内置与自定义合并去重后的全部项目列表。"""
        if self._cached_foods is not None:
            return self._cached_foods

        all_foods = self.builtin_foods + self.custom_foods
        self._cached_foods = list(dict.fromkeys(all_foods))
        return self._cached_foods

    def get_brand_map(self) -> dict[str, list[str]]:
        """解析 "品牌-产品名" 条目，构建品牌名 -> 产品列表映射。"""
        if self._cached_brands is not None:
            return self._cached_brands

        brand_map: dict[str, list[str]] = {}
        for item in self.get_all_foods():
            if "-" in item:
                brand, product = item.split("-", 1)
                brand = brand.strip()
                if brand and product.strip():
                    brand_map.setdefault(brand, []).append(item)

        self._cached_brands = brand_map
        return brand_map

    def detect_brand_in_text(self, message_text: str) -> str | None:
        """检测消息文本中是否提到了某个已知品牌名或简称。"""
        if not message_text:
            return None

        brand_map = self.get_brand_map()
        if not brand_map:
            return None

        text_lower = message_text.lower()

        # 优先匹配完整的品牌名（按长度降序，避免短名称误截断）
        for brand in sorted(brand_map.keys(), key=len, reverse=True):
            if brand.lower() in text_lower:
                return brand

        # 其次匹配内置常见品牌简称（按长度降序）
        for alias in sorted(BRAND_ALIASES.keys(), key=len, reverse=True):
            target_brand = BRAND_ALIASES[alias]
            if target_brand in brand_map and alias.lower() in text_lower:
                return target_brand

        return None

    def get_items_for_brand(self, brand: str | None) -> list[str]:
        """按品牌获取候选列表；未指定品牌时返回全量列表。"""
        if not brand:
            return self.get_all_foods()
        return self.get_brand_map().get(brand, [])

    def get_random_food(self, brand: str | None = None) -> str | None:
        """获取单个随机项。"""
        items = self.get_items_for_brand(brand)
        if not items:
            return None
        return random.choice(items)

    def get_random_item(self, brand: str | None = None) -> str | None:
        """获取单个随机项（通用名）。"""
        return self.get_random_food(brand=brand)

    def get_random_items(self, count: int, brand: str | None = None) -> list[str]:
        """无放回随机抽取多个不重复项目（用于连抽模式）。"""
        if count <= 0:
            return []
        items = self.get_items_for_brand(brand)
        if not items:
            return []
        sample_size = min(count, len(items))
        return random.sample(items, sample_size)

    def has_foods(self) -> bool:
        """检查是否有可用项目。"""
        return len(self.get_all_foods()) > 0

    def has_items(self) -> bool:
        """检查是否有可用项目（通用名）。"""
        return self.has_foods()


class DrinkDataManager(FoodDataManager):
    """管理饮品数据，从配置的 builtin_drinks / custom_drinks 读取。"""

    def __init__(self, config: AstrBotConfig) -> None:
        super().__init__(
            config,
            builtin_key="builtin_drinks",
            custom_key="custom_drinks",
            label="饮品",
            fallback_defaults=DEFAULT_DRINKS,
        )
