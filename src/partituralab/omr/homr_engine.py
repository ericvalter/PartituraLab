from __future__ import annotations

import re
import shutil
from pathlib import Path

from .base import FractionCallback, OmrEngine

# Quanto de uma página já foi feito em cada ponto do log do homr. Medido com homr 1.0 na CPU:
# achar as pautas leva ~1/4 a 1/3 do tempo (hino 392: 4,7 s de 17,7 s); ler cada pauta com o
# transformer, quase todo o resto (~1,2 s por pauta).
_FRAGMENTS_FOUND = 0.22
_STAFFS_FOUND = 0.28
_STAFFS_READ = 0.95
_STAFF_GROUPS = re.compile(r"Found \d+ connected staffs.*?\[([\d,\s]*)\]")
_READING_STAFF = re.compile(r"Running TrOmr inference on staff image (\d+)")


class HomrProgress:
    """Traduz as linhas que o homr escreve numa fração da página (0 a 1)."""

    def __init__(self, report: FractionCallback):
        self.report = report
        self.done = 0.0
        self.staffs = 0

    def __call__(self, line: str) -> None:
        if line.startswith("Processing "):
            self._advance(0.02)
        elif "staff line fragments" in line:
            self._advance(_FRAGMENTS_FOUND)
        elif match := _STAFF_GROUPS.search(line):
            self.staffs = sum(int(n) for n in re.findall(r"\d+", match.group(1)))
            self._advance(_STAFFS_FOUND)
        elif (match := _READING_STAFF.search(line)) and self.staffs:
            started = min(int(match.group(1)), self.staffs)
            self._advance(_STAFFS_FOUND + (_STAFFS_READ - _STAFFS_FOUND) * started / self.staffs)
        elif line.startswith("Writing XML"):
            self._advance(_STAFFS_READ)

    def _advance(self, fraction: float) -> None:
        if fraction > self.done:  # nunca volta para trás
            self.done = fraction
            self.report(fraction)


class HomrEngine(OmrEngine):
    """homr: rede neural (transformer) treinada em partituras impressas e fotos.

    https://github.com/liebharc/homr — instalado via ``pip install homr``.
    Escreve o MusicXML ao lado da imagem, por isso copiamos a imagem para a
    pasta de trabalho antes. O andamento vem do log do homr (``HomrProgress``).
    """

    name = "homr"
    env_var = "PARTITURALAB_HOMR"
    default_commands = ("homr",)

    def _run(
        self, exe: str, source: Path, workdir: Path, timeout: int, progress: FractionCallback
    ) -> Path:
        image = workdir / source.name
        if image.resolve() != source.resolve():
            shutil.copy2(source, image)
        # --cache guarda a saída da rede de segmentação: page_layout a reaproveita para as cifras.
        self._call([exe, "--cache", str(image)], timeout, cwd=workdir, on_line=HomrProgress(progress))
        progress(1.0)
        return self._find_output(workdir, image.stem)
