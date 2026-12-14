"""Barra de 0 a 100%: log do homr -> fração da página -> % do reconhecimento."""

import shutil
import sys
from pathlib import Path

import pytest

from partituralab import pipeline
from partituralab.omr.base import OmrEngine, OmrError
from partituralab.omr.homr_engine import HomrProgress

HINO = Path(__file__).parent / "dados" / "bem-junto-a-cristo.homr.musicxml"

# Trecho do que o homr 1.0 escreve ao ler uma página com 2 sistemas de pauta dupla.
LOG_HOMR = """\
Processing /tmp/x/pagina.png
Creating bounds for noteheads
Found 120 staff line fragments
Found 2 connected staffs (after merging grand staffs, multiple voices):  [2, 2]
Running TrOmr inference on staff image 0
Running TrOmr inference on staff image 1
Running TrOmr inference on staff image 2
Running TrOmr inference on staff image 3
Found title: Hino
Writing XML [[...]]
Result was written to /tmp/x/pagina.musicxml
"""


def test_log_do_homr_vira_fracao_crescente():
    fracoes = []
    leitor = HomrProgress(fracoes.append)
    for linha in LOG_HOMR.splitlines():
        leitor(linha)
    assert fracoes == sorted(fracoes) and len(set(fracoes)) == len(fracoes)
    assert fracoes[0] < 0.1 and fracoes[-1] == pytest.approx(0.95)
    assert 0.28 in fracoes and pytest.approx(0.28 + (0.95 - 0.28) * 2 / 4) in fracoes


def test_chamada_ao_motor_entrega_linhas_na_hora_e_mostra_erro():
    linhas = []
    codigo = "import sys; print('um'); print('dois', file=sys.stderr)"
    OmrEngine._call([sys.executable, "-c", codigo], 30, on_line=linhas.append)
    assert linhas == ["um", "dois"] or sorted(linhas) == ["dois", "um"]

    with pytest.raises(OmrError, match="boom"):
        OmrEngine._call([sys.executable, "-c", "import sys; sys.exit('boom')"], 30)
    with pytest.raises(OmrError, match="tempo limite"):
        OmrEngine._call([sys.executable, "-c", "import time; time.sleep(30)"], 1)


class _MotorFalso(OmrEngine):
    name = "falso"
    reads_pdf = True

    def executable(self):
        return "falso"

    def _run(self, exe, source, workdir, timeout, progress):
        for fracao in (0.1, 0.5, 1.0):
            progress(fracao)
        destino = workdir / "saida.musicxml"
        shutil.copy(HINO, destino)
        return destino


def test_pipeline_vai_de_0_a_100_sem_voltar(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "get_engine", lambda _nome: _MotorFalso())
    valores = []
    pipeline.recognize(HINO, tmp_path, "falso", percent=valores.append)
    assert valores[0] == 0 and valores[-1] == 100
    assert valores == sorted(valores) and len(set(valores)) == len(valores)
    assert pipeline._OMR_DONE in valores  # leitura do motor ocupa a maior parte
