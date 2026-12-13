# gui/tabs/mod_install_tab.py

import shutil
import tempfile
import tkinter as tk
import ttkbootstrap as tb
from tkinter import messagebox
from pathlib import Path

from ...i18n import t
from ...core.archive import ZIP_SUFFIX, extract_bundles
from ...core.mod_install import InstallAction, InstallResult, ModGroup, execute_mod_install, plan_mod_install, ACTION_KEYS
from ...searching import get_search_dirs
from ..components import FileListbox, UIComponents, SettingRow
from ..utils import warn_anim_diffs
from ..windows.mod_install_dialog import ModInstallDialog
from .base_tab import TabFrame

# 文件级标注：动作 → 前景色（🟢 可直接替换 / 🟡 需更新 / 🔴 未找到 / ⚫ 错误）
_ACTION_COLORS = {
    InstallAction.DIRECT_REPLACE: "#27ae60",
    InstallAction.UPDATE: "#e67e22",
    InstallAction.NOT_FOUND: "#c0392b",
    InstallAction.ERROR: "#95a5a6",
}


class ModInstallTab(TabFrame):
    """Mod安装标签页：批量分析 Mod 与游戏目录的关系，逐组确认后一次性安装"""

    def __init__(self, *args, **kwargs):
        self.mod_file_list: list[Path] = []
        self.groups: list[ModGroup] = []  # 最近一次分析结果（决策粒度为组）
        self.match_strategy_var = tk.StringVar(value='cont_name_type')
        self._plan_running = False  # 防止并发重复分析
        # 压缩包输入的临时解包目录：plan → 弹窗 → execute 跨回调，必须活到安装结束
        self._zip_tempdir: Path | None = None
        self._zip_entries: dict[Path, Path] = {}  # 解包出的 bundle → 来源压缩包
        super().__init__(*args, **kwargs)

    def create_widgets(self):
        # 1. Mod 文件列表（拖入后自动分析）
        self.mod_file_listbox = FileListbox(
            self,
            t("ui.label.mod_file"),
            self.mod_file_list,
            t("ui.mod_install.placeholder"),
            height=6,
            logger=self.logger,
            display_formatter=self._format_mod_path,
            on_files_added=self._on_files_added,
            allowed_suffixes={".bundle", ".backup", ZIP_SUFFIX},
            path_transform=self._expand_zip_inputs,
            on_cleared=self._clear_zip_cache,
        )
        self.mod_file_listbox.get_frame().pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        # 关闭标签页时清理解包出的临时文件（子组件的 Destroy 会冒泡到这里，需过滤）
        self.bind("<Destroy>", self._on_destroy, add=True)

        # 2. 选项区（匹配策略供执行阶段使用）
        option_frame = tb.Labelframe(self, text=t("ui.label.options"), padding=10)
        option_frame.pack(fill=tk.X, pady=(5, 0))

        self.strategy_combo = SettingRow.create_combobox_row(
            option_frame, t("option.match_strategy"),
            self.match_strategy_var,
            values=['path_id', 'cont_name_type', 'name_type'],
            tooltip=t("option.match_strategy_info")
        )

        # 预览渲染开关（自设置页移入，仅影响确认弹窗；依赖 SpineViewerCLI 路径）
        SettingRow.create_switch(
            option_frame,
            label=t("option.mod_install_render_preview"),
            variable=self.app.mod_install_render_preview_var,
            tooltip=t("option.mod_install_render_preview_info"),
            app=self.app,
            on_click_disabled=self.app.show_render_backend_not_configured
        )

        # 3. 操作按钮区域
        action_button_frame = tb.Frame(self)
        action_button_frame.pack(fill=tk.X, pady=10)
        action_button_frame.grid_columnconfigure((0, 1), weight=1)

        self.analyze_button = UIComponents.create_button(
            action_button_frame, t("action.analyze"),
            self.run_plan_thread, bootstyle="info", style="large"
        )
        self.analyze_button.grid(row=0, column=0, sticky="ew", padx=(0, 5))

        # 查看详情主按钮：打开确认弹窗（逐组决策与执行在弹窗内完成）
        self.install_button = UIComponents.create_button(
            action_button_frame, t("ui.mod_install.view_details"),
            self._open_confirm_dialog, bootstyle="success",
            state="disabled", style="large"
        )
        self.install_button.grid(row=0, column=1, sticky="ew", padx=(5, 0))

    # --- 分析（plan） ---

    def _expand_zip_inputs(self, paths: list[Path]) -> list[Path]:
        """把输入中的压缩包解包到 tab 级临时目录，散装文件原样保留"""
        if not any(p.suffix.lower() == ZIP_SUFFIX for p in paths):
            return paths

        if self._zip_tempdir is None:
            self._zip_tempdir = Path(tempfile.mkdtemp(prefix="bamt_install_"))

        expanded: list[Path] = []
        for path in paths:
            if path.suffix.lower() != ZIP_SUFFIX:
                expanded.append(path)
                continue

            # 每个压缩包独立子目录，避免多个压缩包内的同名 bundle 互相覆盖
            bundles = extract_bundles(path, self._zip_tempdir / path.stem, self.logger.log)
            if not bundles:
                self.logger.log(t("message.zip.no_bundles", name=path.name))
                continue
            self.logger.log(t("log.zip.extracted", name=path.name, count=len(bundles)))
            for bundle in bundles:
                self._zip_entries[bundle] = path
            expanded.extend(bundles)

        return expanded

    def _format_mod_path(self, path: Path) -> str:
        """列表显示：来自压缩包的显示为 "压缩包名 / bundle 名"，散装显示 "上级目录 / 文件名" """
        source_zip = self._zip_entries.get(path)
        return f"{source_zip.name} / {path.name}" if source_zip else f"{path.parent.name} / {path.name}"

    def _clear_zip_cache(self) -> None:
        """删除压缩包解包出的临时文件"""
        if self._zip_tempdir and self._zip_tempdir.is_dir():
            shutil.rmtree(self._zip_tempdir, ignore_errors=True)
        self._zip_tempdir = None
        self._zip_entries.clear()

    def _on_destroy(self, event: tk.Event) -> None:
        """标签页销毁时清理临时文件（子组件销毁同样会触发，需过滤）"""
        if event.widget is self:
            self._clear_zip_cache()

    def _on_files_added(self, added_paths: list[Path]):
        """文件添加后自动分析"""
        self.run_plan_thread()

    def run_plan_thread(self):
        """分析入口（线程安全：分析进行中忽略重复触发）"""
        if self._plan_running:
            return
        if not self.mod_file_list:
            messagebox.showerror(t("common.error"), t("message.list_empty"))
            return
        if self.app.is_adb_mode():
            messagebox.showwarning(t("common.warning"), t("message.mod_install.adb_unsupported"))
            return
        if not self.app.get_current_resource_dir():
            messagebox.showerror(t("common.error"), t("message.mod_install.no_game_dir"))
            return

        self._plan_running = True
        self.analyze_button.config(state=tk.DISABLED)
        self.run_in_thread(self._plan_worker)

    def _plan_worker(self):
        """后台分析：聚类分组 + 判定各组与游戏目录的关系（纯读不写盘）"""
        self.logger.status(t("status.processing_detailed"))
        game_dir = Path(self.app.get_current_resource_dir())
        self.groups = plan_mod_install(
            mod_paths=list(self.mod_file_list),
            game_resource_dir=get_search_dirs(game_dir),
            log=self.logger.log,
        )
        self._plan_running = False
        self.master.after(0, lambda: self.analyze_button.config(state=tk.NORMAL))
        if self.groups:
            self.master.after(0, lambda: self.install_button.config(state=tk.NORMAL))
        self.master.after(0, self._apply_file_annotations)
        self.logger.status(t("status.done"))

    def _apply_file_annotations(self):
        """分析后给列表文件标注动作状态（NOT_FOUND/ERROR 无需进弹窗即可发现）"""
        annotations = {
            f.mod_path: (f" · {t(ACTION_KEYS[f.action])}", _ACTION_COLORS[f.action])
            for g in self.groups for f in g.files
        }
        self.mod_file_listbox.set_annotations(annotations)

    def _open_confirm_dialog(self):
        """打开确认弹窗，收集逐组决策后执行安装（执行逻辑见 _execute_install）"""
        if self._plan_running or not self.groups:
            return
        dialog = ModInstallDialog(self, self.app, self.groups)
        self.wait_window(dialog)
        if not dialog.confirmed:
            return

        selected = [
            group for group, var in zip(self.groups, dialog.decision_vars)
            if var.get() and dialog._installable(group)
        ]
        if not selected:
            return
        self._execute_install(selected)

    def _execute_install(self, selected_groups: list[ModGroup]):
        """执行安装（后台线程，日志走主窗口 logger，见设计文档 §6）"""
        self.install_button.config(state=tk.DISABLED)
        self.run_in_thread(self._install_worker, selected_groups)

    def _install_worker(self, selected_groups: list[ModGroup]):
        """后台安装：逐组 备份 → 替换/更新，完成后主线程弹汇总"""
        self.logger.log(t("log.mod_install.execute_start", count=len(selected_groups)))
        first_target = next((p for g in selected_groups for p in g.target_paths), None)
        result = execute_mod_install(
            groups=selected_groups,
            output_dir=self.app.get_output_subdir(self.app.OUTPUT_SUBDIR_BUNDLES),
            asset_types_to_replace=self.app.get_asset_types(),
            save_options=self.app.build_save_options(self.app.resolve_crc_setting(first_target)),
            spine_options=self.app.build_spine_options(),
            match_strategy=self.match_strategy_var.get(),
            anim_check=self.app.build_anim_check_options(),
            create_backup=self.app.create_backup_var.get(),
            max_workers=self.app.max_workers_var.get(),
            log=self.logger.log,
            progress_callback=lambda i, total, core: self.logger.status(
                t("status.processing_batch", current=i, total=total, filename=core)
            ),
        )
        self.master.after(0, lambda: self._show_install_summary(result))

    def _show_install_summary(self, result: InstallResult):
        """安装汇总弹窗：成功 N 组 / 跳过 M 组 / 失败 K 组（失败列明细）"""
        self.install_button.config(state=tk.NORMAL)
        if result.anim_diffs:
            warn_anim_diffs(result.anim_diffs, self.logger.log)

        failed = len(result.failed_groups)
        msg = t(
            "message.mod_install.summary",
            installed=result.installed_groups,
            skipped=result.skipped_groups,
            failed=failed,
        )
        if failed:
            details = "\n".join(f"  [{name}] {reason}" for name, reason in result.failed_groups[:10])
            msg += "\n" + t("message.mod_install.failed_detail", details=details)
            messagebox.showwarning(t("common.warning"), msg)
        else:
            messagebox.showinfo(t("common.success"), msg)

        # 汇总弹窗关闭后清理已安装文件（失败组文件保留便于重试）
        if result.installed_files:
            removed = self.mod_file_listbox.remove_files(result.installed_files)
            if removed:
                self.logger.log(t("log.mod_install.list_cleaned", count=removed))

        # 列表已变更，旧的分析结果（含已安装组）过期，重新分析剩余文件
        self.groups = []
        self.install_button.config(state=tk.DISABLED)
        self.mod_file_listbox.set_annotations(None)
        if self.mod_file_list:
            self.run_plan_thread()
        self.logger.status(t("status.done"))
