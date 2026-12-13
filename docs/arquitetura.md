# Arquitetura do PartituraLab

## Objetivo

Ler uma partitura a partir de um PDF ou de uma imagem, reconhecer com
fidelidade tudo o que está escrito (notas, durações, instrumentos simultâneos,
armadura, fórmula de compasso, modulações, andamento) e guardar esses dados
para, numa segunda fase, tocar a música com instrumentos sintetizados.
Plataforma inicial: Windows.

## Visão geral

```
 PDF / imagem
      │
      ▼
┌──────────────┐   páginas PNG (300 dpi, tons de cinza)
│ 1. Entrada   │── ingest.py
└──────────────┘
      │
      ▼
┌──────────────┐   um MusicXML por página
│ 2. OMR       │── omr/ (homr, Audiveris, oemer: trocáveis)
└──────────────┘
      │
      ▼
┌──────────────┐   um MusicXML único + resumo JSON
│ 3. Análise   │── analysis.py (music21)
└──────────────┘
      │
      ├──────────────► 4. Revisão e correção (app Windows, passo 3)
      │
      ▼
┌──────────────┐
│ 5. Reprodução│── passo 4: FluidSynth + SoundFonts
└──────────────┘
```

### 1. Entrada (`ingest.py`)
- PDF: cada página vira um PNG a 300 dpi (PyMuPDF).
- Imagem: corrige a orientação EXIF (fotos de celular), remove transparência e
  converte para tons de cinza.
- Próximos passos: alinhamento (deskew), recorte de margens e limpeza de fundo
  para fotos.

### 2. Reconhecimento óptico de música (`omr/`)
Cada motor implementa `OmrEngine.recognize(imagem, pasta) -> MusicXML`. O
resto do sistema só enxerga MusicXML, então dá para trocar de motor, ou rodar
dois e combinar, sem mexer no resto. Motores suportados hoje:

| Motor | Tipo | Instalação no Windows |
|---|---|---|
| homr | rede neural (transformer), Python | `pip install homr` |
| Audiveris | clássico, Java, lê PDF direto | instalador `.msi` oficial |
| oemer | rede neural de segmentação, Python | `pip install oemer onnxruntime==1.20.1` |

O executável de cada motor é achado no PATH, na pasta do Python em uso, ou na
variável `PARTITURALAB_HOMR` / `PARTITURALAB_AUDIVERIS` / `PARTITURALAB_OEMER`.

### 3. Análise (`analysis.py`, `model.py`)
O formato **canônico** é o MusicXML: padrão aberto, guarda tudo o que o
projeto precisa e abre no MuseScore, o que ajuda muito a conferir resultados.
A partir dele, a análise (music21) gera um **resumo** em JSON com:

- instrumentos (agrupando as pautas de um mesmo instrumento, como o piano);
- cada evento (nota, acorde ou pausa) com compasso, posição, duração em
  semínimas, alturas, ligaduras, voz e pauta;
- mudanças de armadura (modulação explícita), fórmula de compasso e andamento;
- tonalidade estimada pela harmonia.

Limitação conhecida: modulações **sem** troca de armadura (só com acidentes)
ainda não são detectadas; a tonalidade estimada é uma só para a música toda.
Isso entra no passo 2 com análise por trechos.

### 4. Fidelidade (`compare.py`)
Para medir de forma objetiva, cada partitura de teste tem um **gabarito**
(MusicXML correto). O comparador mede, por pauta:

- precisão de notas+durações, só de alturas e só de ritmo (distância de edição);
- se acertou o número de instrumentos, as armaduras e as fórmulas de compasso;
- uma nota geral de 0 a 100.

`tools/gerar_partituras_teste.py` cria gabaritos e as imagens correspondentes
(limpas e com cara de foto ruim). `tools/comparar_motores.py` roda os motores
e gera o relatório.

## Decisões

- **Python** para o núcleo: é onde estão os melhores motores de OMR e a
  biblioteca de análise musical mais completa (music21).
- **MusicXML como formato de armazenamento**, com resumo JSON derivado. Evita
  inventar um formato próprio e permite abrir/editar no MuseScore.
- **Motores trocáveis** atrás de uma interface única, porque nenhum motor é
  perfeito e o melhor pode mudar com o tempo.
- **App Windows (passo 3)**: PySide6 (Qt), empacotado com PyInstaller.

## Roteiro

1. ✅ Fundação: estrutura, formato de dados, comparação de motores.
2. Reconhecimento completo: pré-processamento de fotos, várias páginas,
   modulações sem troca de armadura, testes com partituras reais.
3. 🚧 App Windows: abrir arquivo e ver original e resultado lado a lado (feito); corrigir à mão (a fazer).
4. Reprodução com instrumentos sintetizados.
