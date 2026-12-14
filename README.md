# PartituraLab

Lê partituras a partir de PDF ou imagem e reconhece notas, durações,
instrumentos, armaduras, fórmulas de compasso e modulações, guardando tudo em
MusicXML e num resumo JSON. A reprodução com instrumentos sintetizados vem
numa fase seguinte. Plataforma inicial: Windows.

Veja [docs/arquitetura.md](docs/arquitetura.md) para o desenho do sistema e
[docs/avaliacao-motores.md](docs/avaliacao-motores.md) para a comparação dos
motores de reconhecimento.

## Instalação (Windows)

### Instalador (para quem só quer usar)

Baixe `PartituraLab-<versão>-setup.exe` na página
[Releases](https://github.com/ericvalter/PartituraLab/releases) e execute.
Não precisa de Python nem de internet: o motor de leitura (homr) e os modelos
já vêm dentro. Instala no usuário atual, sem pedir administrador, e cria o
atalho no menu Iniciar.

O instalador é montado pelo GitHub Actions (workflow `instalador`, numa
máquina Windows): roda sozinho ao criar uma tag `v*` (ex.: `v0.1.0`) e publica
na Release; pela aba Actions também dá para rodar à mão e baixar o Setup.exe
em "Artifacts". Detalhes em `installer/`.

### A partir do código (para desenvolver)

Requer Python 3.11 ou mais novo.

```powershell
git clone https://github.com/ericvalter/PartituraLab.git
cd PartituraLab
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[homr,app,dev]"
.\.venv\Scripts\python.exe -m partituralab.app   # abre o app
```

No Windows, use `py` em vez de `python`: o comando `python` costuma ser só
um atalho para a Microsoft Store. Com o ambiente ativado
(`.\.venv\Scripts\Activate.ps1`), os comandos `partituralab` e
`partituralab-app` também funcionam direto.

Na primeira execução o homr baixa os modelos de rede neural.

## Aplicativo

```powershell
partituralab-app
```

Clique em **Abrir partitura**, escolha um PDF ou uma imagem e aguarde a
leitura. A janela mostra a original à esquerda, a partitura como o motor a leu
no meio e o resumo (instrumentos, armaduras, modulação, compasso) à direita.
**Salvar MusicXML** grava o resultado e o resumo JSON. Ctrl + roda do mouse
aproxima ou afasta.

**▶ Tocar** (ou Espaço) toca a partitura lida e destaca em verde as notas que
estão soando, rolando a página junto. Espaço pausa e continua; **■ Parar** volta
ao início. Com uma nota selecionada, a música começa nela. A velocidade vai de
50% a 150% do andamento escrito.

No painel **Vozes** cada parte tem: tocar ou não, instrumento (Piano, Órgão,
Cordas, Flauta ou Coro), volume e **Destacar**, que deixa as outras vozes
baixinhas só como referência (o quanto, você regula em "Outras vozes no
destaque"). **Salvar som...** grava exatamente o que está regulado em MP3, MIDI
ou WAV.

## Linha de comando

```powershell
# Reconhecer um PDF ou imagem (gera MusicXML + resumo JSON em .\saida)
partituralab reconhecer minha_partitura.pdf --motor homr -o saida

# Ver os parâmetros extraídos de um MusicXML
partituralab resumir saida\minha_partitura.homr.musicxml

# Medir a fidelidade contra um gabarito
partituralab comparar gabarito.musicxml saida\minha_partitura.homr.musicxml

# Gerar WAV, MP3 ou MIDI (pela extensão) tocando o MusicXML
# instrumentos: Piano, Órgão, Cordas, Flauta, "Coro (aah)"; --vozes 1,3 toca só essas;
# --destacar 2 deixa a voz 2 em destaque e as outras a 15% (--fundo muda)
partituralab tocar saida\minha_partitura.homr.musicxml -o minha_partitura.mp3 --instrumento Órgão --destacar 1
```

O MusicXML gerado abre no [MuseScore](https://musescore.org), útil para
conferir o resultado visualmente e ouvir.

## Comparar motores

```powershell
python tools\gerar_partituras_teste.py amostras\geradas
python tools\comparar_motores.py amostras\geradas saida\comparacao
```

Para testar com partituras reais, coloque em `amostras/reais/` o arquivo
(`nome.pdf` ou `nome.jpg`) e, se tiver, o gabarito `nome.gabarito.musicxml`
(por exemplo, exportado do MuseScore).

## Testes

```powershell
pytest
```

## Estrutura

```
src/partituralab/
  ingest.py      PDF/imagem -> páginas PNG
  omr/           motores de reconhecimento (homr, Audiveris, oemer)
  analysis.py    MusicXML -> resumo musical (music21)
  compare.py     fidelidade contra gabarito
  pipeline.py    fluxo completo
  render.py      MusicXML -> imagens de página (Verovio + resvg)
  cli.py         linha de comando
  app/           aplicativo de desktop (PySide6)
tools/           geração de partituras de teste e comparação de motores
tests/           testes automatizados
docs/            arquitetura e avaliações
```
