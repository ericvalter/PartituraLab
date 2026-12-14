from __future__ import annotations

from pathlib import Path

from .base import FractionCallback, OmrEngine


class AudiverisEngine(OmrEngine):
    """Audiveris: motor clássico e maduro (Java), com instalador para Windows.

    https://github.com/Audiveris/audiveris — lê PDF direto e exporta .mxl.
    Rodado em modo lote: ``Audiveris -batch -export -output <pasta> -- <arquivo>``.
    """

    name = "audiveris"
    env_var = "PARTITURALAB_AUDIVERIS"
    default_commands = (
        "audiveris",
        "Audiveris",
        r"C:\Program Files\Audiveris\Audiveris.exe",
        "/opt/audiveris/bin/Audiveris",
    )
    reads_pdf = True

    def _run(self, exe: str, source: Path, workdir: Path, timeout: int, progress: FractionCallback) -> Path:
        self._call([exe, "-batch", "-export", "-output", str(workdir), "--", str(source)], timeout)
        return self._find_output(workdir, source.stem)
