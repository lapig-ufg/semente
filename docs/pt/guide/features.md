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
property_sources: [plots, osm_landuse, buffer]   # fontes de ROI por prioridade (osm_landuse é o hook de examples/feature-crud)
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
    return None  # TODO: look up the ROI at this point (GeoJSON Polygon/Feature, candidate, list or None)
```

O decorator registra uma [fonte de propriedade](property-sources.md) (`FeatureSource`
é o mesmo que ela), valida as coordenadas e a geometria devolvida, monta o
candidato (id, nome e atributos a partir de `id`/`properties` da Feature) e
converte falhas em `PropertySourceError`. A chave deve casar com `[a-z][a-z0-9_]*`; registrar uma chave de novo
substitui a fonte anterior, inclusive a `buffer` embutida. O hook deve ser uma função comum chamada posicionalmente como `fn(latitude, longitude)` (hooks keyword-only e
async são rejeitados) e o decorator precisa dos parênteses: `@feature_source("key")`. Habilite-a listando a chave em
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

register_geo_file("plots", "examples/feature-crud/data/plots_utm22s.geojson")   # nome: [a-z][a-z0-9_]*
get_geo_file("plots").find_by_point(-16.604, -49.268)   # polígonos que contêm o ponto
list_geo_files(); remove_geo_file("plots")
```

Os arquivos são reprojetados para EPSG:4326 (qualquer CRS de entrada), polígonos
inválidos são reparados por parte (partes vizinhas ou sobrepostas de um mesmo registro são unidas em uma geometria válida), e a coluna `id` (quando única) ou a posição
vira o id do candidato; uma coluna `name`/`nome`/`label` vira o nome. O `search_radius_m` é validado (finito, > 0) mas
ignorado: só casam polígonos que contêm ou tocam o ponto. Um arquivo
geoespacial é uma fonte de propriedade com o nome dele, então só é usado pelo
`create_feature` quando a chave está em `property_sources` (senão há um aviso no
log). Os `geo_files` do manifesto são carregados na inicialização (mesmo sem `feature_types`; um arquivo sem CRS precisa estar em lon/lat) e um arquivo
ausente ou corrompido interrompe o harness com o caminho do arquivo; registros
em tempo de execução ficam só em memória. O arquivo inteiro é carregado em
memória por processo.

## API Python

```python
from semente.features import FeatureManager, InMemoryFeatureStore
from semente.features.model import parse_feature_types

types = parse_feature_types({"farm": {"attributes": {"owner_name": {"type": "str", "required": True},
                                                      "herd_size": {"type": "int", "default": 0}}}})
manager = FeatureManager(types, InMemoryFeatureStore())  # fontes: as fontes de propriedade habilitadas
f = manager.create("farm", owner_id="u1", id="farm-1", attributes={"owner_name": "Ana"},
                   latitude=-16.604, longitude=-49.268)   # ou geometry={...} no lugar de lat/lon
manager.get(f.id, "u1"); manager.list(owner_id="u1", type="farm")
manager.update(f.id, owner_id="u1", attributes={"herd_size": 10})  # mesclado aos atributos guardados
manager.delete(f.id, "u1")
```

No código do app, `configure(manifest)` cria o gerenciador do processo a partir do manifesto
(`get_manager()` o devolve) com o armazenamento SQL.

- `id=` é opcional (padrão: um id hexadecimal aleatório, até 64 caracteres). Reutilizar um id
  levanta `DuplicateFeatureError`, inclusive em criações concorrentes.
- Passe `geometry` **ou** `latitude` e `longitude` juntas; latitude sem longitude é erro.
  As coordenadas devem ser números entre -90..90 / -180..180 (senão `FeatureValidationError`).
- No `update`, um atributo com valor `None` volta ao padrão (ou fica sem valor, se opcional e sem
  padrão); um atributo obrigatório não pode ser `None`.
- `owner_id=None` significa sem escopo (só no código do app; as ferramentas do agente nunca o usam).
- O `update` aceita `geometry=`, mas não latitude/longitude. `update(name="")` define o nome como string
  vazia, enquanto a ferramenta `update_feature` trata `name=""` como "manter o atual".
- Limites: `name` com até 200 caracteres e valores de atributos `str` com até 1000.
- O `id`, o `name` e as `properties` que um hook devolve ficam no candidato (`source_id` e o nome da
  feição, quando você não passa um); eles **não** preenchem os atributos da feição. Passe os atributos
  explicitamente.

A geometria é guardada como Polygon/MultiPolygon GeoJSON em lon/lat. Toda geometria, inclusive a que uma
fonte devolve, é validada: formas inválidas, membros `crs` diferentes de 4326 e coordenadas fora do
intervalo (projetadas) são rejeitados em vez de reparados. Uma fonte que devolve geometria inválida conta
como sem resultado (um aviso é registrado e a próxima fonte é tentada); uma fonte que levanta
`PropertySourceError` também é ignorada, mas se nenhuma fonte achar um polígono esse erro é relançado no lugar
de `RoiNotFoundError`. Sem o extra `geo` (shapely) só há
checagem estrutural: um bow-tie (autointerseção) passa e a área é 0. Erros: `FeatureValidationError`,
`InvalidGeometryError`, `DuplicateFeatureError`, `FeatureNotFoundError`, `RoiNotFoundError` (todos
`FeatureError`).

O armazenamento é a tabela `features` do banco do projeto (`SqlFeatureStore`; Postgres recomendado com
vários processos) ou `InMemoryFeatureStore` para testes. Ids duplicados são decididos pela chave primária;
atualizações concorrentes da mesma feição vindas de processos diferentes seguem "última escrita vence".

## As ferramentas do agente

| Ferramenta | Argumentos |
|---|---|
| `create_feature` | `feature_type: str`, `name: str = ""`, `attributes_json: str = "{}"`, `latitude: float = None`, `longitude: float = None`, `source: str = ""` |
| `get_feature` | `feature_id: str` |
| `list_features` | `feature_type: str = ""` |
| `update_feature` | `feature_id: str`, `name: str = ""`, `attributes_json: str = "{}"`, `use_geo_input: bool = False` |
| `delete_feature` | `feature_id: str` |

`attributes_json` é uma **string** JSON (até 10000 caracteres), não um objeto: alguns engines rejeitam
schemas de ferramenta com tipo objeto. `create_feature` com latitude e longitude resolve a ROI pelas fontes;
**sem** coordenadas usa o arquivo geoespacial enviado no mesmo turno (`source` fica `geo_input`); latitude
sem longitude é erro. O `source` opcional (só com coordenadas) restringe a busca àquela chave de fonte.
A ferramenta só aceita chaves de `property_sources` (habilitadas) ou a fonte configurada em
`whatsapp.location_pin`; qualquer outra devolve `{"error": ...}` listando as permitidas, então o modelo não
alcança uma fonte que você não habilitou. `FeatureManager.create(source=...)` em Python não é filtrado: aceita
qualquer chave registrada, habilitada ou não; uma chave não registrada é erro. Os pinos de localização do WhatsApp o
usam, veja [Canais](/pt/guide/channels#pinos-de-localizacao). `update_feature` com `use_geo_input=True` troca a geometria pelo polígono desse
arquivo. As ferramentas devolvem JSON compacto (id, tipo, nome, atributos, fonte, `area_ha`, tipo da
geometria, bbox, número de vértices; nunca a geometria completa) ou `{"error": "..."}`; nunca levantam exceção.

As ferramentas restringem tudo a `run_context.user_id` e **falham fechadas**: quando o canal não informa
`user_id`, toda ferramenta devolve erro em vez de agir sobre as feições de todos os usuários. Garanta que o
seu canal identifique o usuário.


A restrição está em `feature_tools(manager, allowed_sources=None)`: `allowed_sources` é um callable opcional que
devolve as chaves que o modelo pode citar. O `build_agent` passa as fontes habilitadas mais a fonte efetiva do
pino do WhatsApp (o argumento de `Whatsapp(...)` sobre o bloco do manifesto). Chamar `feature_tools(manager)`
você mesmo, como na receita abaixo, é irrestrito.

### Testando as ferramentas sem LLM

```python
from semente.backends.toolkit import StateContext
from semente.features import FeatureManager, InMemoryFeatureStore, feature_source
from semente.features.model import parse_feature_types
from semente.features.tools import feature_tools

types = parse_feature_types({"farm": {"attributes": {"owner_name": {"type": "str", "required": True}}}})


@feature_source("demo", register=False)
def demo(latitude, longitude):
    d = 0.001
    return {"type": "Polygon", "coordinates": [[[longitude, latitude], [longitude + d, latitude],
                                                [longitude + d, latitude + d], [longitude, latitude + d],
                                                [longitude, latitude]]]}


manager = FeatureManager(types, InMemoryFeatureStore(), sources=lambda: [demo])
tools = {t.name: t for t in feature_tools(manager)}
ctx = StateContext({}, user_id="u1")
print(tools["create_feature"].func(ctx, feature_type="farm", attributes_json='{"owner_name": "Ana"}',
                                   latitude=-16.6, longitude=-49.2))
print(tools["list_features"].func(ctx))
print(tools["list_features"].func(StateContext({}, user_id=None)))  # falha fechada

# Simula o arquivo geoespacial enviado no turno: sem latitude/longitude, usa-se o polígono do arquivo
from semente.tools.types import GeoInput, Input

square = {"type": "Polygon", "coordinates": [[[-49.2, -16.6], [-49.19, -16.6], [-49.19, -16.59],
                                              [-49.2, -16.59], [-49.2, -16.6]]]}
geo = GeoInput(id="plot", geojson={"type": "Feature", "properties": {}, "geometry": square})
ctx_geo = StateContext({}, user_id="u1", run_input=Input(geo=geo))  # o que o harness define em um turno com arquivo
print(tools["create_feature"].func(ctx_geo, feature_type="farm", attributes_json='{"owner_name": "Bia"}'))
```

Polígonos que cruzam o antimeridiano (longitude 180) não são suportados: as coordenadas não são divididas
ali, então a validação e as áreas só são confiáveis de um lado dele (o mesmo limite da fonte `buffer`).

## Experimente

```bash
cd examples/feature-crud && python demo.py            # arquivo em UTM 22S, sem LLM
python demo.py --online                               # também chama o hook Overpass real
```
