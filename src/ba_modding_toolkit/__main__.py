# __main__.py
# nuitka-project: --user-package-configuration-file={MAIN_DIRECTORY}/../../nuitka-package.config.yml

try:
    from . import gui
    print("from . import gui")
except ImportError:
    import ba_modding_toolkit.gui as gui
    print("import ba_modding_toolkit.gui as gui")

if __name__ == "__main__":
    gui.main()
