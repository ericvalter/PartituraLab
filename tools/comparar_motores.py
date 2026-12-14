"""Roda cada motor de OMR disponível nas amostras e mede a fidelidade.

Para cada ``<nome>.gabarito.musicxml`` na pasta de amostras, procura a imagem
ou PDF de mesmo nome, reconhece com cada motor e compara com o gabarito.

Uso:
    python tools/comparar_motores.py amostras/geradas saida/comparacao [--motores homr,audiveris]

Gera ``relatorio.md`` e ``relatorio.json`` na pasta de saída.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from partituralab.analysis import summarize_file
from partituralab.compare import compare
from partituralab.omr import ENGINES, get_engine
from partituralab.pipeline import recognize

SOURCE_SUFFIXES = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")


def find_sources(folder: Path, stem: str) -> list[Path]:
    return [folder / f"{stem}{s}" for s in SOURCE_SUFFIXES if (folder / f"{stem}{s}").exists()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("amostras")
    parser.add_argument("saida")
    parser.add_argument("--motores", default=",".join(ENGINES))
    args = parser.parse_args()

    samples = Path(args.amostras)
    out = Path(args.saida)
    out.mkdir(parents=True, exist_ok=True)
    engines = [get_engine(n) for n in args.motores.split(",")]
    rows: list[dict] = []

    for reference in sorted(samples.glob("*.gabarito.musicxml")):
        stem = reference.name.removesuffix(".gabarito.musicxml")
        expected = summarize_file(reference)
        for source in find_sources(samples, stem):
            for engine in engines:
                row = {"amostra": source.name, "motor": engine.name}
                if not engine.available():
                    row["erro"] = "não instalado"
                    rows.append(row)
                    continue
                started = time.perf_counter()
                try:
                    result = recognize(source, out / stem, engine.name)
                    row.update(compare(expected, result.summary).to_dict())
                except Exception as exc:  # um motor que falha não interrompe os outros
                    row["erro"] = str(exc)[:300]
                row["segundos"] = round(time.perf_counter() - started, 1)
                rows.append(row)
                print(row)

    (out / "relatorio.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "relatorio.md").write_text(to_markdown(rows), encoding="utf-8")
    print(f"\nRelatório: {out / 'relatorio.md'}")


def to_markdown(rows: list[dict]) -> str:
    def yes(v):
        return "sim" if v else "não"

    lines = [
        "| Amostra | Motor | Nota (0-100) | Notas+durações | Alturas | Ritmo | Instrumentos | Armaduras | Compasso | Andamento | Tempo (s) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if "erro" in r:
            lines.append(f"| {r['amostra']} | {r['motor']} | falhou: {r['erro']} | | | | | | | | {r.get('segundos', '')} |")
            continue
        lines.append(
            f"| {r['amostra']} | {r['motor']} | **{r['score']}** | {r['event_accuracy']:.0%} | "
            f"{r['pitch_accuracy']:.0%} | {r['rhythm_accuracy']:.0%} | {yes(r['instruments_ok'])} | "
            f"{yes(r['keys_ok'])} | {yes(r['times_ok'])} | {yes(r['tempos_ok'])} | {r['segundos']} |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
