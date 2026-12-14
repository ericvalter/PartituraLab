"""Ponto de entrada do PartituraLab.exe (janela) no pacote do PyInstaller.

Sem console, o Windows deixa ``sys.stdout``/``sys.stderr`` vazios (``None``): avisos e
erros vão para %LOCALAPPDATA%\\PartituraLab\\app.log, que ajuda a entender um problema.
"""

import faulthandler
import os
import sys
from pathlib import Path

if sys.stdout is None or sys.stderr is None:
    log_dir = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PartituraLab"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "app.log", "w", encoding="utf-8", buffering=1)  # noqa: SIM115
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log
    faulthandler.enable(log)

from partituralab.app.main_window import main  # noqa: E402

raise SystemExit(main())
