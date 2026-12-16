import shutil
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from ba_modding_toolkit.cli.handlers import handle_install, setup_cli_logger
from ba_modding_toolkit.cli.taps import InstallTap

if TYPE_CHECKING:
    from conftest import UpdateCase


class TestInstallCommand:
    def test_install_from_zip(self, update_case: "UpdateCase", tmp_path: Path):
        """压缩包输入的 mod 应可被解包、分析并安装到游戏目录"""
        game_dir = tmp_path / "game"
        game_dir.mkdir()
        output_dir = tmp_path / "output"
        for path in update_case.new_paths:
            shutil.copy2(path, game_dir / path.name)

        zip_path = tmp_path / "mod.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            for path in update_case.old_paths:
                zf.write(path, arcname=path.name)

        before = {p.name: p.read_bytes() for p in game_dir.glob("*.bundle")}
        args = InstallTap().parse_args([
            str(zip_path),
            "--resource-dir", str(game_dir),
            "--output-dir", str(output_dir),
            "--yes",
            "--no-crc",
            "--no-backup",
            "--compression", "none",
        ])

        handle_install(args, setup_cli_logger())

        after = {p.name: p.read_bytes() for p in game_dir.glob("*.bundle")}
        assert after != before, "安装后游戏目录内的目标 bundle 应被更新"
