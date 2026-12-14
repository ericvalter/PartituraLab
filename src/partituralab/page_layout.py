"""Onde ficam pautas, barras de compasso e notas na imagem da página.

O MusicXML não guarda posições, mas as cifras precisam delas: a cifra é
escrita acima da nota em que o acorde muda. Usamos a detecção de pautas do
próprio homr (o motor principal), que já lida com fotos tortas e páginas
curvas. Com o cache do homr (``--cache``, ligado pelo ``HomrEngine``) isso
leva ~1 s por página, sem rodar a rede neural de novo.

Se o homr não estiver instalado, ou mudar a parte interna usada aqui,
``read_systems`` devolve ``None`` e o resto do fluxo segue sem cifras.
"""

from __future__ import annotations

import contextlib
import io
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class System:
    """Um sistema (pautas tocadas juntas), em pixels da imagem original."""

    top: float  # linha de cima da pauta de cima
    unit: float  # distância entre duas linhas da pauta
    start: float  # começo das pautas (à esquerda)
    barlines: list[float]  # x das barras de compasso, da esquerda para a direita
    columns: list[float] = field(default_factory=list)  # x de cada coluna de cabeças de nota


def read_systems(image: str | Path, staves_per_system: int) -> list[System] | None:
    """Sistemas da página, de cima para baixo, ou ``None`` se não der para medir."""
    try:
        staffs, to_image = _homr_staffs(Path(image))
    except Exception:  # homr ausente, sem pautas ou com API interna diferente
        return None
    return group_systems(staffs, staves_per_system, to_image)


@dataclass
class Staff:
    """Uma pauta detectada (coordenadas do motor, antes de voltar à imagem original)."""

    top: float
    unit: float
    start: float
    barlines: list[float]
    notes: list[float]


def group_systems(staffs: list[Staff], staves_per_system: int, to_image=None) -> list[System] | None:
    """Junta as pautas em sistemas de ``staves_per_system`` pautas e volta para a imagem original."""
    if not staffs or staves_per_system < 1 or len(staffs) % staves_per_system:
        return None
    to_image = to_image or (lambda point: point)
    x0, _ = to_image((0.0, 0.0))
    x1, _ = to_image((1000.0, 0.0))
    scale = (x1 - x0) / 1000.0

    def x_of(x: float) -> float:
        return to_image((x, 0.0))[0]

    staffs = sorted(staffs, key=lambda s: s.top)
    systems = []
    for i in range(0, len(staffs), staves_per_system):
        group = staffs[i : i + staves_per_system]
        first = group[0]
        unit = first.unit * scale
        systems.append(
            System(
                top=to_image((first.start, first.top))[1],
                unit=unit,
                start=x_of(min(s.start for s in group)),
                barlines=[x_of(x) for x in first.barlines],
                columns=_columns(sorted(x_of(x) for s in group for x in s.notes), 0.7 * unit),
            )
        )
    return systems


def _columns(xs: list[float], gap: float) -> list[float]:
    """Agrupa cabeças de nota alinhadas na vertical (acordes, vozes) numa coluna só."""
    columns: list[list[float]] = []
    for x in xs:
        if columns and x - columns[-1][-1] <= gap:
            columns[-1].append(x)
        else:
            columns.append([x])
    return [sum(c) / len(c) for c in columns]


def _homr_staffs(image: Path) -> tuple[list[Staff], object]:
    from homr.main import ProcessingConfig, detect_single_staffs
    from homr.model import BarLine, Note

    config = ProcessingConfig(
        enable_debug=False,
        enable_cache=True,
        write_staff_positions=False,
        read_staff_positions=False,
        selected_staff=-1,
        transformer_use_gpu=False,
        segnet_use_gpu=False,
        coreml_encoder=False,
        title_detection=False,
    )
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        single = detect_single_staffs(str(image), config)
    staffs = []
    for staff in single.staffs:
        unit = float(staff.average_unit_size)
        tops = sorted(point.y[0] for point in staff.grid)
        staffs.append(
            Staff(
                top=tops[len(tops) // 2],
                unit=unit,
                start=float(staff.min_x),
                barlines=sorted(float(s.center[0]) for s in staff.symbols if isinstance(s, BarLine)),
                # Só cabeças perto da pauta: a nota da marcação de metrônomo também é "Note".
                notes=[
                    float(s.center[0])
                    for s in staff.symbols
                    if isinstance(s, Note) and staff.min_y - 2.2 * unit <= s.center[1] <= staff.max_y + 2.2 * unit
                ],
            )
        )
    return staffs, single.to_input_image
