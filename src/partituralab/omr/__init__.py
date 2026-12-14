"""Adaptadores para motores de OMR (reconhecimento óptico de música).

Cada motor recebe a imagem de uma página (ou o PDF inteiro, se souber lê-lo)
e devolve um arquivo MusicXML. Assim o resto do sistema não depende de qual
motor foi escolhido, e dá para trocar ou combinar motores depois.
"""

from .audiveris_engine import AudiverisEngine
from .base import OmrEngine, OmrError
from .homr_engine import HomrEngine
from .oemer_engine import OemerEngine

ENGINES: dict[str, type[OmrEngine]] = {
    "homr": HomrEngine,
    "audiveris": AudiverisEngine,
    "oemer": OemerEngine,
}


def get_engine(name: str) -> OmrEngine:
    try:
        return ENGINES[name]()
    except KeyError:
        raise ValueError(f"Motor desconhecido: {name}. Opções: {', '.join(ENGINES)}") from None


__all__ = ["ENGINES", "AudiverisEngine", "HomrEngine", "OemerEngine", "OmrEngine", "OmrError", "get_engine"]
