import zipfile
from pathlib import Path

from ba_modding_toolkit.core.archive import (
    DEFAULT_ZIP_NAME_TEMPLATE,
    ZipNameContext,
    build_zip_name,
    expand_mod_inputs,
    extract_bundles,
    inspect_zip,
    pack_zip,
)

# 可被 parse_filename 解析的 bundle 命名（核心名分别为 0808_spr / 0808_home）
SPR_BUNDLE_A = "assets-_mx-spinecharacters-0808_spr-2024-11-18_002_1234567890.bundle"
SPR_BUNDLE_B = "assets-_mx-spinecharacters-0808_spr-2024-11-18_003_1234567890.bundle"
HOME_BUNDLE = "assets-_mx-spinelobbies-0808_home-2024-11-18_002_1234567890.bundle"
UNPARSEABLE_BUNDLE = "custom_mod.bundle"


def make_zip(zip_path: Path, members: dict[str, bytes]) -> Path:
    """用给定成员名与内容构造 zip"""
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return zip_path


class TestInspectZip:
    def test_splits_bundles_and_others(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {
            SPR_BUNDLE_A: b"a",
            "ba-mod.json": b"{}",
        })

        summary = inspect_zip(zip_path)

        assert summary.path == zip_path
        assert summary.bundles == [SPR_BUNDLE_A]
        assert summary.others == ["ba-mod.json"]

    def test_nested_member_counts_as_bundle(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {f"inner/{SPR_BUNDLE_A}": b"a"})

        summary = inspect_zip(zip_path)

        assert summary.bundles == [f"inner/{SPR_BUNDLE_A}"]

    def test_parses_core_and_category(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {SPR_BUNDLE_A: b"a", SPR_BUNDLE_B: b"b"})

        summary = inspect_zip(zip_path)

        assert summary.core == "0808_spr"
        assert summary.category == "spinecharacters"
        assert summary.cores == {"0808_spr"}

    def test_multiple_cores(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {SPR_BUNDLE_A: b"a", HOME_BUNDLE: b"b"})

        assert inspect_zip(zip_path).cores == {"0808_spr", "0808_home"}

    def test_unparseable_bundle_ignored_for_core(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {UNPARSEABLE_BUNDLE: b"a"})

        summary = inspect_zip(zip_path)

        assert summary.bundles == [UNPARSEABLE_BUNDLE]
        assert summary.core is None
        assert summary.cores == set()

    def test_does_not_extract(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {SPR_BUNDLE_A: b"a"})

        inspect_zip(zip_path)

        assert not (tmp_path / SPR_BUNDLE_A).exists()

    def test_corrupt_zip_returns_invalid(self, tmp_path):
        bad = tmp_path / "broken.zip"
        bad.write_bytes(b"not a zip file")

        summary = inspect_zip(bad)

        assert summary.valid is False
        assert summary.bundles == []
        assert summary.core is None


class TestExtractBundles:
    def test_extracts_bundles_only(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {
            SPR_BUNDLE_A: b"content-a",
            "ba-mod.json": b"{}",
        })

        paths = extract_bundles(zip_path, tmp_path / "out")

        assert [p.name for p in paths] == [SPR_BUNDLE_A]
        assert paths[0].read_bytes() == b"content-a"
        assert not (tmp_path / "out" / "ba-mod.json").exists()

    def test_keeps_relative_structure(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {f"inner/{SPR_BUNDLE_A}": b"a"})

        paths = extract_bundles(zip_path, tmp_path / "out")

        assert paths == [tmp_path / "out" / "inner" / SPR_BUNDLE_A]

    def test_skips_unsafe_member(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {"../escaped.bundle": b"a", SPR_BUNDLE_A: b"b"})
        logs: list[str] = []

        paths = extract_bundles(zip_path, tmp_path / "out", logs.append)

        assert [p.name for p in paths] == [SPR_BUNDLE_A]
        assert not (tmp_path / "escaped.bundle").exists()
        assert logs  # 跳过了不安全成员，应有日志

    def test_empty_zip(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {})

        assert extract_bundles(zip_path, tmp_path / "out") == []

    def test_corrupt_zip_returns_empty(self, tmp_path):
        bad = tmp_path / "broken.zip"
        bad.write_bytes(b"not a zip file")
        logs: list[str] = []

        assert extract_bundles(bad, tmp_path / "out", logs.append) == []
        assert logs


class TestPackZip:
    def test_flat_arcnames(self, tmp_path):
        src = tmp_path / "nested"
        src.mkdir()
        file = src / SPR_BUNDLE_A
        file.write_bytes(b"content")
        zip_path = tmp_path / "out" / "mod.zip"

        result = pack_zip([file], zip_path)

        assert result == zip_path
        with zipfile.ZipFile(zip_path) as zf:
            assert zf.namelist() == [SPR_BUNDLE_A]
            assert zf.read(SPR_BUNDLE_A) == b"content"


class TestBuildZipName:
    def test_default_template_full(self):
        ctx = ZipNameContext(
            core="0808_spr",
            category="spinecharacters",
            char_name="Agent-0808",
            platform="windows",
            server="global",
        )

        name = build_zip_name(DEFAULT_ZIP_NAME_TEMPLATE, ctx)

        assert name == "Agent-0808(0808_spr)_spinecharacters_windows_global.zip"

    def test_missing_segments_omitted(self):
        ctx = ZipNameContext(core="0808_spr", category="spinecharacters")

        name = build_zip_name(DEFAULT_ZIP_NAME_TEMPLATE, ctx)

        assert name == "0808_spr_spinecharacters.zip"

    def test_core_only(self):
        assert build_zip_name(DEFAULT_ZIP_NAME_TEMPLATE, ZipNameContext(core="0808_spr")) == "0808_spr.zip"

    def test_display_name_placeholder(self):
        with_name = ZipNameContext(core="0808_spr", char_name="Agent-0808", platform="windows")
        without_name = ZipNameContext(core="0808_spr", platform="windows")

        assert build_zip_name("{display_name}_{platform}", with_name) == "Agent-0808(0808_spr)_windows.zip"
        assert build_zip_name("{display_name}_{platform}", without_name) == "0808_spr_windows.zip"

    def test_illegal_chars_cleaned(self):
        ctx = ZipNameContext(core="0808_spr", char_name='A/B:C*?"<>|')

        name = build_zip_name("{char_name}_{core}", ctx)

        assert name == "A_B_C_0808_spr.zip"

    def test_unknown_placeholder_renders_empty(self):
        ctx = ZipNameContext(core="0808_spr")

        assert build_zip_name("{core}_{unknown}", ctx) == "0808_spr.zip"

    def test_invalid_template_falls_back_to_default(self):
        ctx = ZipNameContext(core="0808_spr")

        assert build_zip_name("{core", ctx) == "0808_spr.zip"

    def test_reserved_name_avoided(self):
        ctx = ZipNameContext(core="CON")

        assert build_zip_name("{core}", ctx) == "_CON.zip"

    def test_length_limited(self):
        ctx = ZipNameContext(core="0808_spr", char_name="八" * 300)

        name = build_zip_name(DEFAULT_ZIP_NAME_TEMPLATE, ctx)

        assert len(name) <= 255
        assert name.endswith(".zip")


class TestExpandModInputs:
    def test_loose_files_unchanged(self, tmp_path):
        loose = [tmp_path / SPR_BUNDLE_A, tmp_path / SPR_BUNDLE_B]
        for path in loose:
            path.write_bytes(b"x")

        assert expand_mod_inputs(loose, tmp_path / "root") == loose

    def test_single_zip_expanded(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {SPR_BUNDLE_A: b"a", SPR_BUNDLE_B: b"b"})

        expanded = expand_mod_inputs([zip_path], tmp_path / "root")

        assert sorted(p.name for p in expanded) == sorted([SPR_BUNDLE_A, SPR_BUNDLE_B])
        assert all(p.is_file() for p in expanded)
        # 单 zip 展开到以 zip 名命名的子目录
        assert all(p.parent == tmp_path / "root" / "mod" for p in expanded)

    def test_mixed_zip_and_loose(self, tmp_path):
        loose = tmp_path / HOME_BUNDLE
        loose.write_bytes(b"x")
        zip_path = make_zip(tmp_path / "mod.zip", {SPR_BUNDLE_A: b"a"})

        expanded = expand_mod_inputs([zip_path, loose], tmp_path / "root")

        assert sorted(p.name for p in expanded) == sorted([SPR_BUNDLE_A, HOME_BUNDLE])

    def test_multiple_zips_do_not_overwrite(self, tmp_path):
        first = make_zip(tmp_path / "first.zip", {SPR_BUNDLE_A: b"first"})
        second = make_zip(tmp_path / "second.zip", {SPR_BUNDLE_A: b"second"})

        expanded = expand_mod_inputs([first, second], tmp_path / "root")

        assert len(expanded) == 2
        assert {p.read_bytes() for p in expanded} == {b"first", b"second"}

    def test_zip_without_bundles_skipped(self, tmp_path):
        loose = tmp_path / SPR_BUNDLE_A
        loose.write_bytes(b"x")
        zip_path = make_zip(tmp_path / "empty.zip", {"ba-mod.json": b"{}"})

        assert expand_mod_inputs([zip_path, loose], tmp_path / "root") == [loose]

    def test_corrupt_zip_skipped_with_loose(self, tmp_path):
        loose = tmp_path / SPR_BUNDLE_A
        loose.write_bytes(b"x")
        bad = tmp_path / "broken.zip"
        bad.write_bytes(b"not a zip file")
        logs: list[str] = []

        expanded = expand_mod_inputs([bad, loose], tmp_path / "root", logs.append)

        assert expanded == [loose]
        assert any("broken.zip" in line for line in logs)

    def test_real_bundle_zip(self, update_case, tmp_path):
        """真实 mod bundle 打成 zip 后展开，应得到同名且内容一致的文件"""
        zip_path = pack_zip(update_case.old_paths, tmp_path / "mod.zip")
        originals = {p.name: p.read_bytes() for p in update_case.old_paths}

        summary = inspect_zip(zip_path)
        expanded = expand_mod_inputs([zip_path], tmp_path / "root")

        assert summary.core
        assert {p.name: p.read_bytes() for p in expanded} == originals
