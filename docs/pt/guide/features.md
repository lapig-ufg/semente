# Feições (ROIs)

Uma **feição** é uma região de interesse (ROI): um polígono mais os atributos
que o seu app precisa (uma fazenda, um talhão, uma área protegida). O harness
cuida do CRUD, do armazenamento, da validação e das ferramentas do agente; você
declara os tipos de feição no manifesto e escreve **uma função**: dada uma
coordenada, devolver a ROI.

> Não tem relação com o bloco `features:` do manifesto, que guarda os toggles do
> framework (`tts`, `guardrails`, ...). Os tipos de feição ficam em `feature_types:`.

## 1. Declare os tipos de feição

```yaml
property_sources: [plots, osm_landuse, buffer]   # de onde vêm as ROIs, por prioridade
geo_files:
  plots: data/plots_utm22s.geojson               # caminho relativo ao semente.yaml
feature_types:
  farm:
    description: Uma propriedade rural cadastrada pelo usuário
    attributes:
      owner_name: {type: str, required: true, description: Nome do proprietário}
      herd_size: {type: int, default: 0, description: Cabeças de gado}
      crop: {type: str, choices: [soy, corn, pasture]}
      irrigated: bool                            # atalho para {type: bool}
```

Um atributo tem `type` (`str`, `int`, `float`, `bool`) e, opcionalmente,
`description`, `required`, `default` e `choices`. A validação é estrita: sem
coerção (`"3"` não é `int`; `bool` não é número; `int` é aceito como `float`),
atributos desconhecidos são rejeitados e todos os problemas são reportados de uma
vez. Uma definição inválida falha na inicialização com o caminho
(`feature_types.farm: ...`).

Quando `feature_types` é declarado, o harness acrescenta um bloco
`<feature_types>` às instruções do agente (tipos, atributos com tipo, padrão e
opções, e as fontes habilitadas) e adiciona cinco ferramentas: `create_feature`,
`get_feature`, `list_features`, `update_feature`, `delete_feature`. Cada usuário
vê apenas as próprias feições. Sem `feature_types`, nada muda. As descrições das
ferramentas ficam no `tools.yml` (`feature_tools`) e podem ser localizadas como
as demais.

## 2. Escreva o hook de ROI (o único código seu)

```python
from semente.features import feature_source

@feature_source("my_registry")
def my_registry(latitude: float, longitude: float):
    # Devolva um Polygon/MultiPolygon GeoJSON (ou Feature), um PropertyCandidate,
    # uma lista deles, ou None quando não há ROI neste ponto.
    ...
```

O decorator registra uma [fonte de propriedade](property-sources.md) (`FeatureSource`
é o mesmo que ela), valida as coordenadas e a geometria devolvida, monta o
candidato (id, nome e atributos a partir de `id`/`properties` da Feature) e
converte falhas em `PropertySourceError`. Habilite-a listando a chave em
`property_sources`. Use `PropertySourceError("timeout" | "unavailable", ...)` para
problemas de rede; o gerenciador então tenta a próxima fonte. Exemplo completo:
`examples/feature-crud/domain/sources.py` (OpenStreetMap via Overpass).

`create_feature` com latitude/longitude consulta as fontes habilitadas em ordem e
usa o primeiro polígono encontrado. Sem coordenadas, usa o arquivo geoespacial
enviado pelo usuário no mesmo turno.

## 3. Arquivos geoespaciais como fonte global

Um arquivo geoespacial (`.geojson`, `.gpkg`, `.kml`/`.kmz` ou `.zip` com
shapefile) é registrado uma vez e atende todos os usuários. Requer o extra `geo`
(`uv pip install -e '.[geo]'`).

```python
from semente.features import register_geo_file, list_geo_files, get_geo_file, remove_geo_file

register_geo_file("plots", "data/plots.gpkg")   # nome: [a-z][a-z0-9_]*
get_geo_file("plots").find_by_point(-16.604, -49.268)   # polígonos que contêm o ponto
list_geo_files(); remove_geo_file("plots")
```

Os arquivos são reprojetados para EPSG:4326 (qualquer CRS de entrada), polígonos
inválidos são reparados por parte, e a coluna `id` (quando única) ou a posição
vira o id do candidato; uma coluna `name`/`nome`/`label` vira o nome. Um arquivo
geoespacial é uma fonte de propriedade com o nome dele, então só é usado pelo
`create_feature` quando a chave está em `property_sources` (senão há um aviso no
log). Os `geo_files` do manifesto são carregados na inicialização e um arquivo
ausente ou corrompido interrompe o harness com o caminho do arquivo; registros
em tempo de execução ficam só em memória. O arquivo inteiro é carregado em
memória por processo.

## API Python

```python
from semente.features import configure, get_manager

manager = configure(manifest)   # ou FeatureManager(types, store, manifest)
f = manager.create("farm", owner_id="u1", attributes={"owner_name": "Ana"},
                   latitude=-16.604, longitude=-49.268)       # ou geometry={...}
manager.get(f.id, "u1"); manager.list(owner_id="u1", type="farm")
manager.update(f.id, owner_id="u1", attributes={"herd_size": 10})  # mescla; None remove a chave
manager.delete(f.id, "u1")
```

`owner_id=None` significa sem escopo (código do app). A geometria é guardada como
Polygon/MultiPolygon GeoJSON em lon/lat; o CRUD rejeita geometria inválida,
membro `crs` diferente de 4326 e coordenadas fora do intervalo (projetadas) em
vez de repará-las. Erros: `FeatureValidationError`, `InvalidGeometryError`,
`DuplicateFeatureError`, `FeatureNotFoundError`, `RoiNotFoundError` (todos
`FeatureError`).

O armazenamento é a tabela `features` do banco do projeto (`SqlFeatureStore`;
Postgres recomendado com vários processos) ou `InMemoryFeatureStore` para testes.
Ids duplicados são decididos pela chave primária; atualizações concorrentes da
mesma feição vindas de processos diferentes seguem "última escrita vence". As
ferramentas nunca devolvem a geometria completa ao modelo: apenas id, tipo, nome,
atributos, fonte, `area_ha`, tipo da geometria, bbox e número de vértices.

## Experimente

```bash
cd examples/feature-crud && python demo.py            # arquivo em UTM 22S, sem LLM
python demo.py --online                               # também chama o hook Overpass real
```
