# PartituraLab — guia rápido

Lê partituras (PDF/imagem) com OMR, extrai parâmetros musicais e, depois,
vai tocá-las com instrumentos sintetizados. Alvo: Windows. Idioma do projeto
(código, docs, mensagens ao usuário): português; identificadores em inglês.

## Fluxo e onde fica cada coisa

```
PDF/imagem -> ingest.py -> omr/<motor>_engine.py -> MusicXML
           -> pipeline.postprocess (separa vozes, nomes, andamento) -> pipeline.read_chords (cifras)
           -> analysis.py (music21) -> model.ScoreSummary (JSON)
           -> app/ (PySide6) mostra original x leitura x resumo
           -> editing.ScoreEditor (correção manual: clica na nota, corrige, desfaz)
```

- `src/partituralab/ingest.py`: PDF -> PNG 300 dpi; imagens -> PNG cinza.
- `src/partituralab/omr/`: um adaptador por motor, todos `OmrEngine.recognize(img, pasta) -> MusicXML`.
  Motor principal: **homr** (escolhido em `docs/avaliacao-motores.md`).
- `src/partituralab/analysis.py`: MusicXML -> `ScoreSummary`; agrupa `PartStaff` por id (piano = 1 instrumento).
- `src/partituralab/voices.py`: coral em 2 pautas (acordes de 2 notas) -> 4 partes Soprano/Contralto/Tenor/Baixo; o usuário renomeia no app ("Nomear vozes", `pipeline.rename_parts`).
- `src/partituralab/text_reading.py`: OCR (RapidOCR, já vem com o homr) para ler o andamento (♩=92) e os
  textos acima da pauta (candidatos a cifra); o OCR da página roda uma vez só para os dois.
- `src/partituralab/page_layout.py`: pautas, barras de compasso e colunas de notas da página, pela detecção do
  próprio homr (`detect_single_staffs`, ~1 s com o cache `--cache` que o `HomrEngine` liga). API interna do homr:
  se mudar, devolve `None` e a leitura segue sem cifras.
- `src/partituralab/chords.py`: texto do OCR -> cifra (tolera ♭ lido como 6/0/l; empilhadas `Ab` sobre `C` = `Ab/C`),
  x -> compasso/tempo (barras + colunas de notas), grava `ChordSymbol` na parte de cima (`<harmony>`). Resumo: `chords`.
- `src/partituralab/compare.py`: fidelidade contra gabarito (por pauta).
- `src/partituralab/pipeline.py`: fluxo completo, com mensagens e `percent` (0-100) para a barra do app;
  as etapas têm peso fixo e, dentro de cada página, `omr/homr_engine.HomrProgress` lê o log do homr
  (pautas achadas, pauta N lida). Motores rodam com a saída lida linha a linha (`OmrEngine._call`).
- `src/partituralab/editing.py`: correção manual direto no XML (ElementTree, sem passar pelo music21):
  altura/acidente, figura, virar pausa, apagar, inserir, renomear partes, desfazer/refazer. Cada `<note>`
  tem `id` (`n1`...), gravado por `ensure_note_ids` no pipeline; ajusta o `<backup>` seguinte para as
  outras vozes não andarem e refaz os acidentes escritos do compasso editado.
- `src/partituralab/render.py`: MusicXML -> PNGs (Verovio + resvg); `render_layout` também devolve a
  posição de cada nota (o Verovio mantém o `id` do MusicXML no SVG); nomes de tonalidades em pt; troca os
  acidentes SMuFL das cifras por ♭/♯ comuns (o resvg não lê a fonte do Verovio).
- `src/partituralab/app/`: `main_window.py` (janela), `worker.py` (QThread), `page_view.py` (zoom/rolagem/clique),
  `note_editor.py` (painel "Correção").
- `tests/dados/`: 1ª amostra real (hino 392): saída do homr + gabarito SATB transcrito à mão (imagem não versionada);
  cifras: gabarito (`.cifras.json`) e o que homr/OCR acharam na imagem (`.cifras-leitura.json`).
- `tools/`: gerador de partituras de teste com gabarito e comparador de motores.

## Comandos

```bash
pip install -e ".[homr,app,dev]"
pytest -q                      # rápido (~2 s), não roda motores de OMR
partituralab-app               # abre o app
partituralab reconhecer arq.pdf --motor homr -o saida
python tools/gerar_partituras_teste.py amostras/geradas
python tools/comparar_motores.py amostras/geradas saida/comparacao --motores homr
```

Testes do app rodam sem tela com `QT_QPA_PLATFORM=offscreen` (já definido em `tests/test_app.py`).

## Decisões (não rediscutir sem motivo novo)

- MusicXML é o formato canônico; o resumo JSON é derivado.
- Motores ficam atrás de `OmrEngine`; o resto do código só vê MusicXML.
- Só dependências com wheel pronto para Windows (ex.: resvg-py em vez de cairosvg).
- Verovio guarda as fontes por thread: sempre criar o toolkit com `render.new_toolkit()` (aponta a pasta
  de fontes). Era a causa dos erros "O Verovio não conseguiu desenhar" no app (desenho na thread da janela).
- Correção no app é transação: se resumo ou desenho falharem, a edição é desfeita sozinha (`ScoreEditor.rollback`).
- Clique na nota: posições tiradas do SVG do Verovio sobre o PNG, sem QWebEngine (evita ~200 MB no app).
- Letra da música NÃO é importada (pedido do Eric); só as cifras.
- oemer descartado (quebra com libs atuais, ~4 min/página). Audiveris: só testável no Windows.

## Limitações conhecidas

- homr junta instrumentos diferentes numa parte com várias pautas e não lê nomes de instrumentos
  (partes sem nome viram "Parte N"; corais em 2 pautas viram 4 vozes em `voices.py`, renomeáveis no app).
- Andamento: só a marcação de metrônomo no alto da página, sempre em semínimas; termos como "Andante" ainda não.
- Cifras: só com o homr (precisa das posições); hino 392 (JPEG de 565 px): 34/34 no tempo certo, 32/34 com o
  texto certo (OCR perde ♭ em imagens pequenas). O Verovio não afasta cifras longas e elas podem se encostar.
- Modulação só é detectada por mudança de armadura; tonalidade estimada é única para a peça.

## Como trabalhar aqui

- Uma tarefa por PR, pequena. Atualize este arquivo quando mudar arquitetura ou decisão.
- Rode `pytest -q` antes de cada commit; para mudanças no OMR, rode também `tools/comparar_motores.py`.
