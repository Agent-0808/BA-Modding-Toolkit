# cli/taps.py
import argparse
import textwrap
from argparse import RawTextHelpFormatter, _SubParsersAction
from tap import Tap, Positional
from pathlib import Path
from typing import Literal

from ..models import ReplaceAssetType, CompressionType, MatchStrategy
from ..core.report import ReportFormat
from ..spine import RenderBackendNameOrAuto
from ..utils import BARegion
from ..naming import CharacterInternalIDMap

# 主帮助中子命令的分组显示：(分组标题, 命令列表)
COMMAND_GROUPS: list[tuple[str, tuple[str, ...]]] = [
    ('Console output', ('parse', 'inspect', 'trace', 'env')),
    ('File output', ('update', 'batch-update', 'install', 'pack', 'extract', 'crc', 'backup')),
    ('Report output', ('report', 'batch-preview')),
]


class GroupedHelpFormatter(RawTextHelpFormatter):
    """主帮助输出中将子命令按 COMMAND_GROUPS 分组显示。"""

    def _format_action(self, action: argparse.Action) -> str:
        # 仅主解析器存在 subparsers action，其余 action 走默认渲染
        if isinstance(action, _SubParsersAction):
            return self._format_grouped_subparsers(action)
        return super()._format_action(action)

    def _format_grouped_subparsers(self, action: _SubParsersAction) -> str:
        # _choices_actions 是 argparse 内部结构，按注册顺序保存各子命令的 name/help
        helps: dict[str, str] = {pa.metavar: pa.help or '' for pa in action._choices_actions}
        # 未登记分组的新子命令兜底归入 Other，避免从帮助中消失
        grouped = {cmd for _, cmds in COMMAND_GROUPS for cmd in cmds}
        ungrouped = tuple(name for name in helps if name not in grouped)
        groups = [*COMMAND_GROUPS, *(('Other:', ungrouped) if ungrouped else ())]
        width = max(len(cmd) for _, cmds in COMMAND_GROUPS for cmd in cmds)
        indent = ' ' * self._current_indent
        blocks = []
        for title, cmds in groups:
            lines = [f'{title}:']
            lines += [f'  {cmd:<{width}}  {helps.get(cmd, "")}' for cmd in cmds]
            blocks.append('\n'.join(lines))
        return textwrap.indent('\n\n'.join(blocks), indent) + '\n'


class BaseTap(Tap):
    """基础Tap类，提供共享配置。"""

    def configure(self) -> None:
        self.description = "BA Modding Toolkit - Command Line Interface."
        self.formatter_class = GroupedHelpFormatter
        self._underscores_to_dashes = True


class UpdateTap(BaseTap):
    """Update命令的参数解析器 - 用于更新或移植Mod。"""

    # 基本参数
    old: Positional[list[Path]]  # Path(s) to the old Mod bundle file(s).
    output_dir: Path = Path('./output/')  # Directory to save the generated Mod file (Default: ./output/).

    # 目标文件定位参数
    target: list[Path] | None = None  # Path(s) to the new game resource bundle file(s) (Overrides --resource-dir if provided).
    resource_dir: Path | None = None  # Path to the game resource directory. Will try to find the directory automatically if not provided.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).

    # 资源与保存参数
    no_crc: bool = False  # Disable CRC fix function.
    extra_bytes: str | None = None  # Extra bytes in hex format (e.g., "0x08080808" or "QWERTYUI") to append before CRC correction.
    asset_types: list[ReplaceAssetType] = ['Texture2D', 'TextAsset', 'Mesh', 'AnimationClip', 'Font']  # List of asset types to replace.
    compression: CompressionType = 'lzma'  # Compression method for Bundle files.
    save_all: bool = False  # Save all files including unchanged ones (default: skip unchanged files).

    # Spine转换参数
    skel_converter_path: Path | None = None  # Full path to SpineSkeletonDataConverter.exe. Spine conversion is enabled when provided.
    target_spine_version: str = '4.2.33'  # Target Spine version (e.g., "4.2.33").

    # 匹配策略
    strategy: MatchStrategy = 'cont_name_type'  # Match strategy for cross-version migration.

    # 压缩包参数
    zip_output: bool = False  # Also pack the generated bundles into a single zip archive.
    zip_name_template: str | None = None  # Naming template for the output zip (placeholders: char_name, core, category, platform, server).
    bacii_path: Path | None = None  # Path to BA-Characters-Internal-ID.csv. Enables character name lookup for the zip name.
    index_column: str = CharacterInternalIDMap.DEFAULT_INDEX_COLUMN  # CSV column used as the lookup key for character mapping.
    name_field: str = CharacterInternalIDMap.DEFAULT_NAME_FIELD  # Character name field used in the zip name.

    def configure(self) -> None:
        super().configure()
        self.description = '''Update or port a Mod, migrating assets from old Mod(s) to new Bundle(s).

Old Mod input accepts bundle files and zip archives (bundles inside a zip are extracted to a temporary directory).

Examples:
  # Automatically search for new file and update single Mod
  bamt-cli update "C:\\path\\to\\old_mod.bundle"

  # Update multiple Mods at once
  bamt-cli update "mod1.bundle" "mod2.bundle" "mod3.bundle"

  # Update from a zip archive
  bamt-cli update "C:\\path\\to\\mod.zip"

  # Manually specify target file(s)
  bamt-cli update "old.bundle" --target "new.bundle"
  bamt-cli update "old1.bundle" "old2.bundle" --target "new1.bundle" "new2.bundle"

  # Also pack the output into a zip archive
  bamt-cli update "old_mod.bundle" --zip-output

  # Include the character name in the zip file name
  bamt-cli update "old_mod.bundle" --zip-output --bacii-path "C:\\path\\to\\BA-Characters-Internal-ID.csv" --name-field name_cn

  # Disable CRC fixing
  bamt-cli update "old_mod.bundle" --no-crc

  # Enable Spine skeleton conversion
  bamt-cli update "old.bundle" --skel-converter-path "C:\\path\\to\\SpineSkeletonDataConverter.exe" --target-spine-version "4.2.0808"
'''


class PackTap(BaseTap):
    """Pack命令的参数解析器 - 用于资源打包。"""

    # 基本参数
    bundle: list[Path]  # Path(s) to the target bundle file(s) to modify.
    folder: Path  # Path to the folder containing asset files.
    output_dir: Path = Path('./output/')  # Directory to save the modified bundle file(s).

    # 保存参数
    no_crc: bool = False  # Disable CRC fix function.
    extra_bytes: str | None = None  # Extra bytes in hex format (e.g., "0x08080808" or "QWERTYUI") to append before CRC correction.
    compression: CompressionType = 'lzma'  # Compression method for Bundle files.
    save_all: bool = False  # Save all bundles including unchanged ones (default: skip unchanged bundles).

    # Spine转换参数
    skel_converter_path: Path | None = None  # Full path to SpineSkeletonDataConverter.exe. Spine conversion is enabled when provided.
    target_spine_version: str = '4.2.33'  # Target Spine version.

    # 压缩包参数
    zip_output: bool = False  # Also pack the generated bundles into a single zip archive.
    zip_name_template: str | None = None  # Naming template for the output zip (placeholders: char_name, core, category, platform, server).
    region: BARegion = 'auto'  # Game region recorded in the zip name (auto = global first, then japan).
    bacii_path: Path | None = None  # Path to BA-Characters-Internal-ID.csv. Enables character name lookup for the zip name.
    index_column: str = CharacterInternalIDMap.DEFAULT_INDEX_COLUMN  # CSV column used as the lookup key for character mapping.
    name_field: str = CharacterInternalIDMap.DEFAULT_NAME_FIELD  # Character name field used in the zip name.

    def configure(self) -> None:
        super().configure()
        self.description = '''Pack contents from an asset folder into target bundle files.

Examples:
  # Pack single folder into single bundle
  bamt-cli pack --bundle "target.bundle" --folder "assets_folder" --output-dir "output"

  # Pack single folder into multiple bundles
  bamt-cli pack --bundle "b1.bundle" "b2.bundle" --folder "assets_folder"

  # Also pack the output bundles into a zip archive
  bamt-cli pack --bundle "target.bundle" --folder "assets_folder" --zip-output

  # Pack with Spine conversion
  bamt-cli pack --bundle "target.bundle" --folder "spine_assets" --skel-converter-path "C:\\path\\to\\SpineSkeletonDataConverter.exe" --target-spine-version "4.2.0808"
'''


class CrcTap(BaseTap):
    """CRC命令的参数解析器 - 用于CRC修正工具。"""

    # 基本参数
    files: Positional[list[Path]]  # Check mode: 1 file to calculate (compare with filename CRC if present), or 2 files to compare. Fix mode: exactly 1 file.

    # 修正参数
    target_crc: str | None = None  # Target CRC32 in hex (e.g., "0xABCD1234"). If omitted, extracted from the filename.

    # 操作选项
    check: bool = False  # Only calculate and compare CRC, do not modify any files.
    no_backup: bool = False  # Do not create a backup (.backup) before fixing the file.
    extra_bytes: str | None = None  # Extra bytes in hex format (e.g., "0x08080808" or "QWERTYUI") to append before CRC correction.

    # 游戏目录搜索参数（仅 check 模式单文件场景使用，可选）
    resource_dir: Path | None = None  # Path to the game resource directory. Search for a same-name file to compare against.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan). Search only runs when --resource-dir/--region is explicitly provided.

    def configure(self) -> None:
        super().configure()
        self.description = '''Tool to fix file CRC32 checksum or calculate/compare CRC32 values.
Fix mode OVERWRITES the input file and will NOT output at "output/" directory.

Examples:
  # Fix CRC of my_mod.bundle (target CRC extracted from the filename)
  bamt-cli crc "my_mod.bundle"

  # Fix CRC with an explicit target value
  bamt-cli crc "my_mod.bundle" --target-crc "0xABCD1234"

  # Calculate CRC of a file (also compares with the CRC in the filename if present)
  bamt-cli crc "my_mod.bundle" --check

  # Compare CRC of two files
  bamt-cli crc "my_mod.bundle" "original.bundle" --check

  # Calculate CRC and additionally compare with the same-name file in the game directory
  bamt-cli crc "my_mod.bundle" --check --resource-dir "C:\\path\\to\\game_data"
'''


class ExtractTap(BaseTap):
    """Extract命令的参数解析器 - 用于从Bundle中提取资源。"""

    # 基本参数
    bundles: Positional[list[Path]]  # Path(s) to the bundle file(s) to extract assets from.
    output_dir: Path = Path('./output/')  # Base directory to save the extracted assets.
    subdir: str | None = None  # Subdirectory name within output_dir. Auto-generated from bundle name if not specified.

    # Spine转换参数
    skel_converter_path: Path | None = None  # Full path to SpineSkeletonDataConverter.exe. Spine downgrade is enabled when provided.
    target_spine_version: str = '3.8.75'  # Target Spine version for downgrade (e.g., "3.8.75").

    # Atlas解包参数
    unpack_atlas: bool = False  # Unpack Atlas into individual PNG frames while keeping the original files.

    def configure(self) -> None:
        super().configure()
        self.description = '''Extract assets from Unity Bundle files.

Examples:
  # Extract all supported assets from a single bundle
  bamt-cli extract "C:\\path\\to\\bundle.bundle"

  # Extract with Spine downgrade
  bamt-cli extract "bundle.bundle" --skel-converter-path "C:\\path\\to\\SpineSkeletonDataConverter.exe" --target-spine-version 3.8.75

  # Extract multiple bundles
  bamt-cli extract "bundle1.bundle" "bundle2.bundle" --output-dir "C:\\output"

  # Extract files at "output/CH0808/"
  bamt-cli extract "CH0808_assets.bundle" --subdir "CH0808"

  # Extract with unpack mode for atlas files
  bamt-cli extract "bundle.bundle" --unpack-atlas
'''


class EnvTap(BaseTap):
    """Env命令的参数解析器 - 用于显示环境信息。"""

    def configure(self) -> None:
        super().configure()
        self.description = 'Display system information and library versions of the current environment.'

class InstallTap(BaseTap):
    """Install命令的参数解析器 - 用于一键安装Mod到游戏目录。"""

    # 基本参数
    mods: Positional[list[Path]]  # Path(s) to the mod bundle file(s) (.bundle / .backup) or zip archive(s).

    # 目标定位参数
    output_dir: Path = Path('./output/')  # Directory to save files generated during update-type installs.
    resource_dir: Path | None = None      # Path to the game resource directory. Will try to find the directory automatically if not provided.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).

    # 资源与保存参数
    no_crc: bool = False  # Disable CRC fix function.
    extra_bytes: str | None = None  # Extra bytes in hex format (e.g., "0x08080808" or "QWERTYUI") to append before CRC correction.
    asset_types: list[ReplaceAssetType] = ['Texture2D', 'TextAsset', 'Mesh', 'AnimationClip', 'Font']  # List of asset types to replace.
    compression: CompressionType = 'lzma'  # Compression method for Bundle files.

    # Spine转换参数（仅 skel 版本转换，不做预览渲染）
    skel_converter_path: Path | None = None  # Full path to SpineSkeletonDataConverter.exe. Spine conversion is enabled when provided.
    target_spine_version: str = '4.2.33'  # Target Spine version (e.g., "4.2.33").

    # 安装行为参数
    strategy: MatchStrategy = 'cont_name_type'  # Match strategy for update-type installs.
    no_backup: bool = False  # Do not create a backup (.backup) before replacing files in the game directory.
    spine_renderer: RenderBackendNameOrAuto = 'auto'  # Render backend for the missing-animation pre-check ("auto" infers from the executable name).
    spine_renderer_path: Path | None = None  # Path to the renderer tool (SpineViewerCLI.exe or spine2dump.exe). Enables missing-animation pre-check when provided (no preview rendering).
    max_workers: int = 1  # Number of parallel worker threads for group installs (1 = sequential).
    yes: bool = False  # Install all installable groups without interactive confirmation.

    # 角色映射参数
    bacii_path: Path | None = None  # Path to BA-Characters-Internal-ID.csv. Character name lookup is enabled when provided.
    index_column: str = CharacterInternalIDMap.DEFAULT_INDEX_COLUMN  # CSV column used as the lookup key for character mapping.
    name_field: str = CharacterInternalIDMap.DEFAULT_NAME_FIELD  # Character name field to display.

    def configure(self) -> None:
        super().configure()
        self.description = '''Analyze mod file(s) and install them into the game directory.

Same-name bundles are directly replaced; others are installed by updating the latest
matching game bundles. Installable groups are confirmed one by one unless --yes is given.
Mod input accepts bundle files and zip archives (bundles inside a zip are extracted to a temporary directory).

Examples:
  # Interactive install with auto-detected game directory
  bamt-cli install "C:\\path\\to\\mod1.bundle" "C:\\path\\to\\mod2.bundle"

  # Install from zip archives
  bamt-cli install "C:\\path\\to\\mod1.zip" "C:\\path\\to\\mod2.zip" --yes

  # Install all installable groups without confirmation
  bamt-cli install "mod1.bundle" --yes

  # Specify game resource directory and disable backup
  bamt-cli install "mod.bundle" --resource-dir "C:\\game\\resources" --no-backup

  # Show character names with the BACII mapping
  bamt-cli install "mod.bundle" --bacii-path "C:\\path\\to\\BA-Characters-Internal-ID.csv"

  # Enable missing-animation pre-check (no preview rendering)
  bamt-cli install "mod.bundle" --spine-renderer-path "C:\\path\\to\\SpineViewerCLI.exe"
'''


class BatchUpdateTap(BaseTap):
    """Batch-update命令的参数解析器 - 用于批量更新Mod文件。"""

    # 基本参数
    input_dir: Positional[Path]  # Directory containing old Mod bundle files (.bundle / .zip) to update.
    output_dir: Path = Path('./output/')  # Directory to save the generated Mod files.

    # 搜索目录参数
    resource_dir: Path | None = None  # Path to the game resource directory for searching new bundles.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).

    # 资源与保存参数
    no_crc: bool = False  # Disable CRC fix function.
    extra_bytes: str | None = None  # Extra bytes in hex format (e.g., "0x08080808" or "QWERTYUI").
    asset_types: list[ReplaceAssetType] = ['Texture2D', 'TextAsset', 'Mesh', 'AnimationClip', 'Font']  # List of asset types to replace.
    compression: CompressionType = 'lzma'  # Compression method.

    # Spine转换参数
    skel_converter_path: Path | None = None  # Full path to SpineSkeletonDataConverter.exe. Spine conversion is enabled when provided.
    target_spine_version: str = '4.2.33'  # Target Spine version.

    # 匹配策略
    strategy: MatchStrategy = 'cont_name_type'  # Match strategy.
    max_workers: int = 1  # Number of parallel worker threads (1 = sequential).

    def configure(self) -> None:
        super().configure()
        self.description = '''Batch update multiple Mod files, migrating assets from old Mods to new game bundles.

This command scans the input directory for .bundle files and zip archives (bundles inside a zip are
extracted to a temporary directory), automatically finds corresponding new game bundles in the
resource directory, and updates them all in batch.

Examples:
  # Batch update all bundles in a directory
  bamt-cli batch-update "C:\\path\\to\\old_mods\\"

  # Batch update bundles packed in zip archives
  bamt-cli batch-update "C:\\path\\to\\mod_zips\\"

  # Specify resource directory for auto-search
  bamt-cli batch-update "C:\\path\\to\\old_mods\\" --resource-dir "C:\\game\\resources"

  # Disable CRC fixing
  bamt-cli batch-update "C:\\path\\to\\old_mods\\" --no-crc

  # Enable Spine conversion
  bamt-cli batch-update "C:\\path\\to\\old_mods\\" --skel-converter-path "C:\\tools\\SpineSkeletonDataConverter.exe" --target-spine-version "4.2.0808"
'''


class ReportTap(BaseTap):
    """Report命令的参数解析器 - 用于生成Mod列表报告。"""

    # 基本参数
    output_dir: Path = Path('./output/reports/')  # Directory to save the report file.

    # 搜索目录参数
    resource_dir: Path | None = None  # Path to the game resource directory.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).

    # Spine渲染参数
    spine_renderer: RenderBackendNameOrAuto = 'auto'  # Render backend for Spine preview rendering ("auto" infers from the executable name).
    spine_renderer_path: Path | None = None  # Path to the renderer tool (SpineViewerCLI.exe or spine2dump.exe). Spine preview rendering is enabled when provided.

    # 角色映射参数
    bacii_path: Path | None = None  # Path to BA-Characters-Internal-ID.csv.
    index_column: str = CharacterInternalIDMap.DEFAULT_INDEX_COLUMN  # CSV column used as the lookup key for character mapping.
    name_field: str = CharacterInternalIDMap.DEFAULT_NAME_FIELD  # Character name field to display.

    # 报告格式参数
    format: ReportFormat = 'list'  # Report output format.
    max_workers: int = 1  # Number of parallel worker threads for Spine preview rendering (1 = sequential).

    def configure(self) -> None:
        super().configure()
        self.description = '''Generate a report of all modded bundle files in the game directory.

Note: The feature recognizes a "modded" bundle as one that has a trailing byte greater than 0.
      For a game version that CRC check is unnecessary, modded bundles may not be recognized.

Examples:
  # Generate report with auto-detected game directory
  bamt-cli report

  # Generate table format report
  bamt-cli report --format table

  # Generate report with Spine preview images
  bamt-cli report --spine-renderer-path "C:\\path\\to\\SpineViewerCLI.exe"

  # Render with spine2dump (backend is auto-inferred from the executable name)
  bamt-cli report --spine-renderer-path "C:\\path\\to\\spine2dump.exe"

  # Use character name mapping
  bamt-cli report --bacii-path "C:\\path\\to\\BA-Characters-Internal-ID.csv" --name-field "name_jp"

  # Use a different CSV column as the lookup key
  bamt-cli report --bacii-path "C:\\path\\to\\BA-Characters-Internal-ID.csv" --index-column "student_id" --name-field "name_en"
'''


class BatchPreviewTap(BaseTap):
    """Batch-preview命令的参数解析器 - 用于批量渲染Spine预览图。"""

    # 基本参数
    spine_renderer_path: Positional[Path]  # Path to the renderer tool (SpineViewerCLI.exe or spine2dump.exe).
    spine_renderer: RenderBackendNameOrAuto = 'auto'  # Render backend for Spine preview rendering ("auto" infers from the executable name).
    output_dir: Path = Path('./output/batch_preview/')  # Directory to save preview images.

    # 搜索目录参数
    resource_dir: Path | None = None  # Path to the game resource directory. Will try to find the directory automatically if not provided.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).

    # Spine渲染参数
    preset: Literal['low', 'high'] = 'low'  # Preview render preset.
    categories: list[Literal['spinecharacters', 'spinelobbies', 'spinebackground']] = ['spinecharacters', 'spinelobbies', 'spinebackground']  # Categories to render (default: render all).
    max_workers: int = 1  # Number of parallel worker threads (1 = sequential).

    def configure(self) -> None:
        super().configure()
        self.description = '''Batch render Spine preview images for all Spine resources in the game directory.

Note: This command renders ALL Spine resources (not limited to modded files),
      grouped by file prefix. Existing preview images with the same name are overwritten.

Examples:
  # Render previews with auto-detected game directory
  bamt-cli batch-preview "C:\\path\\to\\SpineViewerCLI.exe"

  # Render with spine2dump backend
  bamt-cli batch-preview "C:\\path\\to\\spine2dump.exe"

  # Specify game resource directory and high quality preset
  bamt-cli batch-preview "C:\\path\\to\\SpineViewerCLI.exe" --resource-dir "C:\\game\\resources" --preset high

  # Render only characters and lobbies
  bamt-cli batch-preview "C:\\path\\to\\SpineViewerCLI.exe" --categories spinecharacters spinelobbies

  # Render with 4 parallel workers
  bamt-cli batch-preview "C:\\path\\to\\SpineViewerCLI.exe" --max-workers 4
'''


class BackupTap(BaseTap):
    """Backup命令的参数解析器 - 用于备份Mod文件。"""

    output_dir: Path = Path('./output/backup/')  # Directory to save the backup files.
    resource_dir: Path | None = None  # Path to the game resource directory.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).
    yes: bool = False  # Automatically confirm clearing the existing backup directory.

    def configure(self) -> None:
        super().configure()
        self.description = '''Backup all modded bundle files from the game directory.

Note: The feature recognizes a "modded" bundle as one that has a trailing byte greater than 0.
      For a game version that CRC check is unnecessary, modded bundles may not be recognized.

Examples:
  # Backup with auto-detected game directory
  bamt-cli backup

  # Backup with custom paths
  bamt-cli backup --resource-dir "C:\\path\\to\\game" --output-dir "C:\\backups"

  # Auto-confirm clearing existing backup directory
  bamt-cli backup --yes
'''


class ParseTap(BaseTap):
    """Parse命令的参数解析器 - 用于解析Bundle文件名。"""

    # 基本参数
    filenames: Positional[list[Path]]  # Filename(s) or path(s) to parse (only the name part is used).

    # 角色映射参数
    bacii_path: Path | None = None  # Path to BA-Characters-Internal-ID.csv. Character name lookup is enabled when provided.
    index_column: str = CharacterInternalIDMap.DEFAULT_INDEX_COLUMN  # CSV column used as the lookup key for character mapping.
    name_field: str = CharacterInternalIDMap.DEFAULT_NAME_FIELD  # Character name field to display.

    def configure(self) -> None:
        super().configure()
        self.description = '''Parse BA bundle filename(s) and print the parsed components.

Examples:
  # Parse a single filename (full path is also accepted)
  bamt-cli parse "assets-_mx-spinecharacters-ch0808_spr-mxdependency-textures-2077-08-08_12345678.bundle"

  # Parse multiple filenames
  bamt-cli parse "a.bundle" "b.bundle"

  # Resolve character name from the BACII mapping
  bamt-cli parse "ch0001_spr.bundle" --bacii-path "C:\\path\\to\\BA-Characters-Internal-ID.csv"
'''


class InspectTap(BaseTap):
    """Inspect命令的参数解析器 - 用于bundle内省。"""

    # 基本参数
    bundle: Positional[list[Path]]  # Path(s) to the bundle file(s) to inspect.

    # 跨包解析参数
    resource_dir: Path | None = None  # Path to the game resource directory. Enables cross-bundle resolution (MonoScript class names, external CAB locations).
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).
    cab_cache: Path | None = None  # Path to the CAB mapping cache file (default: <exe_dir>/Addons/cab_cache.json).
    no_cache: bool = False  # Disable the CAB mapping cache.
    local_only: bool = False  # Only resolve locally: skip cross-bundle resolution even if a resource directory is available (external references are labeled unresolved).

    def configure(self) -> None:
        super().configure()
        self.description = '''Inspect bundle file(s): platform info, self CAB name(s), asset type stats, external references,
MonoBehaviour list grouped by MonoScript class name, and container entries.

Examples:
  # Inspect a single bundle
  bamt-cli inspect "assets-_mx-spinelobbies-ch0242_home-_mxdependency-2025-07-10_002_assets_all_4117045409.bundle"

  # Enable cross-bundle MonoScript class name resolution
  bamt-cli inspect "bundle.bundle" --resource-dir "C:\\path\\to\\game"

  # Inspect locally without touching the game directory (fast, no scanning)
  bamt-cli inspect "bundle.bundle" --local-only

  # Disable the CAB mapping cache
  bamt-cli inspect "bundle.bundle" --resource-dir "C:\\path\\to\\game" --no-cache
'''


class TraceTap(BaseTap):
    """Trace命令的参数解析器 - 用于bundle引用追踪。"""

    # 基本参数
    bundle: Positional[Path]  # Path to the bundle file to trace.

    # 跨包解析参数
    resource_dir: Path | None = None  # Path to the game resource directory. Enables cross-bundle reference resolution.
    region: BARegion = 'auto'  # Game region used to auto-detect the install path (auto = global first, then japan).
    path_id: int | None = None  # Only trace the object with this path ID (default: trace all objects).
    cab_cache: Path | None = None  # Path to the CAB mapping cache file (default: <exe_dir>/Addons/cab_cache.json).
    no_cache: bool = False  # Disable the CAB mapping cache.
    local_only: bool = False  # Only resolve locally: skip cross-bundle resolution even if a resource directory is available (unresolved pointers are labeled).

    def configure(self) -> None:
        super().configure()
        self.description = '''Trace all references of objects inside a bundle and resolve each pointer
(m_FileID, m_PathID) to its target object, locating external CAB references in the game directory.

Examples:
  # Trace all references without cross-bundle resolution
  bamt-cli trace "assets-_mx-spinelobbies-ch0242_home-_mxdependency-2025-07-10_002_assets_all_4117045409.bundle"

  # Resolve external references against the game directory
  bamt-cli trace "bundle.bundle" --resource-dir "C:\\path\\to\\game"

  # Trace locally without touching the game directory (fast, no scanning)
  bamt-cli trace "bundle.bundle" --local-only

  # Trace a single object
  bamt-cli trace "bundle.bundle" --path-id 123456
'''


class MainTap(BaseTap):
    """主Tap类，包含所有子命令。"""

    # 全局参数（需放在子命令之前，如: bamt-cli --lang en-us update ...）
    lang: str | None = None  # Interface language for localized output (e.g., "en-US", "zh-CN", "debug"; default: auto-detect).

    def configure(self) -> None:
        super().configure()
        self.add_subparsers(dest='command', help='Available commands')
        self.add_subparser('update', UpdateTap, help='Update or port a Mod, migrating assets from an old Mod to a specific Bundle.')
        self.add_subparser('batch-update', BatchUpdateTap, help='Batch update multiple Mod files from an input directory.')
        self.add_subparser('install', InstallTap, help='Analyze mod file(s) and install them into the game directory (per-group confirmation).')
        self.add_subparser('pack', PackTap, help='Pack contents from an asset folder into a target bundle file.')
        self.add_subparser('extract', ExtractTap, help='Extract assets from Unity Bundle files.')
        self.add_subparser('crc', CrcTap, help='Tool to fix file CRC32 checksum or calculate/compare CRC32 values.')
        self.add_subparser('parse', ParseTap, help='Parse BA bundle filename(s) and print the parsed components.')
        self.add_subparser('report', ReportTap, help='Generate a report of all modded bundle files.')
        self.add_subparser('batch-preview', BatchPreviewTap, help='Batch render Spine preview images for all Spine resources.')
        self.add_subparser('backup', BackupTap, help='Backup all modded bundle files.')
        self.add_subparser('inspect', InspectTap, help='Inspect bundle file(s): type stats, externals, MonoBehaviour list, container.')
        self.add_subparser('trace', TraceTap, help='Trace object references inside a bundle and resolve external CAB targets.')
        self.add_subparser('env', EnvTap, help='Display system information and library versions.')
