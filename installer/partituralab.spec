# Empacotamento do PartituraLab para Windows (PyInstaller, modo pasta).
# Gera dist/PartituraLab/ com três executáveis que dividem as mesmas bibliotecas:
#   PartituraLab.exe        o app (janela, sem console)
#   partituralab-cli.exe    a linha de comando (não pode ser "partituralab.exe": o Windows
#                           não distingue maiúsculas e ele sobrescreveria o PartituraLab.exe)
#   partituralab-homr.exe   o motor de OMR, chamado pelo app
# Os modelos do homr e do RapidOCR precisam estar baixados antes (`homr --init`):
# eles ficam dentro dos pacotes e entram aqui como dados.
# Uso: pyinstaller installer/partituralab.spec --noconfirm
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

datas, binaries, hiddenimports = [], [], []
for package in ("homr", "rapidocr", "verovio"):
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hiddenimports += h
# music21: dados sem o corpus (centenas de MB de partituras de exemplo que o app não usa).
datas += collect_data_files("music21", excludes=["corpus/**"])
hiddenimports += collect_submodules("music21", filter=lambda name: ".corpus" not in name and ".test" not in name)
hiddenimports += collect_submodules("partituralab")

excludes = ["tkinter", "matplotlib", "IPython", "jupyter", "pytest", "torch", "PySide6.QtWebEngineCore"]


def analysis(script):
    return Analysis(
        [script],
        pathex=["../src"],
        binaries=binaries,
        datas=datas,
        hiddenimports=hiddenimports,
        excludes=excludes,
        noarchive=False,
    )


app_a = analysis("launcher_app.py")
cli_a = analysis("launcher_cli.py")
homr_a = analysis("launcher_homr.py")


def exe(a, name, console):
    return EXE(
        PYZ(a.pure),
        a.scripts,
        [],
        exclude_binaries=True,
        name=name,
        console=console,
        upx=False,
    )


app_exe = exe(app_a, "PartituraLab", console=False)
cli_exe = exe(cli_a, "partituralab-cli", console=True)
homr_exe = exe(homr_a, "partituralab-homr", console=True)

coll = COLLECT(
    app_exe, app_a.binaries, app_a.datas,
    cli_exe, cli_a.binaries, cli_a.datas,
    homr_exe, homr_a.binaries, homr_a.datas,
    upx=False,
    name="PartituraLab",
)
