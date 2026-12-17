# cli/__main__.py - CLI 模块入口点
# nuitka-project: --user-package-configuration-file={MAIN_DIRECTORY}/../../../nuitka-package.config.yml

try:
    from . import main
except ImportError:
    import ba_modding_toolkit.cli.main as main

if __name__ == "__main__":
    main.main()