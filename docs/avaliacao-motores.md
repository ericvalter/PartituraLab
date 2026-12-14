# Avaliação dos motores de OMR (passo 1)

Data: 13/12/2026. Ambiente: Linux, 4 núcleos de CPU, sem GPU.

## Como foi medido

`tools/gerar_partituras_teste.py` cria 4 partituras com gabarito conhecido,
cada uma em versão limpa (PNG, e PDF no trio) e em versão "foto ruim"
(JPEG girado 1,5°, desfocado, com ruído e resolução menor):

| Amostra | O que testa |
|---|---|
| 01 melodia simples | Dó maior, 4/4, semínimas, colcheias, pontuadas, pausa, andamento |
| 02 piano em Sol maior | duas pautas (claves de sol e fá), acordes, 3/4 |
| 03 modulação | Ré maior → Si bemol maior no c. 5, ligadura entre compassos |
| 04 trio | flauta, violino e violoncelo simultâneos, Fá maior, 6/8 |

`tools/comparar_motores.py` roda cada motor e compara com o gabarito.

## Resultados

| Amostra | Motor | Nota | Notas+durações | Instrumentos | Armaduras | Compasso | Tempo |
|---|---|---|---|---|---|---|---|
| 01 limpa | homr | **100** | 100% | certo | certo | certo | 5 s |
| 01 foto | homr | **100** | 100% | certo | certo | certo | 5 s |
| 02 limpa | homr | **100** | 100% | certo | certo | certo | 6 s |
| 02 foto | homr | **100** | 100% | certo | certo | certo | 7 s |
| 03 limpa | homr | **100** | 100% | certo | certo (inclui a modulação) | certo | 5 s |
| 03 foto | homr | **100** | 100% | certo | certo (inclui a modulação) | certo | 6 s |
| 04 PDF | homr | 90 | 100% | **errado** | certo | certo | 6 s |
| 04 limpa | homr | 90 | 100% | **errado** | certo | certo | 6 s |
| 04 foto | homr | 90 | 100% | **errado** | certo | certo | 6 s |
| 01, 02, 03 (foto) | oemer | falhou | | | | | ~4 min cada |
| todas | Audiveris | não testado aqui | | | | | |

## Conclusões

- **homr** leu todas as notas, durações, armaduras (inclusive a modulação) e
  fórmulas de compasso corretamente, mesmo nas imagens degradadas, em cerca de
  5 segundos por página em CPU. É o motor principal recomendado.
- Falha do homr: no trio, juntou os três instrumentos em **um instrumento com
  três pautas** e não lê os nomes dos instrumentos (chama tudo de "Voice").
  As notas estão certas, mas a separação por instrumento terá de ser feita por
  nós no passo 2 (ex.: usar as chaves/colchetes do sistema e o texto à
  esquerda das pautas).
- **oemer** caiu com erro interno em todas as amostras com as versões atuais
  das bibliotecas (exigiu também uma versão antiga do onnxruntime) e leva
  ~4 minutos por página. Descartado por ora; o adaptador continua no código.
- **Audiveris** não pôde ser instalado neste ambiente (o download do
  instalador foi bloqueado). Como tem instalador oficial para Windows, vale
  rodar a comparação nele no seu PC: é um motor maduro e lê PDF direto, então
  pode ser um bom segundo motor para conferir o homr.

## Cuidados com estes números

As partituras de teste são geradas por computador, curtas e com gravura
limpa. Partituras reais (escaneadas, fotografadas, com dinâmicas, letras,
quiálteras, várias vozes na mesma pauta, várias páginas) serão mais difíceis.
O próximo passo é repetir a comparação com partituras reais suas, com
gabarito (por exemplo, a mesma música digitada no MuseScore).

## Como reproduzir

```powershell
pip install -e ".[homr,dev]"
python tools\gerar_partituras_teste.py amostras\geradas
python tools\comparar_motores.py amostras\geradas saida\comparacao --motores homr,audiveris
```
