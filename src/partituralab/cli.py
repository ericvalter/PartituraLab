"""Linha de comando do PartituraLab.

Exemplos:
    partituralab reconhecer minha_partitura.pdf --motor homr -o saida
    partituralab resumir saida/minha_partitura.homr.musicxml
    partituralab comparar gabarito.musicxml saida/minha_partitura.homr.musicxml
    partituralab tocar saida/minha_partitura.homr.musicxml -o minha_partitura.mp3 --instrumento Órgão --destacar 1
"""

from __future__ import annotations

import argparse
import json
import sys

from .analysis import summarize_file
from .compare import compare
from .omr import ENGINES


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="partituralab")
    sub = parser.add_subparsers(dest="comando", required=True)

    rec = sub.add_parser("reconhecer", help="lê um PDF ou imagem e gera MusicXML + resumo")
    rec.add_argument("arquivo")
    rec.add_argument("--motor", default="homr", choices=list(ENGINES))
    rec.add_argument("-o", "--saida", default="saida")

    res = sub.add_parser("resumir", help="mostra os parâmetros extraídos de um MusicXML")
    res.add_argument("musicxml")

    cmp_ = sub.add_parser("comparar", help="mede a fidelidade contra um gabarito")
    cmp_.add_argument("gabarito")
    cmp_.add_argument("reconhecido")

    toc = sub.add_parser("tocar", help="gera WAV, MP3 ou MIDI tocando o MusicXML com instrumentos sintetizados")
    toc.add_argument("musicxml")
    toc.add_argument("-o", "--saida", help="arquivo .wav, .mp3 ou .mid (padrão: .wav com o nome do MusicXML)")
    toc.add_argument("--instrumento", default="Piano", help="Piano, Órgão, Cordas, Flauta ou 'Coro (aah)'")
    toc.add_argument("--velocidade", type=float, default=1.0, help="multiplica o andamento (ex.: 0.8)")
    toc.add_argument("--vozes", help="só estas partes, contando de 1 de cima para baixo (ex.: 1,3)")
    toc.add_argument("--destacar", type=int, help="parte em destaque (de 1 em diante); as outras ficam baixas")
    toc.add_argument("--fundo", type=float, default=15, help="volume %% das outras vozes no destaque (padrão 15)")

    args = parser.parse_args(argv)

    if args.comando == "reconhecer":
        from .pipeline import recognize

        result = recognize(args.arquivo, args.saida, args.motor)
        _print_overview(result.summary)
        print(f"\nMusicXML: {result.musicxml}\nResumo:   {result.summary_json}")
    elif args.comando == "resumir":
        _print_overview(summarize_file(args.musicxml))
    elif args.comando == "comparar":
        fidelity = compare(summarize_file(args.gabarito), summarize_file(args.reconhecido))
        print(json.dumps(fidelity.to_dict(), ensure_ascii=False, indent=2))
    elif args.comando == "tocar":
        return _play_to_wav(args)
    return 0


def _play_to_wav(args) -> int:
    from pathlib import Path

    from .export import save
    from .playback import build_timeline
    from .synth import INSTRUMENTS, VoiceMix

    if args.instrumento not in INSTRUMENTS:
        print(f"Instrumento desconhecido: {args.instrumento}. Opções: {', '.join(INSTRUMENTS)}")
        return 2
    timeline = build_timeline(args.musicxml, speed=args.velocidade)
    chosen = {int(n) - 1 for n in args.vozes.split(",")} if args.vozes else None
    mix = {}
    for part in range(len(timeline.part_names)):
        volume = 1.0 if args.destacar in (None, part + 1) else args.fundo / 100
        mix[part] = VoiceMix(args.instrumento, volume, chosen is None or part in chosen)
    target = Path(args.saida or Path(args.musicxml).with_suffix(".wav"))
    try:
        save(target, timeline, mix)
    except (ValueError, RuntimeError) as exc:
        print(exc)
        return 2
    print(f"{len(timeline.sounds)} notas, {timeline.duration:.1f} s -> {target}")
    return 0


def _print_overview(summary) -> None:
    print(f"Instrumentos: {summary.instrument_count}")
    for part in summary.parts:
        notes = sum(1 for e in part.events if not e.is_rest)
        print(f"  - {part.name} ({part.staves} pauta(s), {part.measures} compassos, {notes} notas/acordes)")
    print("Armaduras: " + ", ".join(f"c.{k.measure}: {k.fifths:+d}" for k in summary.key_changes))
    print("Compassos: " + ", ".join(f"c.{t.measure}: {t.signature}" for t in summary.time_changes))
    print(f"Modulação (mudança de armadura): {'sim' if summary.has_modulation else 'não'}")
    for t in summary.tempo_changes:
        print(f"Andamento: c.{t.measure}: {t.bpm:g} bpm" if t.bpm else f"Andamento: c.{t.measure}: {t.text}")
    for w in summary.warnings:
        print(f"Conferir: {w}")
    if summary.estimated_key:
        print(f"Tonalidade estimada: {summary.estimated_key}")


if __name__ == "__main__":
    sys.exit(main())
