import zipfile
from pathlib import Path

from ba_modding_toolkit.gui.utils import ZipInputCache

BUNDLE_A = "assets-_mx-spinecharacters-ch0808_spr-2024-11-18_002_1234567890.bundle"
BUNDLE_B = "assets-_mx-spinecharacters-ch0808_spr-2024-11-18_003_9876543210.bundle"


def make_zip(zip_path: Path, members: dict[str, bytes]) -> Path:
    """用给定成员名与内容构造 zip"""
    with zipfile.ZipFile(zip_path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return zip_path


class TestZipInputCache:
    def test_loose_paths_passthrough(self, tmp_path):
        cache = ZipInputCache()
        loose = [tmp_path / BUNDLE_A, tmp_path / BUNDLE_B]

        assert cache.expand(loose) == loose
        assert cache.source_name(loose[0]) is None

    def test_expands_zip(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {BUNDLE_A: b"a", BUNDLE_B: b"b"})
        cache = ZipInputCache()

        expanded = cache.expand([zip_path])

        assert sorted(p.name for p in expanded) == sorted([BUNDLE_A, BUNDLE_B])
        assert all(p.is_file() for p in expanded)
        assert cache.source_name(expanded[0]) == "mod.zip"

    def test_mixed_zip_and_loose(self, tmp_path):
        loose = tmp_path / BUNDLE_B
        loose.write_bytes(b"x")
        zip_path = make_zip(tmp_path / "mod.zip", {BUNDLE_A: b"a"})
        cache = ZipInputCache()

        expanded = cache.expand([zip_path, loose])

        assert sorted(p.name for p in expanded) == sorted([BUNDLE_A, BUNDLE_B])
        assert cache.source_name(loose) is None

    def test_zip_without_bundles_skipped(self, tmp_path):
        zip_path = make_zip(tmp_path / "empty.zip", {"ba-mod.json": b"{}"})
        logs: list[str] = []
        cache = ZipInputCache(logs.append)

        assert cache.expand([zip_path]) == []
        assert logs  # 至少记一行「没有 bundle」

    def test_corrupt_zip_skipped_with_loose(self, tmp_path):
        loose = tmp_path / BUNDLE_B
        loose.write_bytes(b"x")
        bad = tmp_path / "broken.zip"
        bad.write_bytes(b"not a zip file")
        logs: list[str] = []
        cache = ZipInputCache(logs.append)

        assert cache.expand([bad, loose]) == [loose]
        assert any("broken.zip" in line for line in logs)

    def test_multiple_zips_do_not_overwrite(self, tmp_path):
        first = make_zip(tmp_path / "first.zip", {BUNDLE_A: b"first"})
        second = make_zip(tmp_path / "second.zip", {BUNDLE_A: b"second"})
        cache = ZipInputCache()

        expanded = cache.expand([first, second])

        assert len(expanded) == 2
        assert {p.read_bytes() for p in expanded} == {b"first", b"second"}
        assert {cache.source_name(p) for p in expanded} == {"first.zip", "second.zip"}

    def test_uppercase_suffix_treated_as_zip(self, tmp_path):
        zip_path = make_zip(tmp_path / "MOD.ZIP", {BUNDLE_A: b"a"})
        cache = ZipInputCache()

        expanded = cache.expand([zip_path])

        assert [p.name for p in expanded] == [BUNDLE_A]

    def test_cleanup_removes_temp_files(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {BUNDLE_A: b"a"})
        cache = ZipInputCache()
        expanded = cache.expand([zip_path])
        extract_dir = expanded[0].parent

        cache.cleanup()

        assert not extract_dir.exists()
        assert cache.source_name(expanded[0]) is None

    def test_cleanup_without_zip_is_safe(self):
        ZipInputCache().cleanup()

    def test_expand_again_after_cleanup_recreates_cache(self, tmp_path):
        zip_path = make_zip(tmp_path / "mod.zip", {BUNDLE_A: b"a"})
        cache = ZipInputCache()
        cache.expand([zip_path])
        cache.cleanup()

        expanded = cache.expand([zip_path])

        assert expanded[0].is_file()
        assert cache.source_name(expanded[0]) == "mod.zip"
