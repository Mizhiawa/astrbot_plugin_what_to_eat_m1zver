"""图片管理模块。"""

from __future__ import annotations

import os
import random
import re
from typing import TYPE_CHECKING

from astrbot.api import logger

if TYPE_CHECKING:
    from astrbot.api import AstrBotConfig


class ImageManager:
    """管理食物/饮品配图，支持从文件夹自动扫描和 WebUI 配置上传两种方式。"""

    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}

    def __init__(self, config: AstrBotConfig, plugin_dir: str) -> None:
        """
        初始化图片管理器。

        Args:
            config: 插件配置
            plugin_dir: 插件根目录路径
        """
        self.config = config
        self.plugin_dir = plugin_dir
        self.images_dir = os.path.join(plugin_dir, "images")

        self.scanned_images = self._scan_images_folder()
        self.config_images = self._scan_config_images(config)
        self.all_images = self._merge_images(self.scanned_images, self.config_images)

        logger.info(
            f"图片管理器初始化完成: "
            f"文件夹扫描 {len(self.scanned_images)} 项, "
            f"配置上传 {len(self.config_images)} 项"
        )

    def _scan_images_folder(self) -> dict[str, list[str]]:
        """
        扫描 images 文件夹，根据文件名匹配食物/饮品。

        支持文件名格式：
        - 黄焖鸡米饭.jpg
        - 黄焖鸡米饭_1.jpg
        - 霸王茶姬-伯牙绝弦.png
        - 霸王茶姬-伯牙绝弦_1.png
        """
        result: dict[str, list[str]] = {}

        if not os.path.isdir(self.images_dir):
            logger.debug(f"图片目录不存在: {self.images_dir}")
            return result

        try:
            for filename in os.listdir(self.images_dir):
                filepath = os.path.join(self.images_dir, filename)
                if not os.path.isfile(filepath):
                    continue

                ext = os.path.splitext(filename)[1].lower()
                if ext not in self.IMAGE_EXTENSIONS:
                    continue

                item_name = self._extract_item_name(filename)
                if item_name:
                    result.setdefault(item_name, []).append(filepath)
        except OSError as e:
            logger.warning(f"扫描图片目录失败: {e}")

        for item_name in result:
            result[item_name].sort()

        return result

    @staticmethod
    def _extract_item_name(filename: str) -> str | None:
        """从文件名提取项目名称（移除扩展名与末尾的 _数字 / -数字 序号后缀）。"""
        name_without_ext = os.path.splitext(filename)[0]
        cleaned_name = re.sub(r"[_-]\d+$", "", name_without_ext).strip()
        return cleaned_name or None

    def has_images(self, item_name: str) -> bool:
        """检查项目是否有绑定图片。"""
        if not item_name:
            return False
        return bool(self.all_images.get(item_name.strip()))

    def get_random_image(self, item_name: str) -> str | None:
        """获取项目的随机可用图片路径（兼容 "品牌-产品名" 与纯名称）。"""
        if not item_name:
            return None

        key = item_name.strip()
        image_paths = self.all_images.get(key)

        # 若未直接匹配 "品牌-产品名"，尝试按产品名部分匹配
        if not image_paths and "-" in key:
            product_only = key.split("-", 1)[1].strip()
            if product_only:
                image_paths = self.all_images.get(product_only)

        if image_paths:
            existing_paths = [p for p in image_paths if os.path.isfile(p)]
            if existing_paths:
                return random.choice(existing_paths)

        return None

    def get_all_foods_with_images(self) -> list[str]:
        """获取所有有图片配置的项目名称列表。"""
        return list(self.all_images.keys())

    def _scan_config_images(self, config: AstrBotConfig) -> dict[str, list[str]]:
        """从配置中读取 WebUI 上传的图片。"""
        result: dict[str, list[str]] = {}

        uploaded_images = config.get("uploaded_images", [])
        if not uploaded_images or not isinstance(uploaded_images, list):
            return result

        for filepath in uploaded_images:
            if not isinstance(filepath, str) or not filepath.strip():
                continue

            filename = os.path.basename(filepath)
            item_name = self._extract_item_name(filename)
            if item_name:
                full_path = self._resolve_path(filepath.strip())
                result.setdefault(item_name, []).append(full_path)

        return result

    def _resolve_path(self, raw_path: str) -> str:
        """将配置中的路径解析为可用绝对路径，兼容 Linux Docker 下的不同数据目录结构。"""
        if os.path.isabs(raw_path):
            return raw_path

        # 常见候选根目录：插件目录、插件上级 data/plugins、data 目录、当前工作目录
        plugin_parent = os.path.dirname(self.plugin_dir)
        data_root = os.path.dirname(plugin_parent)
        candidates = [
            os.path.join(self.plugin_dir, raw_path),
            os.path.join(data_root, raw_path),
            os.path.join(os.getcwd(), raw_path),
            os.path.join(os.getcwd(), "data", raw_path),
        ]
        for candidate in candidates:
            if os.path.isfile(candidate):
                return candidate

        return candidates[0]

    @staticmethod
    def _merge_images(
        scanned: dict[str, list[str]],
        config: dict[str, list[str]],
    ) -> dict[str, list[str]]:
        """合并文件夹扫描与配置上传的图片映射。"""
        result: dict[str, list[str]] = {k: list(v) for k, v in scanned.items()}
        for item_name, image_paths in config.items():
            result.setdefault(item_name, []).extend(image_paths)

        for item_name in result:
            result[item_name] = sorted(dict.fromkeys(result[item_name]))

        return result

    def reload(self) -> None:
        """重新扫描图片（用于热重载）。"""
        self.scanned_images = self._scan_images_folder()
        self.config_images = self._scan_config_images(self.config)
        self.all_images = self._merge_images(self.scanned_images, self.config_images)
        logger.info(f"图片配置已重载: {len(self.all_images)} 个项目有图片")
