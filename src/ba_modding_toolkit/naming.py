# naming.py

import csv
import re
from pathlib import Path
from typing import NamedTuple

# -------- 文件名解析常量 --------

PRELOAD_PREFIX = (
    "prologgroup-",
    "prologdepengroup-"
)

FIXED_PREFIX = (
    "assets-_mx-",
)

# 日服版额外的资源类型后缀
RESOURCE_TYPES_TEXT = {
    'textures', 'textassets', 'meshes', 'materials',
    'assets', 'animationclips', 'audio', 'prefabs', 'timelines'
}
RESOURCE_TYPES_NUM = {
    '000', '001', '002', '003', '004', '005', '006', '007', '008', '009',
    '010', '011', '012', '013', '014', '015', '016', '017', '018', '019',
}

# 带类型标记的 dump 文件二级扩展名 → 资源类型名（如 {name}.mesh.bytes / {name}.mesh.dat / {name}.animationclip.dat）
# 值为 AssetType（UnityPy ClassIDType）成员名，raw dump 内容统一走 set_raw_data 原样替换，
# 要求 dump 字节为该类型的合法序列化数据且流数据内联（无外部 .resS 引用）
DUMP_TYPE_EXTENSIONS: dict[str, str] = {
    'texture2d': 'Texture2D',
    'mesh': 'Mesh',
    'animationclip': 'AnimationClip',
    'textasset': 'TextAsset',
}

# dump 文件允许的末级扩展名
DUMP_FILE_EXTENSIONS = {'.bytes', '.dat'}


def parse_typed_dump_name(filename: str) -> tuple[str, str] | None:
    """解析 {name}.{type}.{bytes|dat} 形式的 dump 文件名。

    Args:
        filename: 文件名字符串

    Returns:
        (资源名, 资源类型名)；文件名不符合带类型标记的 dump 命名时返回 None
    """
    stem = filename.rsplit('.', 1)[0]
    idx = stem.rfind('.')
    if idx == -1:
        return None
    asset_type = DUMP_TYPE_EXTENSIONS.get(stem[idx + 1:].lower())
    if asset_type is None:
        return None
    return stem[:idx], asset_type


def parse_asset_core(filename: str) -> str:
    """从散件资产文件名提取 core（供打包器根据资源名自动定位同名 bundle）。

    输入为散件资产（如 {name}.mesh.bytes / {name}.animationclip.dat / {name}.skel / {name}.png），
    与 bundle 命名解析（parse_filename）是两个独立的命名域。

    Args:
        filename: 散件资产文件名字符串

    Returns:
        core（资源核心名，如 ch0808_spr）；无有效内容时返回空字符串
    """
    parsed = parse_typed_dump_name(filename)
    return (parsed[0] if parsed else filename.rsplit('.', 1)[0]).strip('-_')

# -------- 预编译正则（避免 per-call 编译开销）--------
_RE_CRC = re.compile(r'\d+')  # 十进制 CRC（历史样本中存在超过 uint32 位数的值，按命名约定放行）
_RE_HASH = re.compile(r'[0-9a-fA-F]{32}')
_RE_DATE = re.compile(r'(\d{4}-\d{2}-\d{2})')
_RE_MX = re.compile(r'[-_](?:mxdependency|mxload|mxprolog)')

# core 后缀 → 搜索前缀 映射（用于 core 匹配初筛，缩小 iterdir 范围）
_CORE_SUFFIX_PREFIX: dict[str, str] = {
    '_spr': 'assets-_mx-spinecharacters-',
    '_home': 'assets-_mx-spinelobbies-',
    '_home_gl': 'assets-_mx-spinelobbies-',
}
_DEFAULT_SEARCH_PREFIX = 'assets-_mx-characters-'

# 常见 mod 类型文件名前缀
COMMON_MOD_PREFIXES: list[str] = [
    'assets-_mx-spinelobbies-',
    'assets-_mx-spinecharacters-',
    'assets-_mx-characters-',
    'assets-_mx-npcs-',
    'assets-_mx-spinebackground-',
    'prologdepengroup-assets-_mx-characters-',
    'prologdepengroup-assets-_mx-spinecharacters-'
]


def get_category_prefix(core: str) -> str:
    """根据 core 后缀返回对应的搜索前缀"""
    core_lower = core.lower()
    for suffix, prefix in _CORE_SUFFIX_PREFIX.items():
        if core_lower.endswith(suffix):
            return prefix
    return _DEFAULT_SEARCH_PREFIX


class ParsedFilename(NamedTuple):
    """
    解析后的文件名结构。

    Attributes:
        category: 资源分类 (如 spinecharacters)，可能为 None
        core:     核心名称 (如 ch0808_spr)，必须有值
        res_type: 资源类型 (如 textassets)，可能为 None
        date:     日期字符串 (YYYY-MM-DD)
        prefix:   用于搜索同组文件的前缀
        suffix:   文件名最后一段：旧命名是十进制 CRC32，Unity 6 命名是 catalog hash
    """
    category: str | None
    core: str
    res_type: str | None
    date: str
    prefix: str
    suffix: str = ""

    @property
    def crc(self) -> str:
        """旧命名的十进制 CRC32；新命名或无法解析时为空字符串。"""
        return self.suffix if _RE_CRC.fullmatch(self.suffix) else ""

    @property
    def hash(self) -> str:
        """Unity 6 命名的 32 位 catalog hash；旧命名为空字符串。"""
        return self.suffix if _RE_HASH.fullmatch(self.suffix) else ""


def parse_filename(filename: str) -> ParsedFilename:
    """
    解析文件名，提取各个组成部分。

    Args:
        filename: 文件名字符串

    Returns:
        ParsedFilename: 包含所有解析字段的命名元组
    """
    # 1. 提取文件名尾部标识（从右向左切片）
    # 旧命名是十进制 CRC，Unity 6 命名是 32 位 catalog hash
    suffix = ""
    stem = filename.rsplit('.', 1)[0]
    crc_idx = stem.rfind('_')
    if crc_idx != -1:
        candidate = stem[crc_idx + 1:]
        if _RE_CRC.fullmatch(candidate) or _RE_HASH.fullmatch(candidate):
            suffix = candidate

    # 2. 定位 Date 中轴
    match_date = _RE_DATE.search(filename)
    if not match_date:
        # 无日期情况（如 .skel / .png 散件素材）
        core_part = stem
        for p in PRELOAD_PREFIX:
            if core_part.startswith(p):
                core_part = core_part[len(p):]
                break
        for p in FIXED_PREFIX:
            if core_part.startswith(p):
                core_part = core_part[len(p):]
                break
        core = core_part.strip('-_')
        category = None
        if '-' in core:
            category, core = core.split('-', 1)
        return ParsedFilename(category=category, core=core, res_type=None, date="", prefix="", suffix=suffix)

    date = match_date.group(1)
    date_start = match_date.start()
    date_end = date_start + 10  # YYYY-MM-DD 固定长 10

    before_date = filename[:date_start]
    after_date = filename[date_end:]

    # 3. 基于“中轴两翼”判定 res_type 与 prefix
    res_type = None
    prefix = before_date

    # 3.1 检查左邻居：JP 格式 (res_type 在 date 之前，如 -textures-2024-...)
    left_token = before_date.rstrip('-_').rsplit('-', 1)[-1].lower()
    if left_token in RESOURCE_TYPES_TEXT:
        res_type = left_token
        before_clean = before_date.removesuffix('-')
        prefix = before_clean.removesuffix(f"-{res_type}") + '-'

    # 3.2 检查右邻居：Modern 格式 (res_type 在 date 之后，如 _002_)
    elif len(after_date) >= 5 and after_date[0] == '_' and after_date[4] == '_':
        right_token = after_date[1:4]
        if right_token.isdigit():
            res_type = right_token

    # 4. 提取 Core 与 Category
    # 截掉 mx 依赖标记
    match_mx = _RE_MX.search(prefix)
    if match_mx:
        core_part = prefix[:match_mx.start()]
    else:
        core_part = prefix.rstrip('-_')

    # 双重前缀需分两轮独立剥离
    # 第一轮：剥离 Preload 前缀 (prologdepengroup-)
    for p in PRELOAD_PREFIX:
        if core_part.startswith(p):
            core_part = core_part[len(p):]
            break
    # 第二轮：剥离 Fixed 前缀 (assets-_mx-)
    for p in FIXED_PREFIX:
        if core_part.startswith(p):
            core_part = core_part[len(p):]
            break

    core = core_part.strip('-_')
    category = None
    if '-' in core:
        category, core = core.split('-', 1)

    return ParsedFilename(
        category=category,
        core=core,
        res_type=res_type,
        date=date,
        prefix=prefix,
        suffix=suffix,
    )


def format_char_label(core: str, char_name: str | None, template: str = "{char_name} ({core})") -> str:
    """角色展示名：有角色名时按模板渲染，否则返回 core

    Args:
        core:     解析后的 core 值
        char_name: 角色名，查不到时为 None
        template: 有角色名时的格式模板，可用 {char_name} 与 {core} 占位符

    Returns:
        用于展示或命名的标签文本
    """
    return template.format(char_name=char_name, core=core) if char_name else core


# -------- 角色ID映射 --------

# core 值中需要剥离的已知后缀
_CORE_SUFFIXES = (
    "_spr",
    "_home",
    "_home_gl",
    "_original"
    )


class CharacterInternalIDMap:
    """角色ID映射表，从 CSV 加载 core → 角色名称的映射

    索引列与可用字段根据实际 CSV 表头自动生成。
    """

    # 默认索引列与名称字段（CSV 未加载时的回退值）
    DEFAULT_INDEX_COLUMN = "file_id"
    DEFAULT_NAME_FIELD = "full_en"
    # 学生数据 CSV 语言后缀：kivo（基沃托斯语/官中风格）, jp, kr, en, tw, cn
    NAME_FIELDS = [
        "full_kivo", "full_jp", "full_kr", "full_en", "full_tw", "full_cn", 
    ]

    def __init__(self):
        self._map: dict[str, dict[str, str]] = {}
        self.index_column: str = self.DEFAULT_INDEX_COLUMN  # 实际使用的索引列
        self.columns: list[str] = []  # CSV 全部列（含索引列），用于索引列选择
        self.fields: list[str] = list(self.NAME_FIELDS)  # 除索引列外的可用名称字段

    def load(self, csv_path: Path, index_column: str | None = None) -> bool:
        """从 CSV 文件加载映射表，返回是否成功

        Args:
            csv_path: CSV 文件路径
            index_column: 用作查找键的列名；为 None 或不在表头中时按 默认列 → 首列 回退
        """
        self._map.clear()
        if not csv_path.exists():
            return False
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                columns = [c for c in (reader.fieldnames or []) if c]
                if not columns:
                    return False
                self.index_column = (
                    index_column if index_column in columns
                    else self.DEFAULT_INDEX_COLUMN if self.DEFAULT_INDEX_COLUMN in columns
                    else columns[0]
                )
                self.columns = columns
                self.fields = [c for c in columns if c != self.index_column]
                for row in reader:
                    file_id = (row.get(self.index_column) or "").strip()
                    if not file_id:
                        continue
                    self._map[file_id.lower()] = {c: row.get(c, "") for c in self.fields}
            return True
        except Exception as e:
            print(f"Failed to load BACII: {e}")
            return False

    @property
    def loaded(self) -> bool:
        """映射表是否已加载"""
        return bool(self._map)

    def lookup(self, core: str, field: str | None = None) -> str | None:
        """根据 core 值查找角色名称

        Args:
            core: 解析后的 core 值（如 ch0808_spr）
            field: 映射字段名（如 full_en, name_cn 等）；为 None 时使用默认字段

        Returns:
            角色名称，未找到则返回 None
        """
        if field is None:
            field = self.DEFAULT_NAME_FIELD
        core_lower = core.lower()
        # 先尝试原值匹配
        entry = self._map.get(core_lower)
        # 未找到则尝试剥离后缀
        if entry is None:
            for suffix in _CORE_SUFFIXES:
                if core_lower.endswith(suffix):
                    entry = self._map.get(core_lower.removesuffix(suffix))
                    break
        if entry is None:
            return None
        name = entry.get(field, "")
        # 指定字段缺失（如旧配置残留已废弃的字段名）时回退到默认字段
        if not name and field != self.DEFAULT_NAME_FIELD:
            name = entry.get(self.DEFAULT_NAME_FIELD, "")
        return name if name else None
