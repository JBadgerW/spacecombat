# PyInstaller build recipe. Run from the repository root:
#     pyinstaller packaging/spacecombat.spec
# Windows and Linux get one self-contained executable in dist/.
# macOS gets dist/SpaceCombat.app.
import os
import sys

ROOT = os.path.dirname(SPECPATH)      # the repository root

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    excludes=["tkinter", "pytest"],
)
pyz = PYZ(a.pure)

if sys.platform == "darwin":
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True,
              name="spacecombat", console=False)
    coll = COLLECT(exe, a.binaries, a.datas, name="spacecombat")
    app = BUNDLE(coll, name="SpaceCombat.app",
                 bundle_identifier="io.github.jbadgerw.spacecombat")
else:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [],
              name="spacecombat", console=False, upx=False)
