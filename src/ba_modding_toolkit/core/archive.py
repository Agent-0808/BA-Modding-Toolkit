# core/archive.py
"""压缩包输入/输出支持：检查、解包、打包与输出命名。"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import zipfile

from ..i18n import t
from ..models import LogFunc
from ..naming import format_char_label, parse_filename
from ..bundle import Bundle
from ..utils import is_safe_relative_name, no_log, sanitize_filename

# 输出 zip 的默认命名模板；缺段由 build_zip_name 清理
DEFAULT_ZIP_NAME_TEMPLATE = "{display_name}_{category}_{platform}_{server}"

# Unity 目标平台名 → zip 命名用的平台段
PLATFORM_NAMES = {
    "StandaloneWindows64": "windows",
    "Android": "android",
    "iPhonePlayer": "ios",
}

ZIP_SUFFIX = ".zip"
_BUNDLE_SUFFIX = ".bundle"


def _is_bundle_member(name: str) -> bool:
    """zip 成员名是否为一个 bundle 文件（忽略目录项与大小写）"""
    return not name.endswith("/") and Path(name).name.lower().endswith(_BUNDLE_SUFFIX)


@dataclass(frozen=True)
class ModSummary:
    """压缩包内容摘要：只读中央目录得出，不解包。

    Attributes:
        path:     来源归档路径
        bundles:  zip 内 bundle 成员名
        others:   其余成员名
        core:     首个可解析 bundle 的 core，无可解析 bundle 时为 None
        category: 首个可解析 bundle 的 category
        cores:    全部可解析 bundle 的 core 集合，多于一个即「包内多 core」
        valid:    是否为可读取的 zip（损坏或非 zip 文件时为 False）
    """

    path: Path
    bundles: list[str]
    others: list[str]
    core: str | None
    category: str | None
    cores: set[str]
    valid: bool = True


def inspect_zip(zip_path: Path) -> ModSummary:
    """读取 zip 中央目录，返回内容摘要（不解包、不落盘）。

    无法读取（损坏或不是 zip）时返回 valid=False 的空摘要，不抛异常。

    Args:
        zip_path: zip 文件路径

    Returns:
        ModSummary: 内容摘要
    """
    try:
        with zipfile.ZipFile(zip_path) as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
    except zipfile.BadZipFile:
        return ModSummary(zip_path, [], [], None, None, set(), valid=False)

    bundles = [n for n in names if _is_bundle_member(n)]
    bundle_set = set(bundles)

    cores: set[str] = set()
    core: str | None = None
    category: str | None = None
    for name in bundles:
        parsed = parse_filename(Path(name).name)
        if not parsed.date:
            # 无日期中轴的名字不是游戏 bundle 命名，不参与 core 判定
            continue
        cores.add(parsed.core)
        if core is None:
            core, category = parsed.core, parsed.category

    return ModSummary(
        path=zip_path,
        bundles=bundles,
        others=[n for n in names if n not in bundle_set],
        core=core,
        category=category,
        cores=cores,
    )


def extract_bundles(zip_path: Path, dest: Path, log: LogFunc = no_log) -> list[Path]:
    """把 zip 内的 bundle 解包到 dest（保留包内相对路径），返回解包出的文件路径。

    成员名来自不可信文件，越界或绝对路径的成员直接跳过。

    Args:
        zip_path: zip 文件路径
        dest:     解包目标目录，不存在时自动创建
        log:      日志记录函数

    Returns:
        list[Path]: 解包出的 bundle 路径
    """
    dest.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    try:
        with zipfile.ZipFile(zip_path) as zf:
            for name in zf.namelist():
                if not _is_bundle_member(name):
                    continue
                if not is_safe_relative_name(name):
                    log(t("log.zip.unsafe_member", name=zip_path.name, member=name))
                    continue
                target = dest / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(name) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                paths.append(target)
    except zipfile.BadZipFile:
        log(t("log.zip.invalid_archive", name=zip_path.name))
        return []

    return paths


def pack_zip(files: list[Path], zip_path: Path, log: LogFunc = no_log) -> Path:
    """把文件平铺打包为 zip（zip 内只有文件名，不带目录层级）。

    Args:
        files:    待打包的文件路径列表
        zip_path: 输出 zip 路径，父目录不存在时自动创建
        log:      日志记录函数

    Returns:
        Path: 输出 zip 路径
    """
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for file in files:
            zf.write(file, arcname=file.name)
    log(t("log.zip.packed", name=zip_path.name, count=len(files)))
    return zip_path


@dataclass(frozen=True)
class ZipNameContext:
    """输出 zip 命名所需的元数据；缺失项留空，渲染时省略对应片段。

    Attributes:
        core:      核心名（必有）
        category:  资源分类
        char_name: 角色名，查不到时留空，渲染时只保留 core
        platform:  目标平台（windows / android / ios）
        server:    区服（global / japan / china）
    """

    core: str
    category: str | None = None
    char_name: str | None = None
    platform: str | None = None
    server: str | None = None

    @property
    def display_name(self) -> str:
        """有角色名时呈现为「角色名(core)」，否则退回 core（文件名不加空格）"""
        return format_char_label(self.core, self.char_name, template="{char_name}({core})")


class _EmptyOnMissing(dict):
    """format_map 用：模板里未提供的占位符渲染为空串"""

    def __missing__(self, key: str) -> str:
        return ""


def build_zip_name(template: str, ctx: ZipNameContext) -> str:
    """按模板渲染输出 zip 的文件名，并清洗成合法文件名。

    缺段（None / 空串）对应的片段会被省略；模板语法不合法时退回默认模板；
    模板中未知的占位符渲染为空串。

    Args:
        template: 命名模板，如 "{char_name}({core})_{category}_{platform}_{server}"
        ctx:      命名元数据

    Returns:
        str: 带 .zip 扩展名的合法文件名
    """
    values = _EmptyOnMissing(
        core=ctx.core,
        display_name=ctx.display_name,
        category=ctx.category or "",
        char_name=ctx.char_name or "",
        platform=ctx.platform or "",
        server=ctx.server or "",
    )

    try:
        raw = template.format_map(values)
    except (ValueError, IndexError):
        # 模板语法不合法（如未闭合的 {}），退回默认模板
        raw = DEFAULT_ZIP_NAME_TEMPLATE.format_map(values)

    # 清理缺段留下的空括号与连续下划线；空格是合法字符（角色名可能带空格）保留
    name = re.sub(r"\(\s*\)", "", raw)
    name = re.sub(r"_{2,}", "_", name).strip("_ ")
    name = sanitize_filename(name, reserve=len(ZIP_SUFFIX))
    # 非法字符被替换成 _ 后可能产生新的连续下划线（不裁剪首尾，避免破坏保留名的 _ 前缀）
    return re.sub(r"_{2,}", "_", name) + ZIP_SUFFIX


def pack_output_zip(
    files: list[Path],
    output_dir: Path,
    source_paths: list[Path],
    *,
    template: str = DEFAULT_ZIP_NAME_TEMPLATE,
    server: str | None = None,
    char_name_lookup: Callable[[str], str | None] | None = None,
    log: LogFunc = no_log,
) -> Path:
    """把更新产出的文件打包为一个 zip，文件名按模板生成。

    core / category 取首个可解析的源 bundle 名；platform 读取首个输出文件的平台信息。

    Args:
        files:            待打包的输出文件
        output_dir:       zip 输出目录
        source_paths:     源 bundle 路径（用于取 core / category）
        template:         命名模板
        server:           区服名，未知时留空
        char_name_lookup: core → 角色名的查询函数，查不到时留空
        log:              日志记录函数

    Returns:
        Path: 输出 zip 路径
    """
    core, category = "", None
    for path in source_paths:
        parsed = parse_filename(path.name)
        if parsed.date:
            core, category = parsed.core, parsed.category
            break

    platform = None
    bundle = Bundle.load(files[0], log)
    if bundle:
        platform = PLATFORM_NAMES.get(bundle.platform_info[0])

    char_name = char_name_lookup(core) if char_name_lookup and core else None
    name = build_zip_name(template, ZipNameContext(core, category, char_name, platform, server))
    return pack_zip(files, output_dir / name, log)


def expand_mod_inputs(paths: list[Path], dest_root: Path, log: LogFunc = no_log) -> list[Path]:
    """把输入路径展开为 bundle 路径列表：zip 解包到 dest_root/<zip 名>/，其余路径原样保留。

    调用方负责 dest_root 的生命周期（通常是一个临时目录）。
    输入不是一个 mod 的一组文件（多 zip、zip 与散装混选、包内多 core）时只输出一行日志，不阻断。

    Args:
        paths:     输入路径列表（zip 与散装文件可任意混合）
        dest_root: zip 解包根目录，不存在时自动创建
        log:       日志记录函数

    Returns:
        list[Path]: 展开后的 bundle 路径列表
    """
    zips = [p for p in paths if p.suffix.lower() == ZIP_SUFFIX]
    if not zips:
        return list(paths)

    if len(zips) > 1 or len(zips) != len(paths):
        log(t("log.zip.mixed_sources", files=len(paths), archives=len(zips)))

    expanded: list[Path] = []
    for path in paths:
        if path.suffix.lower() != ZIP_SUFFIX:
            expanded.append(path)
            continue

        summary = inspect_zip(path)
        if not summary.valid:
            log(t("log.zip.invalid_archive", name=path.name))
            continue
        if not summary.bundles:
            log(t("message.zip.no_bundles", name=path.name))
            continue

        # 每个 zip 独立子目录，避免多个 zip 内的同名 bundle 互相覆盖
        extracted = extract_bundles(path, dest_root / path.stem, log)
        log(t("log.zip.extracted", name=path.name, count=len(extracted)))
        if len(summary.cores) > 1:
            log(t("log.zip.multiple_cores", name=path.name, cores=", ".join(sorted(summary.cores))))
        expanded.extend(extracted)

    return expanded
