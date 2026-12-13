import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))


@pytest.fixture(scope="session")
def exemplos(tmp_path_factory):
    """Gabaritos MusicXML gerados pelo gerador de partituras de teste."""
    import gerar_partituras_teste as gen

    out = tmp_path_factory.mktemp("gabaritos")
    paths = {}
    for name, build in gen.EXAMPLES.items():
        score = build()
        path = out / f"{name}.musicxml"
        score.write("musicxml", fp=str(path))
        paths[name] = path
    return paths
