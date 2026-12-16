# gui/app.py

import sys
import tkinter as tk
from tkinter import messagebox
import urllib.request
from dataclasses import dataclass, fields
from functools import partial
import ttkbootstrap as tb
from pathlib import Path
from PIL import ImageTk

from ..i18n import i18n_manager, t, get_system_language, get_locale_dir
from ..utils import get_environment_info, get_version_info, parse_hex_bytes, EXE_DIR, PACKAGE_DIR
from ..models import SaveOptions, SkelConvertOptions, AnimCheckOptions, FilePair
from ..core.archive import DEFAULT_ZIP_NAME_TEMPLATE, pack_output_zip
from ..spine import SpineBackend, RenderBackendName, get_spine_backend
from ..bundle import Bundle
from ..adb import ADBManager, ADBFileIndex, ADBCache, ADBFileSource, LocalFileSource, FileSourceAdapter
from ..naming import CharacterInternalIDMap
from .components import Theme, Logger, UIComponents, create_log_area
from .configs import ConfigManager, ConfigMixin
from .windows import SettingsDialog, FileListWindow
from .tabs import *


@dataclass
class Tabs:
    """所有功能 Tab 的注册表，支持 app.tabs.<名称> 属性访问

    字段名与 i18n 键 ui.tabs.<字段名> 一一对应，声明顺序即侧边栏显示顺序。
    """
    mod_update: ModUpdateTab
    batch_update: BatchUpdateTab
    mod_install: ModInstallTab
    crc_tool: CrcToolTab
    asset_packer: AssetPackerTab
    asset_extractor: AssetExtractorTab
    adb_push: AdbPushTab
    tools: ToolsTab

    def with_titles(self) -> list[tuple[TabFrame, str]]:
        """返回 (tab, 标题) 列表（顺序与字段声明顺序一致）"""
        titles = [
            t("ui.tabs.mod_update"),
            t("ui.tabs.batch_update"),
            t("ui.tabs.mod_install"),
            t("ui.tabs.crc_tool"),
            t("ui.tabs.asset_packer"),
            t("ui.tabs.asset_extractor"),
            t("ui.tabs.adb_push"),
            t("ui.tabs.tools"),
        ]
        return [(getattr(self, f.name), title) for f, title in zip(fields(self), titles)]


class App(tb.Frame, ConfigMixin):
    def __init__(self, master: tk.Tk):
        super().__init__(master)
        self.master: tk.Tk = master
        self.setup_main_window()
        self.config_manager = ConfigManager(self.exe_dir / "config.toml")
        self.init_shared_variables()

        # 角色映射表（配置加载后自动加载）
        self.char_map = CharacterInternalIDMap()

        # 在创建UI组件前加载配置，确保语言设置正确
        self.load_config_on_startup()

        # 加载角色映射表
        self._load_character_mapping()

        self.create_widgets()
        self.logger.status(t("status.ready"))

    def setup_main_window(self):
        # 窗口标题带上版本号（如 "BA Modding Toolkit v1.2.3"）
        # 非 release 构建时附带短 commit hash
        info = get_version_info()
        version = info.get("version", "")
        title = t("ui.app_title")
        if version:
            title += f" v{version}"
        if not info.get("tag", ""):
            commit_short = info.get("commit_hash_short", "")
            if commit_short:
                title += f" ({commit_short})"
        self.master.title(title)
        self.master.geometry("800x1000")

        # 设置路径
        # exe_dir: 程序所在目录（打包后为 exe 目录，开发环境为项目根目录）
        self.exe_dir = EXE_DIR
        # root_path: 包资源根目录（打包后为 nuitka 解压的资源目录，开发环境为 src/ba_modding_toolkit/）
        self.root_path = PACKAGE_DIR

        # 设置窗口图标
        print(f"exe_dir: {self.exe_dir}")
        print(f"root_path: {self.root_path}")
        self.setup_icon(self.master)

    def setup_icon(self, window: tk.Toplevel):
        """设置窗口图标"""
        if sys.platform == "win32":
            # Windows 下使用 iconbitmap 设置 .ico：映射前设置也会由 Tk 在创建
            # wrapper 时应用，图标随窗口首次绘制立即显示（iconphoto 做不到这点）
            icon_path = self.root_path / "assets" / "eligma.ico"
            if not icon_path.exists():
                print(f"图标文件不存在: {icon_path}")
                return
            window.iconbitmap(str(icon_path))
        else:
            # 非 Windows 平台使用 iconphoto 设置 png（iconbitmap 不支持 ico 格式）
            icon_path = self.root_path / "assets" / "eligma.png"
            if not icon_path.exists():
                print(f"图标文件不存在: {icon_path}")
                return
            image = ImageTk.PhotoImage(master=window, file=str(icon_path))
            window._icon_image = image  # 保留引用，防止被 GC 回收导致图标丢失
            window.iconphoto(True, image)

    def _load_character_mapping(self):
        """加载角色ID映射表 CSV"""
        path = self.bacii_map_path_var.get().strip()
        if path:
            self.char_map.load(Path(path), index_column=self.character_index_column_var.get().strip())

    def create_widgets(self):
        # 使用grid布局确保status_widget固定在底部
        self.master.grid_rowconfigure(0, weight=1)  # 主内容区域可扩展
        self.master.grid_columnconfigure(0, weight=1)  # 主内容区域可扩展
        
        # 创建主内容框架
        main_frame = tb.Frame(self.master)
        main_frame.grid(row=0, column=0, sticky="nsew", padx=10, pady=10)
        
        # 主内容框架也使用grid布局
        main_frame.grid_rowconfigure(1, weight=1)  # notebook区域可扩展
        main_frame.grid_columnconfigure(0, weight=1)
        
        # 使用可拖动的 PanedWindow 作为主内容区域
        paned_window = tb.Panedwindow(main_frame, orient="vertical", bootstyle="secondary")
        paned_window.grid(row=1, column=0, sticky="nsew")

        # 上方控制面板
        top_frame = tb.Frame(paned_window)
        paned_window.add(top_frame, weight=1)

        # 下方日志区域
        log_panel_frame = tb.Frame(paned_window)
        paned_window.add(log_panel_frame, weight=0)

        # 创建日志区域（需要在侧边栏之前创建，因为侧边栏会创建Tab，Tab需要logger）
        self.log_scrolled_wrapper = create_log_area(log_panel_frame)
        self.log_text = self.log_scrolled_wrapper.text

        # 底部状态栏 - 固定在窗口底部
        self.status_label = tb.Label(self.master, relief=tk.SUNKEN, padding=(5,0),
                                     font=Theme.STATUS_BAR_FONT, bootstyle="inverse-bg")
        self.status_label.grid(row=1, column=0, sticky="ew", padx=0, pady=0)  # 使用grid固定在底部，无边距
        
        self.logger = Logger(self.master, self.log_text, self.status_label)
        
        # 创建侧边栏导航布局（logger创建后才能创建Tab）
        self.create_sidebar_layout(top_frame)
        
        # 在logger创建后记录配置加载信息
        language = self.language_var.get()
        self.logger.log(t("log.config.loaded"))
        self.logger.log(t("log.config.language", language=language))
        
        # 检查语言文件是否存在
        locales_dir = get_locale_dir()
        lang_path = locales_dir / f"{language}.json"
        if not lang_path.exists():
            self.logger.log(t("log.config.language_missing", language=language))

    def open_settings_dialog(self):
        """打开高级设置对话框"""
        dialog = SettingsDialog(self.master, self)
        self.master.wait_window(dialog) # 等待对话框关闭

    def open_file_list_window(self):
        """打开文件列表窗口"""
        if hasattr(self, '_file_list_window') and self._file_list_window and self._file_list_window.winfo_exists():
            self._file_list_window.focus()
            return
        self._file_list_window = FileListWindow(self.master, self)

    def show_environment_info(self):
        """显示环境信息"""
        self.logger.log(get_environment_info())

    def get_extra_bytes(self) -> bytes | None:
        """获取用户输入的 extra_bytes 配置值"""
        return parse_hex_bytes(self.extra_bytes_var.get())

    def get_asset_types(self) -> set[str]:
        """从当前替换选项构建资源类型集合"""
        if self.replace_all_var.get():
            return {"ALL"}
        asset_types: set[str] = set()
        if self.replace_texture2d_var.get():
            asset_types.add("Texture2D")
        if self.replace_textasset_var.get():
            asset_types.add("TextAsset")
        if self.replace_mesh_var.get():
            asset_types.add("Mesh")
        if self.replace_animationclip_var.get():
            asset_types.add("AnimationClip")
        if self.replace_font_var.get():
            asset_types.add("Font")
        return asset_types

    def has_any_asset_type(self) -> bool:
        """是否至少选择了一种资源类型"""
        return bool(self.get_asset_types())

    def build_save_options(self, perform_crc: bool = True) -> SaveOptions:
        """从全局配置构建 SaveOptions"""
        return SaveOptions(
            perform_crc=perform_crc,
            extra_bytes=self.get_extra_bytes(),
            compression=self.compression_method_var.get()
        )

    def resolve_crc_setting(self, target_path: Path | None) -> bool:
        """根据全局CRC配置和目标文件，判断是否需要CRC修正"""
        crc_setting = self.enable_crc_correction_var.get()
        if crc_setting == "true":
            return True
        if crc_setting == "false":
            return False
        if target_path is None:
            return False
        return Bundle.check_need_crc(target_path, log=self.logger.log)

    def build_spine_options(self, upgrade_mode: bool = True) -> SkelConvertOptions:
        """从全局配置构建 SpineOptions

        Args:
            upgrade: True 为升级模式，False 为降级模式
        """

        if upgrade_mode:
            return SkelConvertOptions(
                enabled=self.enable_spine_conversion_var.get(),
                converter_path=Path(self.spine_converter_path_var.get()),
                target_version=self.target_spine_version_var.get()
            )
        else:
            return SkelConvertOptions(
                enabled=self.enable_spine_downgrade_var.get(),
                converter_path=Path(self.spine_converter_path_var.get()),
                target_version=self.spine_downgrade_version_var.get().strip()
            )

    def pack_output_zip_if_enabled(
        self,
        file_pairs: list[FilePair],
        source_paths: list[Path],
        output_dir: Path,
    ) -> Path | None:
        """按设置把本次产物打包为一个 zip（未启用或无产物时返回 None）

        打包失败时只记一行日志并返回 None，不影响主流程。

        Args:
            file_pairs: 本次产物（取 pair.output 打包）
            source_paths: 源 bundle，用于从文件名取 core / category
            output_dir: zip 输出目录
        """
        if not self.zip_output_var.get() or not file_pairs:
            return None

        try:
            zip_path = pack_output_zip(
                [pair.output for pair in file_pairs],
                output_dir,
                source_paths,
                template=self.zip_name_template_var.get() or DEFAULT_ZIP_NAME_TEMPLATE,
                server=self.get_current_server_region(),
                char_name_lookup=partial(self.char_map.lookup, field=self.character_name_field_var.get()),
                log=self.logger.log,
            )
            return zip_path
        except Exception as e:
            self.logger.log(f"  ❌ {t('log.zip.output_failed', error=e)}")
            return None

    def get_render_backend_name(self) -> RenderBackendName:
        """获取当前选择的渲染后端名称"""
        name = self.render_backend_var.get()
        return "spine2dump" if name == "spine2dump" else "spine_viewer"

    def get_render_backend_path(self) -> Path | None:
        """获取当前渲染后端对应的工具路径；未配置时返回 None"""
        if self.get_render_backend_name() == "spine2dump":
            path_str = self.spine2dump_path_var.get().strip()
        else:
            path_str = self.spine_viewer_path_var.get().strip()
        return Path(path_str) if path_str else None

    def get_render_backend(self) -> SpineBackend | None:
        """按当前渲染后端配置创建渲染后端实例；未配置时返回 None"""
        path = self.get_render_backend_path()
        if path is None:
            return None
        return get_spine_backend(self.get_render_backend_name(), path)

    def build_anim_check_options(self) -> AnimCheckOptions:
        """从全局配置构建动画差异检测选项"""
        return AnimCheckOptions(
            enabled=self.check_animations_var.get(),
            backend=self.get_render_backend()
        )

    def is_spine_converter_available(self) -> bool:
        """检查SpineConverter程序路径是否有效"""
        path = self.spine_converter_path_var.get()
        if not path:
            return False
        return Path(path).exists()

    def is_render_backend_available(self) -> bool:
        """检查当前渲染后端对应的工具路径是否有效"""
        path = self.get_render_backend_path()
        return path is not None and path.exists()

    def check_dependency(self, depends_on: str) -> bool:
        """检查依赖条件是否满足"""
        if depends_on == "spine_converter_path_var":
            return self.is_spine_converter_available()
        if depends_on == "spine_viewer_path_var":
            # 渲染相关开关统一依赖"当前渲染后端工具可用"
            return self.is_render_backend_available()
        if depends_on == "enable_spine_conversion_var":
            # 同时检查 Spine 转换器路径和转换功能是否启用
            return self.is_spine_converter_available() and self.enable_spine_conversion_var.get()
        if depends_on == "enable_spine_downgrade_var":
            # 同时检查 Spine 转换器路径和降级功能是否启用
            return self.is_spine_converter_available() and self.enable_spine_downgrade_var.get()
        # 兜底：被依赖项本身是布尔开关时，取其当前状态
        dep_var = getattr(self, depends_on, None)
        if isinstance(dep_var, tk.Variable):
            return bool(dep_var.get())
        return True

    def get_depends_on_from_var(self, variable: tk.Variable) -> str | None:
        """从变量对象自动推导其依赖项"""
        for var_name, meta in self._config_specs.items():
            if getattr(self, var_name) == variable:
                return meta.depends_on
        return None

    def show_download_guide(self, program_name: str, url: str, parent: tk.Widget | None = None) -> None:
        """显示通用下载引导对话框"""
        result = messagebox.askyesno(
            t("common.3rd_party"),
            t("message.3rd_party.download_guide",
              program=program_name,
              url=url),
            parent=parent or self.master
        )
        if result:
            import webbrowser
            webbrowser.open(url)

    def show_spine_converter_not_configured(self, parent: tk.Widget | None = None) -> None:
        """显示SpineConverter未配置提示"""
        messagebox.showinfo(
            t("common.tip"),
            t("message.3rd_party.skel_converter_not_configured"),
            parent=parent or self.master
        )

    def show_spine_converter_download_guide(self, parent: tk.Widget | None = None) -> None:
        """显示SpineConverter下载引导对话框"""
        self.show_download_guide(
            "SpineSkeletonDataConverter",
            "https://github.com/wang606/SpineSkeletonDataConverter",
            parent
        )

    def show_render_backend_not_configured(self, parent: tk.Widget | None = None) -> None:
        """显示当前渲染后端工具未配置提示"""
        messagebox.showinfo(
            t("common.tip"),
            self.get_render_backend_required_message(),
            parent=parent or self.master
        )

    def get_render_backend_required_message(self) -> str:
        """当前渲染后端对应的"工具未配置"提示文案"""
        if self.get_render_backend_name() == "spine2dump":
            return t("message.3rd_party.spine2dump_required")
        return t("message.3rd_party.spine_viewer_required")

    def show_spine_viewer_download_guide(self, parent: tk.Widget | None = None) -> None:
        """显示SpineViewer下载引导对话框"""
        self.show_download_guide(
            "SpineViewerCLI",
            "https://github.com/ww-rm/SpineViewer",
            parent
        )

    def show_spine2dump_download_guide(self, parent: tk.Widget | None = None) -> None:
        """显示spine2dump下载引导对话框"""
        self.show_download_guide(
            "Spine2Dump",
            "https://github.com/Deathemonic/Spine2Dump",
            parent
        )

    def show_adb_download_guide(self, parent: tk.Widget | None = None) -> None:
        """显示ADB下载引导对话框"""
        self.show_download_guide(
            "ADB (Android Debug Bridge)",
            "https://developer.android.com/studio/releases/platform-tools",
            parent
        )

    def download_BACII_map(self, parent: tk.Widget | None = None) -> None:
        """下载角色ID映射表"""
        url = "https://agent-0808.github.io/BA-characters-internal-id/data/students_data.csv"
        save_path = self.exe_dir / "Addons" / "BA-Characters-Internal-ID.csv"

        if not messagebox.askyesno(
            t("common.3rd_party"),
            t("message.download_confirm", url=url, path=save_path),
            parent=parent or self.master
        ):
            return

        try:
            save_path.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(url, save_path)
            self.bacii_map_path_var.set(str(save_path))
            self.logger.log(t("log.file.downloaded", path=save_path))
            self._load_character_mapping()  # 下载后立即加载
            messagebox.showinfo(t("common.success"), t("message.save_success"), parent=parent or self.master)
        except Exception as e:
            self.logger.log(t("log.error_detail", error=e))
            messagebox.showerror(t("common.error"), t("message.save_error", error=e), parent=parent or self.master)

    # --- 文件来源相关方法 ---

    def get_current_resource_dir(self) -> str:
        """根据文件来源获取当前资源目录"""
        source = self.file_source_var.get()
        if source == "windows_global":
            return self.game_resource_dir_var.get()
        elif source == "windows_japan":
            return self.game_resource_dir_japan_var.get()
        elif source == "adb_global":
            return self.game_dir_android_global_var.get()
        elif source == "adb_japan":
            return self.game_dir_android_japan_var.get()
        return ""

    def get_current_server_region(self) -> str:
        """根据文件来源获取区服"""
        source = self.file_source_var.get()
        if source in ("windows_global", "adb_global"):
            return "global"
        elif source in ("windows_japan", "adb_japan"):
            return "japan"
        return "global"

    def is_adb_mode(self) -> bool:
        """判断是否为ADB模式"""
        source = self.file_source_var.get()
        return source.startswith("adb_")


    # --- ADB 相关方法 ---

    def _init_adb(self):
        """延迟初始化 ADB 组件"""
        if hasattr(self, '_adb_manager') and self._adb_manager is not None:
            return
        self._adb_manager = ADBManager(adb_path=self.adb_path_var.get())
        self._adb_index = ADBFileIndex(self._adb_manager)
        cache_dir = self.adb_cache_dir_var.get()
        if not cache_dir:
            # 默认缓存路径：程序根目录/Addons/adb_cache
            cache_dir = str(self.exe_dir / "Addons" / "adb_cache")
            self.adb_cache_dir_var.set(cache_dir)
        self._adb_cache = ADBCache(Path(cache_dir))
        self._local_source = LocalFileSource()
        # 尝试恢复上次选择的设备
        saved_device = self.adb_device_var.get()
        if saved_device:
            self._adb_manager.select_device(saved_device)

    def get_adb_manager(self) -> ADBManager:
        """获取 ADB 管理器（延迟初始化）"""
        self._init_adb()
        return self._adb_manager

    def get_adb_file_source(self, server_region: str | None = None) -> ADBFileSource:
        """获取 ADB 文件源适配器（延迟初始化）。

        Args:
            server_region: 指定区服；为 None 时使用当前文件来源对应的区服。
                设置页中浏览 ADB 目录时需显式指定区服，不受当前文件来源影响。
        """
        self._init_adb()
        region = server_region or self.get_current_server_region()
        # 读取用户配置的 ADB 目录，传递给 ADBFileSource 使其生效
        if region == "japan":
            custom_base = self.game_dir_android_japan_var.get()
        else:
            custom_base = self.game_dir_android_global_var.get()
        return ADBFileSource(
            adb_manager=self._adb_manager,
            file_index=self._adb_index,
            cache=self._adb_cache,
            server_region=region,
            custom_base_path=custom_base,
        )

    def get_adb_cache(self) -> ADBCache:
        """获取 ADB 缓存管理器（延迟初始化）"""
        self._init_adb()
        return self._adb_cache

    def get_local_file_source(self) -> LocalFileSource:
        """获取本地文件源适配器"""
        self._init_adb()
        return self._local_source

    def get_file_source(self, source: str = "local") -> FileSourceAdapter:
        """根据来源标识获取文件源适配器"""
        if source == "adb":
            return self.get_adb_file_source()
        return self.get_local_file_source()

    def is_adb_available(self) -> bool:
        """检查 ADB 是否可用（已连接设备）"""
        self._init_adb()
        return self._adb_manager.is_connected

    def refresh_adb_connection(self):
        """刷新 ADB 连接状态"""
        self._init_adb()
        # 同步 adb_path 配置
        self._adb_manager.adb_path = self.adb_path_var.get()
        saved_device = self.adb_device_var.get()
        if saved_device:
            self._adb_manager.try_reconnect(saved_device)

    # 输出子目录常量
    OUTPUT_SUBDIR_BUNDLES = "bundles"
    OUTPUT_SUBDIR_EXTRACT = "extract"
    OUTPUT_SUBDIR_PREVIEW = "preview"
    OUTPUT_SUBDIR_REPORTS = "reports"
    OUTPUT_SUBDIR_BATCH_PREVIEW = "batch_preview"

    def get_output_subdir(self, subdir: str) -> Path:
        """获取输出目录下的子目录路径，自动创建"""
        path = Path(self.output_dir_var.get()) / subdir
        path.mkdir(parents=True, exist_ok=True)
        return path

    
    def load_config_on_startup(self):
        """应用启动时自动加载配置"""
        config_loaded = self.config_manager.load_config(self)
        
        # 如果没有配置文件，根据系统语言检测设置默认语言
        if not config_loaded:
            system_lang = get_system_language()
            # 如果系统语言是中文，使用zh-CN，否则使用en-US
            if system_lang and system_lang.startswith("zh-"):
                default_language = "zh-CN"
            else:
                default_language = "en-US"
            
            self.language_var.set(default_language)
            print(f"未找到配置文件，根据系统语言检测使用默认语言: {default_language}")
            
        # 设置语言
        language = self.language_var.get()
        i18n_manager.set_language(language)
        
        # 此时logger可能还未创建，使用print作为临时日志
        if config_loaded:
            print(f"配置加载成功，语言设置为: {language}")
    
    def save_current_config(self, parent: tk.Misc | None = None):
        """保存当前配置到文件"""
        if self.config_manager.save_config(self):
            self._load_character_mapping()  # 映射表路径/索引列变更后重新加载
            self.logger.log(t("log.config.saved"))
            messagebox.showinfo(t("common.success"), t("message.config.saved"), parent=parent)
        else:
            self.logger.log(t("log.config.save_failed"))
            messagebox.showerror(t("common.error"), t("message.config.save_failed"), parent=parent)

    
    def create_sidebar_layout(self, parent):
        """创建侧边栏导航布局：左侧按钮，右侧内容区域"""
        # 清空父容器的布局配置
        parent.pack_propagate(False)
        
        # 左侧侧边栏 - 使用Frame并设置bootstyle="dark"实现深色背景
        self.sidebar_frame = tb.Frame(parent, bootstyle="dark", width=160)
        self.sidebar_frame.pack(side=tk.LEFT, fill=tk.Y)
        self.sidebar_frame.pack_propagate(False)  # 固定宽度
        
        # 右侧内容区域
        self.content_frame = tb.Frame(parent)
        self.content_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)
        self.content_frame.pack_propagate(False)
        
        # 创建所有Tab页面
        self.populate_tabs()
        
        # 创建侧边栏按钮
        self.create_sidebar_buttons()
        
        # 默认显示第一个Tab
        self.show_tab(self.tabs.mod_update)

    def populate_tabs(self):
        """创建并添加所有的Tab页面到内容区域。"""
        # 创建Tab页面（声明顺序即侧边栏顺序）
        self.tabs: Tabs = Tabs(
            mod_update=ModUpdateTab(self.content_frame, self),
            batch_update=BatchUpdateTab(self.content_frame, self),
            mod_install=ModInstallTab(self.content_frame, self),
            crc_tool=CrcToolTab(self.content_frame, self),
            asset_packer=AssetPackerTab(self.content_frame, self),
            asset_extractor=AssetExtractorTab(self.content_frame, self),
            adb_push=AdbPushTab(self.content_frame, self),
            tools=ToolsTab(self.content_frame, self),
        )

        # 将所有Tab放置在content_frame的同一位置
        for tab, _ in self.tabs.with_titles():
            tab.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
    
    def create_sidebar_buttons(self):
        """创建侧边栏导航按钮"""
        self.tab_buttons: list[tuple[tb.Button, TabFrame]] = []
        for tab, title in self.tabs.with_titles():
            btn = UIComponents.create_button(
                self.sidebar_frame,
                text=title,
                command=lambda t=tab: self.show_tab(t),
                bootstyle="secondary",
                padding=(0, 5)
            )
            # 增加 ipadx/ipady 让按钮看起来更饱满
            btn.pack(fill=tk.X, padx=5, pady=(5,0)) 
            self.tab_buttons.append((btn, tab))
        
        # 添加分隔线
        separator = tb.Separator(self.sidebar_frame, bootstyle="secondary")
        separator.pack(fill=tk.X, padx=5, pady=(10,5))
        
        # 文件列表按钮（独立窗口）
        file_list_btn = UIComponents.create_button(
            self.sidebar_frame,
            text=t("ui.tabs.file_list"),
            command=self.open_file_list_window,
            bootstyle="secondary"
        )
        file_list_btn.pack(fill=tk.X, padx=5, pady=(5,0))

        # 添加分隔线
        separator = tb.Separator(self.sidebar_frame, bootstyle="secondary")
        separator.pack(fill=tk.X, padx=5, pady=(10,5))

        # 在底部添加设置按钮
        settings_btn = UIComponents.create_button(
            self.sidebar_frame,
            text=t("ui.settings.button_text"),
            command=self.open_settings_dialog,
            bootstyle="info"
        )
        settings_btn.pack(fill=tk.X, padx=5, pady=(5,0))
    
    def show_tab(self, tab_to_show: TabFrame):
        """显示指定的Tab页面"""
        assert(isinstance(tab_to_show, TabFrame))

        # 隐藏所有Tab
        for tab, _ in self.tabs.with_titles():
            tab.pack_forget()
        
        # 显示目标Tab
        tab_to_show.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # 更新按钮样式
        for btn, tab in self.tab_buttons:
            if tab == tab_to_show:
                btn.config(bootstyle="primary")  # 激活状态使用更亮的样式
            else:
                btn.config(bootstyle="secondary")  # 非激活状态使用稍浅样式，比侧边栏背景稍浅