from pathlib import Path
from typing import TYPE_CHECKING
import zipfile

from ba_modding_toolkit.bundle import Bundle
from ba_modding_toolkit.cli.taps import UpdateTap
from ba_modding_toolkit.cli.handlers import handle_update, setup_cli_logger
from ba_modding_toolkit.naming import parse_filename

if TYPE_CHECKING:
    from conftest import UpdateCase

# 案例数据缺失时 conftest 参数化为空参数集，测试自动跳过
class TestUpdateCommand:
    def test_update_basic(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """测试基本的 update 功能"""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        # 构建多文件参数
        old_args = [str(p) for p in update_case.old_paths]
        target_args = ["--target"] + [str(p) for p in update_case.new_paths]

        args = UpdateTap().parse_args(
            old_args + target_args + [
                "--output-dir", str(output_dir),
                "--no-crc",
                "--compression", "none",
                "--save-all",
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        output_files = list(output_dir.glob("*.bundle"))
        assert len(output_files) == len(update_case.new_paths)

        for output_file in output_files:
            bundle = Bundle.load(output_file)
            assert not bundle.is_empty(), f"Failed to load output bundle: {output_file}"

    def test_update_with_asset_types(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """测试指定资源类型的 update"""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        # 构建多文件参数
        old_args = [str(p) for p in update_case.old_paths]
        target_args = ["--target"] + [str(p) for p in update_case.new_paths]

        args = UpdateTap().parse_args(
            old_args + target_args + [
                "--output-dir", str(output_dir),
                "--asset-types", "Texture2D", "TextAsset",
                "--no-crc",
                "--compression", "none",
                "--save-all",
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        output_files = list(output_dir.glob("*.bundle"))
        assert len(output_files) == len(update_case.new_paths)

    def test_update_output_content(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """测试 update 后的输出内容可以被加载"""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        # 构建多文件参数
        old_args = [str(p) for p in update_case.old_paths]
        target_args = ["--target"] + [str(p) for p in update_case.new_paths]

        args = UpdateTap().parse_args(
            old_args + target_args + [
                "--output-dir", str(output_dir),
                "--no-crc",
                "--compression", "none",
                "--save-all",
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        output_files = list(output_dir.glob("*.bundle"))
        assert len(output_files) == len(update_case.new_paths)

        for output_file in output_files:
            bundle = Bundle.load(output_file)
            assert not bundle.is_empty(), f"Failed to load output bundle: {output_file}"

    def test_update_metadata_consistency(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """测试 update 后元数据保持一致"""
        # 使用第一个 bundle 检查元数据
        new_original_bundle = Bundle.load(update_case.new_paths[0])
        original_platform, original_version = new_original_bundle.platform_info

        output_dir = tmp_path / "output"
        output_dir.mkdir()

        # 构建多文件参数
        old_args = [str(p) for p in update_case.old_paths]
        target_args = ["--target"] + [str(p) for p in update_case.new_paths]

        args = UpdateTap().parse_args(
            old_args + target_args + [
                "--output-dir", str(output_dir),
                "--no-crc",
                "--compression", "none",
                "--save-all",
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        output_files = list(output_dir.glob("*.bundle"))
        assert len(output_files) == len(update_case.new_paths)

        for output_file in output_files:
            bundle = Bundle.load(output_file)
            assert not bundle.is_empty(), f"Failed to load output bundle: {output_file}"
            updated_platform, updated_version = bundle.platform_info
            assert updated_platform == original_platform
            assert updated_version == original_version

    def test_update_with_resource_dir(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """测试使用 --resource-dir 自动搜索目标 bundle"""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        # 构建参数：不指定 --target，使用 --resource-dir 自动搜索
        old_args = [str(p) for p in update_case.old_paths]
        resource_dir = update_case.new_paths[0].parent

        args = UpdateTap().parse_args(
            old_args + [
                "--resource-dir", str(resource_dir),
                "--output-dir", str(output_dir),
                "--no-crc",
                "--compression", "none",
                "--save-all",
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        output_files = list(output_dir.glob("*.bundle"))
        assert len(output_files) == len(update_case.new_paths)

        for output_file in output_files:
            bundle = Bundle.load(output_file)
            assert not bundle.is_empty(), f"Failed to load output bundle: {output_file}"

    def test_update_from_zip_with_zip_output(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """zip 输入 + zip 输出：产物 zip 内应平铺包含全部输出 bundle"""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        mod_zip = tmp_path / "mod.zip"
        with zipfile.ZipFile(mod_zip, "w") as zf:
            for path in update_case.old_paths:
                zf.write(path, arcname=path.name)

        args = UpdateTap().parse_args(
            [str(mod_zip), "--target"] + [str(p) for p in update_case.new_paths] + [
                "--output-dir", str(output_dir),
                "--no-crc",
                "--compression", "none",
                "--save-all",
                "--zip-output",
                "--zip-name-template", "{core}_{category}",
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        assert len(list(output_dir.glob("*.bundle"))) == len(update_case.new_paths)

        zips = list(output_dir.glob("*.zip"))
        assert len(zips) == 1
        assert parse_filename(update_case.old_paths[0].name).core in zips[0].name
        with zipfile.ZipFile(zips[0]) as zf:
            assert sorted(zf.namelist()) == sorted(p.name for p in update_case.new_paths)

    def test_update_zip_output_with_bacii_name(
        self,
        update_case: "UpdateCase",
        tmp_path: Path,
    ):
        """传入 --bacii-path 时，产物 zip 名应包含查到的角色名"""
        output_dir = tmp_path / "output"
        output_dir.mkdir()

        core = parse_filename(update_case.old_paths[0].name).core
        name = "OwO"
        bacii = tmp_path / "bacii.csv"
        bacii.write_text(f"file_id,full_en\n{core},{name}\n", encoding="utf-8")

        args = UpdateTap().parse_args(
            [str(p) for p in update_case.old_paths]
            + ["--target"] + [str(p) for p in update_case.new_paths] + [
                "--output-dir", str(output_dir),
                "--no-crc",
                "--compression", "none",
                "--save-all",
                "--zip-output",
                "--zip-name-template", "{char_name}({core})",
                "--bacii-path", str(bacii),
            ]
        )

        logger = setup_cli_logger()
        handle_update(args, logger)

        zips = list(output_dir.glob("*.zip"))
        assert len(zips) == 1
        assert zips[0].name == f"{name}({core}).zip"
