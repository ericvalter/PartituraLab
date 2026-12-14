from __future__ import annotations

from pathlib import Path

from .base import FractionCallback, OmrEngine


class OemerEngine(OmrEngine):
    """oemer: OMR de ponta a ponta com redes de segmentação.

    https://github.com/BreezeWhite/oemer — ``pip install oemer``. Nos testes
    precisou de ``onnxruntime==1.20.1`` (versões novas recusam o modelo) e
    leva vários minutos por página em CPU.
    """

    name = "oemer"
    env_var = "PARTITURALAB_OEMER"
    default_commands = ("oemer",)

    def _run(self, exe: str, source: Path, workdir: Path, timeout: int, progress: FractionCallback) -> Path:
        self._call([exe, "-o", str(workdir), str(source)], timeout)
        return self._find_output(workdir, source.stem)
