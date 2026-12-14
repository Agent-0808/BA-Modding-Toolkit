# cli/handlers.py
import logging
import shutil
import sys
import tempfile
from functools import partial
from pathlib import Path

from .taps import UpdateTap, PackTap, CrcTap, ParseTap, EnvTap, ExtractTap, BatchUpdateTap, InstallTap, ReportTap, BatchPreviewTap, BackupTap, InspectTap, TraceTap
from ..searching import find_target_bundles, search_prefix, list_bundle_files, get_search_dirs
from ..core import (
    EXTRACTABLE_ASSET_TYPES,
    process_mod_update,
    process_asset_packing,
    process_asset_extraction,
    process_batch_mod_update,
)
from ..core.archive import DEFAULT_ZIP_NAME_TEMPLATE, expand_mod_inputs, pack_output_zip
from ..core.mod_install import InstallAction, ModGroup, execute_mod_install, plan_mod_install
from ..models import AnimCheckOptions, SaveOptions, SkelConvertOptions
from ..utils import BARegion, compute_crc32, detect_BA_region, get_BA_path, get_environment_info, manipulate_file_crc, parse_hex_bytes
from ..searching import get_search_dirs
from ..naming import parse_filename, get_category_prefix, CharacterInternalIDMap
from ..bundle import analyze_trailing, find_textasset_companions
from ..core.report import generate_mod_report, RENDER_CATEGORIES
from ..core.preview import render_all_spine_previews
from ..core.introspect import inspect_bundles, trace_bundle
from ..spine import resolve_spine_backend, RENDER_PRESET_LOW, RENDER_PRESET_HIGH
from ..utils.paths import EXE_DIR

class Logger:
    """日志记录器基类。"""

    def log(self, message: str) -> None:
        raise NotImplementedError


class CLILogger(Logger):
    """CLI 日志记录器，输出到控制台。"""

    def __init__(self) -> None:
        log = logging.getLogger('cli')
        if not log.handlers:
            log.setLevel(logging.INFO)
            handler = logging.StreamHandler(sys.stdout)
            formatter = logging.Formatter('%(message)s')
            handler.setFormatter(formatter)
            log.addHandler(handler)
        self._log = log

    def log(self, message: str) -> None:
        self._log.info(message)


class NullLogger(Logger):
    """空日志记录器，什么都不做。"""

    def log(self, message: str) -> None:
        pass


# 全局 NullLogger 实例，作为默认参数使用
NULL_LOGGER = NullLogger()


def setup_cli_logger() -> Logger:
    """配置一个简单的日志记录器，将日志输出到控制台。"""
    return CLILogger()


def _resolve_server(region: BARegion) -> str | None:
    """把区服参数解析为具体区服名（auto 时探测实际安装的区服），无法确定时返回 None"""
    return region if region != "auto" else detect_BA_region()


def _load_char_map(args: UpdateTap | InstallTap, logger: Logger) -> CharacterInternalIDMap | None:
    """加载角色映射（可选，加载失败降级为无映射，不中止）"""
    if not args.bacii_path:
        return None
    bacii_path = Path(args.bacii_path)
    if not bacii_path.exists():
        logger.log(f"⚠️ Warning: BACII file not found: {bacii_path}")
        return None
    char_map = CharacterInternalIDMap()
    if not char_map.load(bacii_path, index_column=args.index_column):
        logger.log(f"⚠️ Warning: Failed to load character mapping from: {bacii_path}")
        return None
    return char_map


def _collect_valid_inputs(paths: list[Path], suffixes: set[str] | None, logger: Logger) -> list[Path]:
    """过滤出存在且后缀合法的输入文件

    Args:
        paths: 输入路径列表
        suffixes: 允许的后缀集合；为 None 时不检查后缀
        logger: 日志记录函数
    """
    valid: list[Path] = []
    for path in paths:
        if not path.is_file():
            logger.log(f"❌ Error: Input file '{path}' does not exist.")
        elif suffixes is not None and path.suffix.lower() not in suffixes:
            expected = ", ".join(sorted(suffixes))
            logger.log(f"❌ Error: Unsupported file type '{path.name}' (expected {expected}).")
        else:
            valid.append(path)
    return valid


def handle_update(args: UpdateTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'update' 命令的逻辑。"""
    logger.log("--- Start Mod Update ---")

    old_mod_paths = [Path(p) for p in args.old]
    output_dir = Path(args.output_dir)

    # 验证输入文件
    valid_old_paths = _collect_valid_inputs(old_mod_paths, None, logger)
    if not valid_old_paths:
        logger.log("❌ Error: No valid old Mod files provided.")
        return

    # 确保输出目录存在
    output_dir.mkdir(parents=True, exist_ok=True)

    # zip 输入解包到临时目录，处理结束后自动清理
    with tempfile.TemporaryDirectory(prefix="bamt_update_") as temp_dir:
        source_paths = expand_mod_inputs(valid_old_paths, Path(temp_dir), logger.log)
        if not source_paths:
            logger.log("❌ Error: No bundle files found in the provided input.")
            return
        _update_bundles(args, logger, source_paths, output_dir)


def _update_bundles(args: UpdateTap, logger: Logger, source_paths: list[Path], output_dir: Path) -> None:
    """对已展开的源 bundle 定位目标文件并执行更新。"""
    # 确定资源目录：优先使用 --resource-dir，否则自动搜寻
    resource_dir = args.resource_dir or get_BA_path(args.region)

    target_paths: list[Path] = []
    if args.target:
        target_paths = [Path(t) for t in args.target]
        # 验证target文件
        valid_target_paths = []
        for t in target_paths:
            if t.is_file():
                valid_target_paths.append(t)
            else:
                logger.log(f"❌ Error: Target file '{t}' does not exist.")
        target_paths = valid_target_paths

    elif resource_dir:
        logger.log(f"Searching target bundles in '{resource_dir}'...")
        resource_path = Path(resource_dir)
        if not resource_path.is_dir():
            logger.log(f"❌ Error: Game resource directory '{resource_path}' does not exist or is not a directory.")
            return

        found_paths, message = find_target_bundles(source_paths, get_search_dirs(resource_path), logger.log)
        if not found_paths:
            logger.log(f"❌ Auto-search failed: {message}")
            return
        target_paths = found_paths
    else:
        logger.log("❌ Error: Must provide '--target' or '--resource-dir' to determine the target resource files.")
        return

    logger.log(f"Files to process: {len(source_paths)}")
    for p in source_paths:
        logger.log(f"  - {p.name}")

    asset_types = set(args.asset_types)
    logger.log(f"Specified asset replacement types: {', '.join(asset_types)}")

    save_options = SaveOptions(
        perform_crc=not args.no_crc,
        extra_bytes=parse_hex_bytes(args.extra_bytes),
        compression=args.compression
    )

    spine_options = SkelConvertOptions(
        enabled=args.skel_converter_path is not None,
        converter_path=Path(args.skel_converter_path) if args.skel_converter_path else None,
        target_version=args.target_spine_version or None,
    )

    # 调用核心处理函数
    result = process_mod_update(
        source_paths=source_paths,
        target_paths=target_paths,
        output_dir=output_dir,
        asset_types_to_replace=asset_types,
        save_options=save_options,
        spine_options=spine_options,
        match_strategy=args.strategy,
        skip_unchanged=not args.save_all,
        log=logger.log,
    )

    logger.log("\n" + "="*50)
    if result.success:
        logger.log(f"✅ Operation Successful: {result.message}")
    else:
        logger.log(f"❌ Operation Failed: {result.message}")

    if result.file_pairs:
        logger.log(f"Output files: {len(result.file_pairs)}")
        for pair in result.file_pairs:
            logger.log(f"  - {pair.source}")
    else:
        logger.log("  - No file pairs processed.")

    if args.zip_output and result.file_pairs:
        char_map = _load_char_map(args, logger)
        zip_path = pack_output_zip(
            [pair.output for pair in result.file_pairs],
            output_dir,
            source_paths,
            template=args.zip_name_template or DEFAULT_ZIP_NAME_TEMPLATE,
            server=_resolve_server(args.region),
            char_name_lookup=partial(char_map.lookup, field=args.name_field) if char_map else None,
            log=logger.log,
        )
        logger.log(f"Zip archive: {zip_path}")

def handle_batch_update(args: BatchUpdateTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'batch-update' 命令的逻辑。"""
    logger.log("--- Start Batch Mod Update ---")

    input_dir = Path(args.input_dir)
    output_dir = Path(args.output_dir)

    # 验证输入目录
    if not input_dir.is_dir():
        logger.log(f"❌ Error: Input directory '{input_dir}' does not exist or is not a directory.")
        return

    # 确保输出目录存在
    output_dir.mkdir(parents=True, exist_ok=True)

    # 确定资源目录
    resource_dir = args.resource_dir or get_BA_path(args.region)
    if not resource_dir:
        logger.log("❌ Error: Cannot find game resource directory. Please provide --resource-dir.")
        return

    resource_path = Path(resource_dir)
    if not resource_path.is_dir():
        logger.log(f"❌ Error: Game resource directory '{resource_path}' does not exist or is not a directory.")
        return

    # 获取搜索路径
    search_paths = get_search_dirs(resource_path)
    logger.log(f"Searching for new bundles in '{resource_path}'...")

    # 收集输入目录中的 bundle 与压缩包
    input_files = sorted(input_dir.glob("*.bundle")) + sorted(input_dir.glob("*.zip"))
    if not input_files:
        logger.log(f"❌ Error: No .bundle or .zip files found in input directory '{input_dir}'.")
        return

    # 压缩包输入解包到临时目录，处理结束后自动清理
    with tempfile.TemporaryDirectory(prefix="bamt_batch_") as temp_dir:
        mod_file_list = expand_mod_inputs(input_files, Path(temp_dir), logger.log)
        if not mod_file_list:
            logger.log(f"❌ Error: No bundle files found in input directory '{input_dir}'.")
            return

        logger.log(f"Found {len(mod_file_list)} bundle file(s) to process:")
        for f in mod_file_list:
            logger.log(f"  - {f.name}")

        _batch_update(args, logger, mod_file_list, search_paths, output_dir)


def _batch_update(
    args: BatchUpdateTap,
    logger: Logger,
    mod_file_list: list[Path],
    search_paths: list[Path],
    output_dir: Path,
) -> None:
    """对已展开的 bundle 列表执行批量更新。"""

    # 处理资源类型
    asset_types = set(args.asset_types)
    if 'ALL' in asset_types:
        asset_types = {'ALL'}
    logger.log(f"Specified asset replacement types: {', '.join(asset_types)}")

    # 创建保存选项
    save_options = SaveOptions(
        perform_crc=not args.no_crc,
        extra_bytes=parse_hex_bytes(args.extra_bytes),
        compression=args.compression
    )

    # 创建Spine选项
    spine_options = SkelConvertOptions(
        enabled=args.skel_converter_path is not None,
        converter_path=Path(args.skel_converter_path) if args.skel_converter_path else None,
        target_version=args.target_spine_version or None,
    )

    callback_log = lambda current, total, filename: logger.log(
            f"[{current}/{total}] Processing: {filename}"
        )

    # 调用批量处理函数
    result = process_batch_mod_update(
        mod_file_list=mod_file_list,
        search_paths=search_paths,
        output_dir=output_dir,
        asset_types_to_replace=asset_types,
        save_options=save_options,
        spine_options=spine_options,
        log=logger.log,
        progress_callback=callback_log,
        skip_unchanged=True,
        match_strategy=args.strategy,
        max_workers=max(1, args.max_workers),
    )

    # 输出结果摘要
    logger.log("\n" + "="*50)
    logger.log(f"Batch Update Summary:")
    logger.log(f"  Total files: {len(mod_file_list)}")
    logger.log(f"  Successful: {result.success_count}")
    logger.log(f"  Failed: {result.fail_count}")

    if result.file_pairs:
        logger.log(f"\n✅ Output files ({len(result.file_pairs)}):")
        for pair in result.file_pairs:
            logger.log(f"  - {pair.output.name}")

    if result.failed_tasks:
        logger.log(f"\n❌ Failed tasks:")
        for task in result.failed_tasks:
            logger.log(f"  - {task}")

    logger.log("="*50)


# 安装动作 → 英文展示标签（CLI 自身输出不本地化）
_ACTION_LABELS: dict[InstallAction, str] = {
    InstallAction.DIRECT_REPLACE: "replace same-name",
    InstallAction.UPDATE: "update existing",
    InstallAction.NOT_FOUND: "target not found",
    InstallAction.ERROR: "error",
    InstallAction.MIXED: "mixed",
}


def handle_install(args: InstallTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'install' 命令的逻辑（复用 core/mod_install 的 plan + execute）。"""
    logger.log("--- Start Mod Install ---")

    # 验证输入文件（.bundle / .backup / .zip，与 GUI 一致）
    valid_inputs = _collect_valid_inputs(
        [Path(p) for p in args.mods], {".bundle", ".backup", ".zip"}, logger
    )
    if not valid_inputs:
        logger.log("❌ Error: No valid mod files provided.")
        return

    # zip 输入解包到临时目录，安装结束后自动清理（plan / execute 都在此作用域内）
    with tempfile.TemporaryDirectory(prefix="bamt_install_") as temp_dir:
        valid_paths = expand_mod_inputs(valid_inputs, Path(temp_dir), logger.log)
        if not valid_paths:
            logger.log("❌ Error: No bundle files found in the provided input.")
            return
        _install_bundles(args, logger, valid_paths)


def _install_bundles(args: InstallTap, logger: Logger, mod_paths: list[Path]) -> None:
    """对已展开的 mod bundle 执行 plan、逐组确认与 execute。"""
    # 定位游戏目录（install 必须有游戏目录）
    resource_dir = args.resource_dir or get_BA_path(args.region)
    if not resource_dir:
        logger.log("❌ Error: Cannot find game resource directory. Please provide --resource-dir.")
        return
    game_dir = Path(resource_dir)
    if not game_dir.is_dir():
        logger.log(f"❌ Error: Game resource directory '{game_dir}' does not exist or is not a directory.")
        return

    # 确保输出目录存在
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 加载角色映射（可选，加载失败降级为无映射，不中止）
    char_map = _load_char_map(args, logger)

    def group_display(group: ModGroup) -> str:
        """组名展示：[category] name (core)，无映射或查不到时回退 core（对齐 GUI）。"""
        name = (char_map.lookup(group.core, args.name_field) if char_map else "") or ""
        display = f"{name} ({group.core})" if name else group.core
        return f"[{group.category}] {display}" if group.category else display

    # 分析（纯读不写盘）
    groups = plan_mod_install(mod_paths, get_search_dirs(game_dir), logger.log)

    def installable(group: ModGroup) -> bool:
        """组是否可安装（NOT_FOUND/ERROR 不可安装，与 GUI 判定一致）。"""
        return group.group_action in (
            InstallAction.DIRECT_REPLACE, InstallAction.UPDATE, InstallAction.MIXED,
        )

    # 打印组摘要
    logger.log(f"\nFound {len(groups)} group(s):")
    total = len(groups)
    for i, group in enumerate(groups, 1):
        logger.log(f"[{i}/{total}] {group_display(group)} ({len(group.files)} file(s)) - {_ACTION_LABELS[group.group_action]}")
        for f in group.files:
            note = f" - {f.note}" if f.note else ""
            logger.log(f"    - {f.mod_path.name} ({_ACTION_LABELS[f.action]}){note}")

    # 收集决策：--yes 全部安装可安装组，否则逐组确认
    if args.yes:
        selected = [g for g in groups if installable(g)]
    else:
        selected: list[ModGroup] = []
        install_all = False
        # 逐组确认选项说明（仅打印一次）
        logger.log("\nChoices: [Y] install this group (default), [n] skip, [a] install this and all remaining groups, [q] cancel.")
        for i, group in enumerate(groups, 1):
            if not installable(group):
                logger.log(f"Skip group [{i}/{total}] {group_display(group)} (not installable).")
                continue
            try:
                answer = (
                    'y' if install_all
                    else input(f"Install group [{i}/{total}] {group_display(group)}? [Y/n/a/q]: ").strip().lower()
                )
            except (EOFError, KeyboardInterrupt):
                answer = 'q'  # 管道/脚本场景下视作中止
            if answer == 'q':
                logger.log("❌ Operation cancelled.")
                return
            if answer == 'a':
                install_all = True
            if answer in ('', 'y', 'a'):
                selected.append(group)
            else:
                logger.log(f"  > Skipped group {group_display(group)}.")
    if not selected:
        logger.log("Nothing to install.")
        return

    logger.log(f"\nInstalling {len(selected)} group(s)...")

    save_options = SaveOptions(
        perform_crc=not args.no_crc,
        extra_bytes=parse_hex_bytes(args.extra_bytes),
        compression=args.compression
    )

    spine_options = SkelConvertOptions(
        enabled=args.skel_converter_path is not None,
        converter_path=Path(args.skel_converter_path) if args.skel_converter_path else None,
        target_version=args.target_spine_version or None,
    )

    # 动画缺失预检（提供渲染工具路径即启用，内部 is_valid() 再校验文件存在）
    anim_check = AnimCheckOptions(enabled=False, backend=None)
    if args.spine_renderer_path:
        try:
            anim_check = AnimCheckOptions(
                enabled=True,
                backend=resolve_spine_backend(args.spine_renderer, Path(args.spine_renderer_path)),
            )
        except ValueError as e:
            logger.log(f"❌ Error: {e}")
            return

    progress_callback = lambda current, total, filename: logger.log(
        f"[{current}/{total}] Installing: {filename}"
    )

    # 调用核心安装函数
    result = execute_mod_install(
        groups=selected,
        output_dir=output_dir,
        asset_types_to_replace=set(args.asset_types),
        save_options=save_options,
        spine_options=spine_options,
        match_strategy=args.strategy,
        anim_check=anim_check,
        create_backup=not args.no_backup,
        log=logger.log,
        progress_callback=progress_callback,
        max_workers=max(1, args.max_workers),
    )

    # 输出结果摘要
    logger.log("\n" + "="*50)
    logger.log("Install Summary:")
    logger.log(f"  Installed: {result.installed_groups} group(s)")
    logger.log(f"  Skipped:   {result.skipped_groups} group(s)")
    logger.log(f"  Failed:    {len(result.failed_groups)} group(s)")

    if result.failed_groups:
        logger.log("\n❌ Failed groups:")
        display_map = {g.core: group_display(g) for g in selected}
        for core, reason in result.failed_groups:
            logger.log(f"  - [{display_map.get(core, core)}] {reason}")

    if result.anim_diffs:
        logger.log("\n⚠️ Missing animations detected (warning only, not a failure):")
        for name, missing in result.anim_diffs.items():
            logger.log(f"  - {name}: {', '.join(missing)}")

    logger.log("="*50)


def handle_asset_packing(args: PackTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'pack' 命令的逻辑。"""
    logger.log("--- Start Asset Packing ---")

    bundle_paths = [Path(b) for b in args.bundle]
    asset_folder = Path(args.folder)
    output_dir = Path(args.output_dir)

    # 验证bundle文件
    valid_bundle_paths: list[Path] = []
    for b in bundle_paths:
        if b.is_file():
            valid_bundle_paths.append(b)
        else:
            logger.log(f"❌ Error: Bundle file '{b}' does not exist.")
    if not valid_bundle_paths:
        logger.log("❌ Error: No valid bundle files provided.")
        return

    # 验证资源文件夹
    if not asset_folder.is_dir():
        logger.log(f"❌ Error: Asset folder '{asset_folder}' does not exist.")
        return

    # 确保输出目录存在
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.log(f"Bundle files to process: {len(valid_bundle_paths)}")
    for b in valid_bundle_paths:
        logger.log(f"  - {b.name}")

    logger.log(f"Asset folder: {asset_folder}")

    # 创建 SaveOptions 和 SpineOptions 对象
    save_options = SaveOptions(
        perform_crc=not args.no_crc,
        extra_bytes=parse_hex_bytes(args.extra_bytes),
        compression=args.compression
    )

    spine_options = SkelConvertOptions(
        enabled=args.skel_converter_path is not None,
        converter_path=Path(args.skel_converter_path) if args.skel_converter_path else None,
        target_version=args.target_spine_version or None,
    )

    # 调用核心处理函数
    success, message, file_pairs = process_asset_packing(
        target_bundle_path=valid_bundle_paths,
        assets=[asset_folder],
        output_dir=output_dir,
        save_options=save_options,
        spine_options=spine_options,
        skip_unchanged=not args.save_all,
        log=logger.log
    )

    logger.log("\n" + "="*50)
    if success:
        logger.log(f"✅ Operation Successful: {message}")
    else:
        logger.log(f"❌ Operation Failed: {message}")

    if file_pairs:
        logger.log(f"Total file pairs: {len(file_pairs)}")
        for pair in file_pairs:
            logger.log(f"  - {pair.output} -> {pair.source}")
    else:
        logger.log("  - No file pairs processed.")

    if args.zip_output and file_pairs:
        char_map = _load_char_map(args, logger)
        zip_path = pack_output_zip(
            [pair.output for pair in file_pairs],
            output_dir,
            valid_bundle_paths,
            template=args.zip_name_template or DEFAULT_ZIP_NAME_TEMPLATE,
            server=_resolve_server(args.region),
            char_name_lookup=partial(char_map.lookup, field=args.name_field) if char_map else None,
            log=logger.log,
        )
        logger.log(f"Zip archive: {zip_path}")

    logger.log("="*50)


def handle_crc(args: CrcTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'crc' 命令的逻辑。"""
    logger.log("--- Start CRC Tool ---")

    files = [Path(p) for p in args.files]

    def compute_crc_hex(path: Path) -> str:
        """计算文件 CRC32 的十六进制字符串，读取失败时返回空字符串。"""
        try:
            with open(path, "rb") as f:
                return f"{compute_crc32(f.read()):08X}"
        except Exception as e:
            logger.log(f"❌ Error computing CRC: {e}")
            return ""

    # --- 模式 1: 仅检查/计算 CRC ---
    if args.check:
        if not 1 <= len(files) <= 2:
            logger.log("❌ Error: Check mode accepts 1 or 2 files.")
            return
        for file_path in files:
            if not file_path.is_file():
                logger.log(f"❌ Error: File '{file_path}' does not exist.")
                return

        # 两个文件：分别计算并互相对比
        if len(files) == 2:
            first_crc_hex = compute_crc_hex(files[0])
            second_crc_hex = compute_crc_hex(files[1])
            if not first_crc_hex or not second_crc_hex:
                return
            logger.log(f"File CRC32: {first_crc_hex}  ({files[0].name})")
            logger.log(f"File CRC32: {second_crc_hex}  ({files[1].name})")
            if first_crc_hex == second_crc_hex:
                logger.log("✅ CRC Match: Yes")
            else:
                logger.log("❌ CRC Match: No")
            return

        # 单个文件：计算 CRC
        single_path = files[0]
        single_crc_hex = compute_crc_hex(single_path)
        if not single_crc_hex:
            return
        logger.log(f"File CRC32: {single_crc_hex}  ({single_path.name})")

        # 对比文件名中的期望 CRC（若有）
        crc_str = parse_filename(single_path.name).crc
        if crc_str:
            expected_crc = int(crc_str)
            logger.log(f"Expected CRC from filename: {expected_crc:08X}")
            if expected_crc == int(single_crc_hex, 16):
                logger.log("✅ CRC Match: Yes")
            else:
                logger.log("❌ CRC Match: No")

        # 可选：仅当显式提供 --resource-dir 或 --region 时，在游戏目录中搜索同名文件对比
        if args.resource_dir is None and args.region == 'auto':
            return
        resource_dir = args.resource_dir or get_BA_path(args.region)
        if not resource_dir:
            logger.log("⚠ Could not auto-detect game install path, skipping comparison.")
            return
        game_dir = Path(resource_dir)
        if not game_dir.is_dir():
            logger.log(f"⚠ Game resource directory '{game_dir}' does not exist or is not a directory, skipping comparison.")
            return

        logger.log(f"Searching for same-name file in '{game_dir}'...")
        original_path: Path | None = None
        for dir_path in get_search_dirs(game_dir):
            if not dir_path.exists():
                continue
            candidate = dir_path / single_path.name
            if candidate.is_file():
                original_path = candidate
                break
        if original_path is None:
            logger.log(f"⚠ Auto-search failed: File '{single_path.name}' not found in search directories, skipping comparison.")
            return
        logger.log(f"  > Found original file: {original_path}")

        original_crc_hex = compute_crc_hex(original_path)
        if not original_crc_hex:
            return
        logger.log(f"Original File CRC32: {original_crc_hex}  ({original_path.name})")
        if original_crc_hex == single_crc_hex:
            logger.log("✅ CRC Match: Yes")
        else:
            logger.log("❌ CRC Match: No")
        return

    # --- 模式 2: 修正 CRC ---
    if len(files) != 1:
        logger.log("❌ Error: Fix mode accepts exactly 1 file.")
        return
    modified_path = files[0]
    if not modified_path.is_file():
        logger.log(f"❌ Error: Modified file '{modified_path}' does not exist.")
        return

    try:
        # 确定 target CRC：优先使用 --target-crc，其次从文件名提取
        if args.target_crc:
            target_crc = int(args.target_crc, 16)
            logger.log(f"Target CRC from argument: {target_crc:08X}")
        else:
            crc_str = parse_filename(modified_path.name).crc
            if not crc_str:
                logger.log("❌ Error: Could not extract target CRC from filename. Use '--target-crc' to specify it explicitly.")
                return
            target_crc = int(crc_str)
            logger.log(f"Target CRC from filename: {target_crc:08X}")

        # 检查当前 CRC 是否已匹配
        with open(modified_path, "rb") as f:
            current_crc = compute_crc32(f.read())
        
        if current_crc == target_crc:
            logger.log("⚠ CRC values already match, no fix needed.")
            return

        logger.log("CRC mismatch. Starting CRC fix...")

        if not args.no_backup:
            backup_path = modified_path.with_suffix(modified_path.suffix + '.backup')
            shutil.copy2(modified_path, backup_path)
            logger.log(f"  > Backup file created: {backup_path.name}")

        success = manipulate_file_crc(modified_path, target_crc, parse_hex_bytes(args.extra_bytes))

        if success:
            logger.log("✅ CRC Fix Successful! The modified file has been updated.")
        else:
            logger.log("❌ CRC Fix Failed.")

    except Exception as e:
        logger.log(f"❌ Error during CRC fix process: {e}")


def handle_parse(args: ParseTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'parse' 命令的逻辑。"""
    logger.log("--- Start Filename Parser ---")

    # 可选：加载角色ID映射表
    bacii_map: CharacterInternalIDMap | None = None
    if args.bacii_path:
        bacii_map = CharacterInternalIDMap()
        if not bacii_map.load(args.bacii_path, index_column=args.index_column):
            logger.log(f"⚠ Failed to load BACII from '{args.bacii_path}', character name lookup disabled.")
            bacii_map = None

    for filename_path in args.filenames:
        filename = Path(filename_path).name
        parsed = parse_filename(filename)

        logger.log(f"File: {filename}")
        logger.log(f"  category:      {parsed.category or '-'}")
        logger.log(f"  core:          {parsed.core or '-'}")
        logger.log(f"  res_type:      {parsed.res_type or '-'}")
        logger.log(f"  date:          {parsed.date or '-'}")
        crc_display = f"{parsed.crc} (0x{int(parsed.crc):08X})" if parsed.crc else "-"
        logger.log(f"  crc:           {crc_display}")
        logger.log(f"  prefix:        {parsed.prefix or '-'}")
        if parsed.core:
            logger.log(f"  search_prefix: {get_category_prefix(parsed.core)}")
        if bacii_map and parsed.core:
            name = bacii_map.lookup(parsed.core, args.name_field)
            logger.log(f"  character:     {name or '(not found)'}")


def handle_env(args: EnvTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'env' 命令，打印环境信息。"""
    logger.log(get_environment_info(ignore_tk=True))


def handle_extract(args: ExtractTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'extract' 命令的逻辑。"""
    logger.log("--- Start Asset Extraction ---")

    bundle_paths = [Path(b) for b in args.bundles]
    output_dir = Path(args.output_dir)

    # 验证bundle文件是否存在
    valid_bundles = []
    for bp in bundle_paths:
        if bp.is_file():
            valid_bundles.append(bp)
        else:
            logger.log(f"❌ Error: Bundle file '{bp}' does not exist.")

    if not valid_bundles:
        logger.log("❌ Error: No valid bundle files provided.")
        return

    # 确保基础输出目录存在
    output_dir.mkdir(parents=True, exist_ok=True)

    logger.log(f"Extracting all supported asset types: {', '.join(sorted(EXTRACTABLE_ASSET_TYPES))}")
    logger.log(f"Bundles to process: {len(valid_bundles)}")
    for bp in valid_bundles:
        logger.log(f"  - {bp.name}")

    # 创建SpineOptions对象
    spine_options = SkelConvertOptions(
        enabled=args.skel_converter_path is not None,
        converter_path=Path(args.skel_converter_path) if args.skel_converter_path else None,
        target_version=args.target_spine_version or None,
    )

    # 检查Spine降级配置
    if spine_options.enabled:
        if not spine_options.is_valid():
            logger.log("❌ Error: Spine downgrade is enabled but configuration is invalid.")
            logger.log("   Please provide a valid --skel-converter-path and --target-spine-version.")
            return
        logger.log(f"Spine downgrade enabled: target version {args.target_spine_version}")

    # 确定子目录名
    subdir_name = args.subdir.strip() if args.subdir else ""
    if not subdir_name and len(valid_bundles) == 1:
        # 单个bundle时，自动从文件名提取核心名作为子目录
        subdir_name = parse_filename(valid_bundles[0].stem).core

    # 确定最终输出路径
    if subdir_name:
        final_output_dir = output_dir / subdir_name
    else:
        final_output_dir = output_dir

    logger.log(f"Base output directory: {output_dir}")
    if subdir_name:
        logger.log(f"Subdirectory: {subdir_name}")
    logger.log(f"Final output directory: {final_output_dir}")

    # 调用核心处理函数
    success, message = process_asset_extraction(
        bundle_path=valid_bundles,
        output_dir=final_output_dir,
        spine_options=spine_options,
        enable_unpack_atlas=args.unpack_atlas,
        log=logger.log
    )

    logger.log("\n" + "="*50)
    if success:
        logger.log(f"✅ Operation Successful: {message}")
    else:
        logger.log(f"❌ Operation Failed: {message}")


def handle_report(args: ReportTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'report' 命令的逻辑。"""
    from datetime import datetime

    logger.log("--- Start Mod Report Generation ---")

    # 确定游戏目录
    resource_dir = args.resource_dir or get_BA_path(args.region)
    if not resource_dir:
        logger.log("❌ Error: Cannot find game resource directory. Please provide --resource-dir.")
        return

    game_dir = Path(resource_dir)
    if not game_dir.is_dir():
        logger.log(f"❌ Error: Game resource directory '{game_dir}' does not exist or is not a directory.")
        return

    # 确定输出路径
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = output_dir / f"mod_report_{timestamp}.md"

    logger.log(f"Game directory: {game_dir}")
    logger.log(f"Output path: {output_path}")

    # 加载角色名称映射
    char_map = None
    if args.bacii_path:
        bacii_path = Path(args.bacii_path)
        if bacii_path.exists():
            char_map = CharacterInternalIDMap()
            if char_map.load(bacii_path, index_column=args.index_column):
                logger.log(f"Loaded character mapping from: {bacii_path}")
            else:
                logger.log(f"⚠️ Warning: Failed to load character mapping from: {bacii_path}")
                char_map = None

    # 验证 Spine 渲染器路径（提供路径即启用渲染）
    backend = None
    if args.spine_renderer_path:
        tool_path = Path(args.spine_renderer_path)
        if not tool_path.exists():
            logger.log(f"❌ Error: Renderer tool not found: {tool_path}")
            return
        try:
            backend = resolve_spine_backend(args.spine_renderer, tool_path)
        except ValueError as e:
            logger.log(f"❌ Error: {e}")
            return
        logger.log(f"Spine rendering enabled: {tool_path}")

    # 进度回调
    progress_callback = lambda current, total, filename: logger.log(
        f"[{current}/{total}] Analyzing: {filename}"
    )

    # 调用核心处理函数
    success, message = generate_mod_report(
        game_dir=game_dir,
        output_path=output_path,
        char_map=char_map,
        char_name_field=args.name_field,
        enable_render=args.spine_renderer_path is not None,
        backend=backend,
        report_format=args.format,
        log=logger.log,
        progress_callback=progress_callback,
        max_workers=max(1, args.max_workers),
    )

    logger.log("\n" + "="*50)
    if success:
        logger.log(f"✅ Report Generated: {message}")
        logger.log(f"   Output: {output_path}")
    else:
        logger.log(f"❌ Report Generation Failed: {message}")


def handle_batch_preview(args: BatchPreviewTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'batch-preview' 命令的逻辑。"""
    logger.log("--- Start Batch Spine Preview Rendering ---")

    # 验证渲染工具路径
    tool_path = Path(args.spine_renderer_path)
    if not tool_path.exists():
        logger.log(f"❌ Error: Renderer tool not found: {tool_path}")
        return
    try:
        backend = resolve_spine_backend(args.spine_renderer, tool_path)
    except ValueError as e:
        logger.log(f"❌ Error: {e}")
        return

    # 确定游戏目录
    resource_dir = args.resource_dir or get_BA_path(args.region)
    if not resource_dir:
        logger.log("❌ Error: Cannot find game resource directory. Please provide --resource-dir.")
        return

    game_dir = Path(resource_dir)
    if not game_dir.is_dir():
        logger.log(f"❌ Error: Game resource directory '{game_dir}' does not exist or is not a directory.")
        return

    # 确保输出目录存在
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 渲染预设（Literal 类型已在 argparse 阶段校验取值）
    preset_map = {'low': RENDER_PRESET_LOW, 'high': RENDER_PRESET_HIGH}
    render_options = preset_map[args.preset]

    # 渲染分类
    if not args.categories:
        logger.log("❌ Error: All render categories are ignored. Nothing to render.")
        return

    logger.log(f"Game directory: {game_dir}")
    logger.log(f"Output directory: {output_dir.resolve()}")
    logger.log(f"Render preset: {args.preset}")
    logger.log(f"Render categories: {', '.join(args.categories)}")

    # 进度回调
    progress_callback = lambda current, total, filename: logger.log(
        f"[{current}/{total}] Rendering: {filename}"
    )

    # 调用核心渲染函数
    rendered, total = render_all_spine_previews(
        game_dir=game_dir,
        output_dir=output_dir,
        backend=backend,
        render_options=render_options,
        render_categories=args.categories,
        log=logger.log,
        progress_callback=progress_callback,
        max_workers=max(1, args.max_workers),
    )

    logger.log("\n" + "="*50)
    if total > 0:
        logger.log(f"✅ Batch Preview Rendering Complete: {rendered}/{total} group(s) rendered.")
        logger.log(f"   Output: {output_dir.resolve()}")
    else:
        logger.log("❌ No preview images rendered.")


def handle_backup(args: BackupTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'backup' 命令的逻辑。"""
    logger.log("--- Start Mod Backup ---")

    # 确定游戏目录
    resource_dir = args.resource_dir or get_BA_path(args.region)
    if not resource_dir:
        logger.log("❌ Error: Cannot find game resource directory. Please provide --resource-dir.")
        return

    game_dir = Path(resource_dir)
    if not game_dir.is_dir():
        logger.log(f"❌ Error: Game resource directory '{game_dir}' does not exist or is not a directory.")
        return

    # 确定备份目录
    backup_dir = Path(args.output_dir)

    logger.log(f"Game directory: {game_dir}")
    logger.log(f"Backup directory: {backup_dir}")

    # 1. 扫描 bundle 文件
    logger.log("Scanning for bundle files...")
    items = list_bundle_files(game_dir)
    if not items:
        logger.log("❌ No bundle files found.")
        return

    logger.log(f"Found {len(items)} bundle file(s).")

    # 2. 分析尾部字节，过滤 mod 文件
    logger.log("Analyzing trailing bytes...")
    mod_files: list[Path] = []
    total = len(items)
    for i, item in enumerate(items):
        analyze_trailing(item)
        if item.trailing_bytes and item.trailing_bytes > 0:
            mod_files.append(item.path)
        logger.log(f"  [{i + 1}/{total}] {item.path.name}")

    if not mod_files:
        logger.log("❌ No modded files found.")
        return

    # 2.5 Detect spine textassets companions to include (png-only mods leave textassets untouched)
    companions = find_textasset_companions(mod_files, items, game_dir, logger.log)
    if companions:
        logger.log(f"Including {len(companions)} companion textassets bundle(s).")
        mod_files.extend(companions)

    logger.log(f"Found {len(mod_files)} modded file(s).")

    # 3. 创建备份目录
    if backup_dir.exists():
        if not args.yes:
            logger.log(f"⚠️  Backup directory already exists: {backup_dir.resolve()}")
            logger.log("    Clearing it will DELETE all existing files in that directory.")
            answer = input('    Type "YES" or "Y" to confirm: ').strip()
            if answer not in ("YES", "Y", "yes", "y"):
                logger.log("❌ Operation cancelled.")
                return
        logger.log(f"Clearing existing backup directory: {backup_dir.resolve()}")
        shutil.rmtree(backup_dir)
    backup_dir.mkdir(parents=True)

    # 4. 复制 mod 文件到备份目录
    logger.log("Copying mod files...")
    mod_total = len(mod_files)
    for i, source_path in enumerate(mod_files):
        try:
            rel_path = source_path.relative_to(game_dir)
        except ValueError:
            rel_path = Path(source_path.name)

        dest_path = backup_dir / rel_path
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, dest_path)
        logger.log(f"  [{i + 1}/{mod_total}] {rel_path}")

    logger.log("\n" + "="*50)
    logger.log(f"✅ Backup complete: {mod_total} file(s) saved to {backup_dir.resolve()}")


def _resolve_cab_cache(args: InspectTap | TraceTap) -> Path | None:
    """解析 CAB 映射缓存路径：--no-cache 禁用；未指定 --cab-cache 时用默认位置"""
    if getattr(args, 'no_cache', False):
        return None
    return args.cab_cache or (EXE_DIR / "Addons" / "cab_cache.json")


def handle_inspect(args: InspectTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'inspect' 命令的逻辑。"""
    logger.log("--- Start Bundle Inspection ---")

    # 验证输入文件
    bundle_paths = [Path(p) for p in args.bundle]
    valid_paths = []
    for p in bundle_paths:
        if p.is_file():
            valid_paths.append(p)
        else:
            logger.log(f"❌ Error: Bundle file '{p}' does not exist.")
    if not valid_paths:
        logger.log("❌ Error: No valid bundle files provided.")
        return

    # 跨包解析目录（可选；--local-only 时跳过探测）
    resource_dir = None
    if args.local_only:
        logger.log("Local-only mode: cross-bundle resolution disabled.")
    else:
        resource_dir = args.resource_dir or get_BA_path(args.region)
        if resource_dir:
            logger.log(f"Game resource directory: {resource_dir}")
        else:
            logger.log("Cross-bundle resolution disabled (no resource directory).")

    inspect_bundles(
        valid_paths,
        log=logger.log,
        resource_dir=Path(resource_dir) if resource_dir else None,
        cache_path=_resolve_cab_cache(args),
        local_only=args.local_only,
    )


def handle_trace(args: TraceTap, logger: Logger = NULL_LOGGER) -> None:
    """处理 'trace' 命令的逻辑。"""
    logger.log("--- Start Bundle Reference Tracing ---")

    bundle_path = Path(args.bundle)
    if not bundle_path.is_file():
        logger.log(f"❌ Error: Bundle file '{bundle_path}' does not exist.")
        return

    # 跨包解析目录（可选；--local-only 时跳过探测）
    resource_dir = None
    if args.local_only:
        logger.log("Local-only mode: cross-bundle resolution disabled.")
    else:
        resource_dir = args.resource_dir or get_BA_path(args.region)
        if resource_dir:
            logger.log(f"Game resource directory: {resource_dir}")
        else:
            logger.log("Cross-bundle resolution disabled (no resource directory).")

    trace_bundle(
        bundle_path,
        log=logger.log,
        path_id=args.path_id,
        resource_dir=Path(resource_dir) if resource_dir else None,
        cache_path=_resolve_cab_cache(args),
        local_only=args.local_only,
    )
