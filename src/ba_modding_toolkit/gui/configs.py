# gui/configs.py

import os
import tkinter as tk
from pathlib import Path
from dataclasses import dataclass
from typing import Annotated, Any, TYPE_CHECKING, get_type_hints
import toml

if TYPE_CHECKING:
    from .app import App

from ..utils import DEFAULT_BLEED_ALPHA_THRESHOLD, detect_BA_region, get_BA_path, EXE_DIR
from ..i18n import t, i18n_manager
from ..naming import CharacterInternalIDMap
from ..core.archive import DEFAULT_ZIP_NAME_TEMPLATE


@dataclass
class ConfigMeta:
    """配置项元数据"""
    group: str           # TOML 中的 [Section]
    default: Any         # 默认值或返回默认值的函数
    key: str | None = None  # TOML 中的键名，默认取变量名去掉 _var
    depends_on: str | None = None  # 依赖的变量名（如 "spine_converter_path_var"）


def _get_default_game_dir() -> str:
    """获取默认游戏目录（国际服）"""
    return get_BA_path("global") or ""


def _get_default_game_dir_japan() -> str:
    """获取默认游戏目录（日服）"""
    return get_BA_path("japan") or ""


def _get_default_file_source() -> str:
    """获取默认文件源"""
    return f"windows_{detect_BA_region() or 'global'}"


def _get_default_android_global_dir() -> str:
    """获取默认 Android 国际服目录"""
    return "/storage/emulated/0/Android/data/com.nexon.bluearchive/files/PUB/Resource/"


def _get_default_android_japan_dir() -> str:
    """获取默认 Android 日服目录"""
    return "/storage/emulated/0/Android/data/com.Yostar JP.BlueArchive/files/"


class ConfigMixin:
    """配置项定义 Mixin"""
    
    # Directories
    file_source_var: Annotated[tk.StringVar, ConfigMeta("Directories", _get_default_file_source)]
    game_resource_dir_var: Annotated[tk.StringVar, ConfigMeta("Directories", _get_default_game_dir)]
    game_resource_dir_japan_var: Annotated[tk.StringVar, ConfigMeta("Directories", _get_default_game_dir_japan)]
    game_dir_android_global_var: Annotated[tk.StringVar, ConfigMeta("Directories", _get_default_android_global_dir)]
    game_dir_android_japan_var: Annotated[tk.StringVar, ConfigMeta("Directories", _get_default_android_japan_dir)]
    
    # AppSettings
    language_var: Annotated[tk.StringVar, ConfigMeta("AppSettings", "")]
    output_dir_var: Annotated[tk.StringVar, ConfigMeta("AppSettings", str(EXE_DIR / "output"))]
    max_workers_var: Annotated[tk.IntVar, ConfigMeta("AppSettings", 4)]
    
    # SaveOptions (原 GlobalOptions)
    extra_bytes_var: Annotated[tk.StringVar, ConfigMeta("SaveOptions", "0x08080808")]
    enable_crc_correction_var: Annotated[tk.StringVar, ConfigMeta("SaveOptions", "auto")]
    create_backup_var: Annotated[tk.BooleanVar, ConfigMeta("SaveOptions", True)]
    compression_method_var: Annotated[tk.StringVar, ConfigMeta("SaveOptions", "lzma")]
    skip_unchanged_var: Annotated[tk.BooleanVar, ConfigMeta("SaveOptions", True)]
    zip_output_var: Annotated[tk.BooleanVar, ConfigMeta("SaveOptions", False)]
    zip_name_template_var: Annotated[tk.StringVar, ConfigMeta("SaveOptions", DEFAULT_ZIP_NAME_TEMPLATE, depends_on="zip_output_var")]
    
    # ResourceTypes
    replace_texture2d_var: Annotated[tk.BooleanVar, ConfigMeta("ResourceTypes", True)]
    replace_textasset_var: Annotated[tk.BooleanVar, ConfigMeta("ResourceTypes", True)]
    replace_mesh_var: Annotated[tk.BooleanVar, ConfigMeta("ResourceTypes", True)]
    replace_animationclip_var: Annotated[tk.BooleanVar, ConfigMeta("ResourceTypes", True)]
    replace_font_var: Annotated[tk.BooleanVar, ConfigMeta("ResourceTypes", True)]
    replace_all_var: Annotated[tk.BooleanVar, ConfigMeta("ResourceTypes", False)]
    
    # SpineConverter
    spine_converter_path_var: Annotated[tk.StringVar, ConfigMeta("SpineConverter", "")]
    enable_spine_conversion_var: Annotated[tk.BooleanVar, ConfigMeta("SpineConverter", False, depends_on="spine_converter_path_var")]
    target_spine_version_var: Annotated[tk.StringVar, ConfigMeta("SpineConverter", "4.2.33")]
    
    # SpineDowngrade
    enable_spine_downgrade_var: Annotated[tk.BooleanVar, ConfigMeta("SpineDowngrade", False, depends_on="spine_converter_path_var")]
    spine_downgrade_version_var: Annotated[tk.StringVar, ConfigMeta("SpineDowngrade", "3.8.75", depends_on="enable_spine_downgrade_var")]
    scale_atlas_var: Annotated[tk.BooleanVar, ConfigMeta("SpineDowngrade", False, depends_on="enable_spine_downgrade_var")]

    # SpineViewer
    render_backend_var: Annotated[tk.StringVar, ConfigMeta("SpineViewer", "spine_viewer")]
    spine_viewer_path_var: Annotated[tk.StringVar, ConfigMeta("SpineViewer", "")]
    spine2dump_path_var: Annotated[tk.StringVar, ConfigMeta("SpineViewer", "")]
    check_animations_var: Annotated[tk.BooleanVar, ConfigMeta("SpineViewer", False, depends_on="spine_viewer_path_var")]
    preview_thumbnail_size_var: Annotated[tk.IntVar, ConfigMeta("SpineViewer", 768)]
    mod_install_render_preview_var: Annotated[tk.BooleanVar, ConfigMeta("SpineViewer", True, depends_on="spine_viewer_path_var")]

    # Mod Backup
    mod_backup_path_var: Annotated[tk.StringVar, ConfigMeta("Directories", str(EXE_DIR / "output" / "backup"))]

    # CharacterMap
    bacii_map_path_var: Annotated[tk.StringVar, ConfigMeta("BACIIMap", str(EXE_DIR / "Addons" / "BA-Characters-Internal-ID.csv"))]
    character_index_column_var: Annotated[tk.StringVar, ConfigMeta("BACIIMap", "file_id")]
    character_name_field_var: Annotated[tk.StringVar, ConfigMeta("BACIIMap", CharacterInternalIDMap.DEFAULT_NAME_FIELD)]

    # Tabs
    enable_spine38_namefix_var: Annotated[tk.BooleanVar, ConfigMeta("Tabs", False)]
    enable_bleed_var: Annotated[tk.BooleanVar, ConfigMeta("Tabs", False)]
    bleed_alpha_threshold_var: Annotated[tk.IntVar, ConfigMeta("Tabs", DEFAULT_BLEED_ALPHA_THRESHOLD, depends_on="enable_bleed_var")]
    unpack_atlas_var: Annotated[tk.BooleanVar, ConfigMeta("Tabs", False)]
    enable_spine_preview_var: Annotated[tk.BooleanVar, ConfigMeta("Tabs", False)]
    render_preview_var: Annotated[tk.BooleanVar, ConfigMeta("Tabs", False, depends_on="spine_viewer_path_var")]

    # Tools
    report_format_var: Annotated[tk.StringVar, ConfigMeta("Tools", "list")]
    report_render_preset_var: Annotated[tk.StringVar, ConfigMeta("Tools", "low")]

    # ADB
    adb_path_var: Annotated[tk.StringVar, ConfigMeta("ADB", "adb")]
    adb_device_var: Annotated[tk.StringVar, ConfigMeta("ADB", "")]
    adb_cache_dir_var: Annotated[tk.StringVar, ConfigMeta("ADB", str(EXE_DIR / "Addons" / "adb_cache"))]

    # --- 配置变量反射机制 ---

    def init_shared_variables(self):
        """初始化所有配置变量 - 通过 Annotated 类型提示自动处理"""
        self._config_specs: dict[str, ConfigMeta] = {}

        hints = get_type_hints(type(self), include_extras=True)
        for var_name, hint in hints.items():
            if not hasattr(hint, '__metadata__'):
                continue

            var_type = hint.__origin__
            meta: ConfigMeta = hint.__metadata__[0]

            var_instance = var_type()
            setattr(self, var_name, var_instance)
            self._config_specs[var_name] = meta

            default = meta.default() if callable(meta.default) else meta.default
            var_instance.set(default)

        # 特殊处理：语言设置
        self.language_var.set(i18n_manager.lang)
        self.available_languages = i18n_manager.get_available_languages()

    def _set_default_values(self):
        """重置所有配置变量为默认值"""
        hints = get_type_hints(type(self), include_extras=True)
        for var_name, hint in hints.items():
            if not hasattr(hint, '__metadata__'):
                continue

            meta: ConfigMeta = hint.__metadata__[0]
            var = getattr(self, var_name)
            default = meta.default() if callable(meta.default) else meta.default
            var.set(default)


class ConfigManager:
    """配置管理类，负责保存和读取应用设置到config.toml文件"""
    
    def __init__(self, config_file="config.toml"):
        self.config_file = Path(config_file)
        
    def save_config(self, app: "App"):
        """保存当前应用配置到文件"""
        try:
            data: dict[str, dict] = {}
            for var_name, meta in app._config_specs.items():
                if meta.group not in data:
                    data[meta.group] = {}
                var = getattr(app, var_name)
                key = meta.key or var_name.removesuffix("_var")
                data[meta.group][key] = var.get()
            
            with open(self.config_file, 'w', encoding='utf-8') as f:
                toml.dump(data, f)
            return True
        except Exception as e:
            print(t("log.config.save_failed", error=e))
            return False
    
    def load_config(self, app: "App"):
        """从文件加载配置到应用实例"""
        try:
            if not self.config_file.exists():
                return False
            
            with open(self.config_file, 'r', encoding='utf-8') as f:
                data = toml.load(f)
            
            for var_name, meta in app._config_specs.items():
                group_data = data.get(meta.group, {})
                key = meta.key or var_name.removesuffix("_var")
                var = getattr(app, var_name)
                if key in group_data:
                    var.set(group_data[key])
                elif callable(meta.default):
                    var.set(meta.default())
                else:
                    var.set(meta.default)
            
            return True
        except Exception as e:
            print(t("message.process_failed", error=e))
            return False
