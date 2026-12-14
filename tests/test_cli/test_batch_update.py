import shutil
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from ba_modding_toolkit.cli.handlers import handle_batch_update, setup_cli_logger
from ba_modding_toolkit.cli.taps import BatchUpdateTap

if TYPE_CHECKING:
    from conftest import UpdateCase


class TestBatchUpdateCommand:
    def test_batch_update_from_zip(self, update_case: "UpdateCase", tmp_path: Path):
        """输入目录中只有压缩包时，应解包后照常批量更新"""
        input_dir = tmp_path / "mods"
        input_dir.mkdir()
        game_dir = tmp_path / "game"
        game_dir.mkdir()
        output_dir = tmp_path / "output"
        for path in update_case.new_paths:
            shutil.copy2(path, game_dir / path.name)

        with zipfile.ZipFile(input_dir / "mod.zip", "w") as zf:
            for path in update_case.old_paths:
                zf.write(path, arcname=path.name)

        args = BatchUpdateTap().parse_args([
            str(input_dir),
            "--resource-dir", str(game_dir),
            "--output-dir", str(output_dir),
            "--no-crc",
            "--compression", "none",
        ])

        handle_batch_update(args, setup_cli_logger())

        assert len(list(output_dir.glob("*.bundle"))) == len(update_case.new_paths)

    def test_batch_update_mixed_zip_and_loose(self, update_case: "UpdateCase", tmp_path: Path):
        """压缩包与散装 bundle 混放同一目录时，两者都应被处理"""
        input_dir = tmp_path / "mods"
        input_dir.mkdir()
        game_dir = tmp_path / "game"
        game_dir.mkdir()
        output_dir = tmp_path / "output"
        for path in update_case.new_paths:
            shutil.copy2(path, game_dir / path.name)

        with zipfile.ZipFile(input_dir / "mod.zip", "w") as zf:
            zf.write(update_case.old_paths[0], arcname=update_case.old_paths[0].name)
        for path in update_case.old_paths[1:]:
            shutil.copy2(path, input_dir / path.name)

        args = BatchUpdateTap().parse_args([
            str(input_dir),
            "--resource-dir", str(game_dir),
            "--output-dir", str(output_dir),
            "--no-crc",
            "--compression", "none",
        ])

        handle_batch_update(args, setup_cli_logger())

        assert len(list(output_dir.glob("*.bundle"))) == len(update_case.new_paths)

    def test_batch_update_zip_without_bundles(self, tmp_path: Path):
        """目录里只有不含 bundle 的压缩包时，应报错退出且不产出文件"""
        input_dir = tmp_path / "mods"
        input_dir.mkdir()
        game_dir = tmp_path / "game"
        game_dir.mkdir()
        output_dir = tmp_path / "output"

        with zipfile.ZipFile(input_dir / "empty.zip", "w") as zf:
            zf.writestr("ba-mod.json", b"{}")

        args = BatchUpdateTap().parse_args([
            str(input_dir),
            "--resource-dir", str(game_dir),
            "--output-dir", str(output_dir),
            "--no-crc",
        ])

        handle_batch_update(args, setup_cli_logger())

        assert not list(output_dir.glob("*.bundle"))
