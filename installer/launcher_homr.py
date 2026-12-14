"""Ponto de entrada do partituralab-homr.exe: o homr empacotado junto com o app.

O app chama o homr como programa separado (``OmrEngine._call``); no Windows instalado
não há ``homr.exe`` do pip, então este executável faz o papel dele.
"""

from homr.main import main

raise SystemExit(main())
