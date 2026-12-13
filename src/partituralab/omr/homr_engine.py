from __future__ import annotations

import shutil
from pathlib import Path

from .base import OmrEngine


class HomrEngine(OmrEngine):
    """homr: rede neural (transformer) treinada em partituras impressas e fotos.

    https://github.com/liebharc/homr — instalado via ``pip install homr``.
    Escreve o MusicXML ao lado da imagem, por isso copiamos a imagem para a
    pasta de trabalho antes.
    """

    name = "homr"
    env_var = "PARTITURALAB_HOMR"
    default_commands = ("homr",)

    def _run(self, exe: str, source: Path, workdir: Path, timeout: int) -> Path:
        image = workdir / source.name
        if image.resolve() != source.resolve():
            shutil.copy2(source, image)
        self._call([exe, str(image)], timeout, cwd=workdir)
        return self._find_output(workdir, image.stem)
