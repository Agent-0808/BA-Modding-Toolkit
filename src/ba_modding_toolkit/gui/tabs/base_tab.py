# gui/base_tab.py

import ttkbootstrap as tb
import threading
from functools import partial
from pathlib import Path
from typing import Callable, TYPE_CHECKING

from ...core.archive import DEFAULT_ZIP_NAME_TEMPLATE, pack_output_zip
from ...i18n import t
from ...models import FilePair

if TYPE_CHECKING:
    from ..app import App

class TabFrame(tb.Frame):
    """所有Tab页面的基类，提供通用功能和结构。"""
    def __init__(self, parent: tb.Frame, app: "App"):
        super().__init__(parent)
        self.app = app
        self.logger = app.logger
        self.create_widgets()

    def create_widgets(self):
        raise NotImplementedError("子类必须实现 create_widgets 方法")

    def run_in_thread(self, target: Callable, *args):
        thread = threading.Thread(target=target, args=args)
        thread.daemon = True
        thread.start()

    def pack_output_zip_if_enabled(
        self,
        file_pairs: list[FilePair],
        source_paths: list[Path],
        output_dir: Path,
    ) -> Path | None:
        """按设置把本次产物打包为一个 zip（未启用或无产物时返回 None）

        Args:
            file_pairs: 本次产物（取 pair.output 打包）
            source_paths: 源 bundle，用于从文件名取 core / category
            output_dir: zip 输出目录
        """
        if not self.app.zip_output_var.get() or not file_pairs:
            return None

        char_map = self.app.char_map
        zip_path = pack_output_zip(
            [pair.output for pair in file_pairs],
            output_dir,
            source_paths,
            template=self.app.zip_name_template_var.get() or DEFAULT_ZIP_NAME_TEMPLATE,
            server=self.app.get_current_server_region(),
            char_name_lookup=partial(char_map.lookup, field=self.app.character_name_field_var.get()),
            log=self.logger.log,
        )
        self.logger.log(f"  > {t('log.zip.output', path=zip_path)}")
        return zip_path
