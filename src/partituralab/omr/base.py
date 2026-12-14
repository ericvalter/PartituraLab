from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from pathlib import Path

#: Recebe a fração já feita (0 a 1) de uma chamada a ``OmrEngine.recognize``.
FractionCallback = Callable[[float], None]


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

    def recognize(
        self,
        source: Path,
        workdir: Path,
        timeout: int = 1800,
        progress: FractionCallback | None = None,
    ) -> Path:
        """Reconhece ``source`` e devolve o caminho do MusicXML gerado.

        ``progress`` recebe a fração já feita (0 a 1), se o motor souber estimá-la.
        """
        exe = self.executable()
        if exe is None:
            raise OmrError(
                f"Motor '{self.name}' não encontrado. Instale-o ou defina {self.env_var}."
            )
        workdir = Path(workdir).resolve()
        workdir.mkdir(parents=True, exist_ok=True)
        report = progress or (lambda _fraction: None)
        return self._run(exe, Path(source).resolve(), workdir, timeout, report)

    @abstractmethod
    def _run(
        self, exe: str, source: Path, workdir: Path, timeout: int, progress: FractionCallback
    ) -> Path: ...

    @staticmethod
    def _call(
        args: list[str],
        timeout: int,
        cwd: Path | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> None:
        """Roda o motor; cada linha que ele escreve vai para ``on_line`` assim que sai."""
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        tail: deque[str] = deque(maxlen=5)
        with subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # um só cano: dois poderiam travar se um enchesse
            stdin=subprocess.DEVNULL,
            text=True,
            # No Windows, um motor de console chamado pelo app não abre janela preta.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            encoding="utf-8",
            errors="replace",
        ) as process:
            expired = threading.Event()

            def kill() -> None:
                expired.set()
                process.kill()

            timer = threading.Timer(timeout, kill)
            timer.start()
            try:
                for line in process.stdout:
                    line = line.rstrip()
                    if line:
                        tail.append(line)
                    if on_line is not None:
                        on_line(line)
                code = process.wait()
            finally:
                timer.cancel()
        name = Path(args[0]).name
        if expired.is_set():
            raise OmrError(f"{name} passou do tempo limite ({timeout} s).")
        if code != 0:
            raise OmrError(f"{name} falhou (código {code}): " + " | ".join(tail))

    @staticmethod
    def _find_output(workdir: Path, stem: str) -> Path:
        for pattern in (f"{stem}*.musicxml", f"{stem}*.mxl", f"{stem}*.xml", "*.musicxml", "*.mxl"):
            found = sorted(workdir.rglob(pattern))
            if found:
                return found[0]
        raise OmrError(f"Nenhum MusicXML gerado em {workdir}")
