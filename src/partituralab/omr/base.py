from __future__ import annotations

import os
import shutil
import subprocess
import sys
from abc import ABC, abstractmethod
from pathlib import Path


class OmrError(RuntimeError):
    pass


class OmrEngine(ABC):
    name: str = ""
    #: Variável de ambiente que permite apontar o executável manualmente.
    env_var: str = ""
    #: Nomes ou caminhos tentados quando a variável não está definida.
    default_commands: tuple[str, ...] = ()
    #: Se o motor lê PDF diretamente (senão recebe uma imagem por página).
    reads_pdf: bool = False

    def executable(self) -> str | None:
        configured = os.environ.get(self.env_var) if self.env_var else None
        # A pasta de scripts do Python atual (venv) entra na busca mesmo sem o venv ativado.
        scripts_dir = str(Path(sys.executable).parent)
        for candidate in ([configured] if configured else []) + list(self.default_commands):
            found = (
                shutil.which(candidate)
                or shutil.which(candidate, path=scripts_dir)
                or (candidate if Path(candidate).is_file() else None)
            )
            if found:
                return found
        return None

    def available(self) -> bool:
        return self.executable() is not None

    def recognize(self, source: Path, workdir: Path, timeout: int = 1800) -> Path:
        """Reconhece ``source`` e devolve o caminho do MusicXML gerado."""
        exe = self.executable()
        if exe is None:
            raise OmrError(
                f"Motor '{self.name}' não encontrado. Instale-o ou defina {self.env_var}."
            )
        workdir = Path(workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        return self._run(exe, Path(source).resolve(), workdir, timeout)

    @abstractmethod
    def _run(self, exe: str, source: Path, workdir: Path, timeout: int) -> Path: ...

    @staticmethod
    def _call(args: list[str], timeout: int, cwd: Path | None = None) -> None:
        result = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, timeout=timeout, errors="replace"
        )
        if result.returncode != 0:
            tail = (result.stderr or result.stdout).strip().splitlines()[-5:]
            raise OmrError(f"{Path(args[0]).name} falhou (código {result.returncode}): " + " | ".join(tail))

    @staticmethod
    def _find_output(workdir: Path, stem: str) -> Path:
        for pattern in (f"{stem}*.musicxml", f"{stem}*.mxl", f"{stem}*.xml", "*.musicxml", "*.mxl"):
            found = sorted(workdir.rglob(pattern))
            if found:
                return found[0]
        raise OmrError(f"Nenhum MusicXML gerado em {workdir}")
