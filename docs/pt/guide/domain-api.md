# API do Domínio

A **API do Domínio** é a superfície estável da qual um app Semente importa. Ela
é **livre de engine**: um domínio nunca importa o framework de agentes
subjacente (Agno). O Semente é o único módulo que toca a engine.

## Imports

```python
from semente import tool, ToolResult, Image, Video, File, Audio, GeoInput, Input, Calculator
from semente.context import Context as RunContext
from semente.logging import log_debug, log_info, log_warning, log_error
from semente.knowledge import Knowledge, GeminiEmbedder, PgVector, ChromaDb, RecursiveChunking, Distance
from semente.skills import load_skills
from semente.domain import DomainSpec
```

## `tool` — declarar uma ferramenta

```python
from semente import tool

@tool(description="Devolve a mensagem recebida ao usuário.")
def echo(message: str) -> str:
    return f"Echo: {message}"
```

Aceita os mesmos kwargs do decorador da engine (`description=`,
`tool_hooks=`). As descrições das ferramentas podem vir do carregador de prompts:

```python
from semente.configs.prompts import get_tool_description

@tool(description=get_tool_description("weather_tools", "get_temperature_forecast"))
def get_temperature_forecast(run_context: RunContext, feature_id: str) -> ToolResult:
    ...
```

## `Context` — o contexto de execução

Um Protocol estrutural. A engine injeta seu próprio objeto de contexto, que o
satisfaz por duck typing — sem encapsulamento, sem custo de conversão.

```python
from semente.context import Context as RunContext

def get_tools(run_context: RunContext):
    state = run_context.session_state
    ...
```

Atributos disponíveis: `session_state`, `user_id`, `messages` e `input`.

`run_context.input` é a entrada completa da execução, disponível para toda
ferramenta:

```python
@dataclass
class Input:
    input: str                       # texto consolidado/limpo do usuário
    images: list[Image]
    videos: list[Video]
    audios: list[Audio]
    files: list[File]                # anexos não geoespaciais
    geo: GeoInput | None             # um GeoInput por execução, por enquanto
```

Ferramentas também podem declarar um parâmetro reservado `run_input: Input`
para receber o mesmo objeto diretamente; ele fica oculto no schema do modelo,
assim como `files` e `run_context`.

## `GeoInput`

Arquivos geoespaciais enviados (`.zip`/`.rar`, `.kmz`, `.kml`, `.gpkg`,
`.geojson`) e GeoJSON colado na mensagem são normalizados em um `GeoInput`.
Shapefiles devem ser enviados dentro de um `.zip`/`.rar` junto com os arquivos
auxiliares (`.shx`, `.dbf`, `.prj`, `.cpg`); um `.shp` isolado retorna um erro
para o usuário.

```python
from semente import GeoInput

def register_property(run_input: Input):
    geo: GeoInput | None = run_input.geo
    if geo is None:
        return "Nenhuma entrada geoespacial nesta mensagem."
    return f"Processando {geo.id}: {geo.geojson['type']}"
```

O texto do usuário carrega um identificador como `<geo_input id="shape"/>`.
`GeoInput.geojson` preserva a topologia das camadas: uma camada vira `Polygon`
ou `MultiPolygon`; várias camadas viram uma `GeometryCollection` de
`MultiPolygon`s por camada. As propriedades da Feature mantêm nomes de camadas,
contagens de polígonos e rótulos dos polígonos.

## `ToolResult` e tipos de mídia

```python
from semente import ToolResult, Image, Video, File, Audio

return ToolResult(
    content="Mapa gerado",
    images=[Image(content=png_bytes)],
    videos=[Video(content=mp4_bytes, mime_type="video/mp4", format="mp4")],
    files=[File(content=pdf_bytes, mime_type="application/pdf")],
)
```

## `load_skills`

```python
from semente.skills import load_skills

skills = load_skills("domain/skills/my_skill")  # None se inválida/ausente
```

## `Calculator`

```python
from semente import Calculator

Calculator(exclude_tools=["is_prime", "factorial"])
```

## Logging

```python
from semente.logging import log_debug, log_info, log_warning, log_error
```

Toda linha começa com o horário e um rótulo de nível colorido (`DEBUG`,
`INFO`, `WARNING`, `ERROR`); as linhas extras de uma mensagem multi-linha ficam
alinhadas sob o rótulo. Use `center=True` para centralizar a mensagem entre
caracteres `=` (`symbol` troca o preenchimento, ex.: `symbol="*"`):

```python
log_info("Generating speech", center=True)
# 14:02:11 INFO     ============ Generating speech ============
```

As cores são ativadas em um TTY; use `FORCE_COLOR=1` (ou
`SEMENTE_LOG_COLOR=1`) para forçá-las e `NO_COLOR` para desativá-las.
`logs/errors.log` sempre mantém o timestamp completo e nenhum código ANSI.

## Fontes de propriedade

```python
from semente.property_sources import (
    PropertySource, PropertySourceError, PropertyCandidate,
    register_source, enabled_sources,
)
```

Um contrato sem engine para a origem dos candidatos a limite de propriedade
(um cadastro, um mapa de uso do solo, um círculo aproximado). Veja
[Fontes de propriedade](property-sources.md).

## Feições

```python
from semente.features import feature_source, register_geo_file, get_manager
```

CRUD genérico de feições (ROIs) com atributos declarados no manifesto; você
escreve apenas o hook `@feature_source`. Veja [Feições](features.md).

## A garantia

Nenhum módulo de `domain/` ou `examples/` pode importar a engine diretamente.
Esta é uma regra de revisão (o antigo script `check_domain_purity.sh` foi
removido); a superfície livre de engine é o que mantém o mesmo domínio
portável entre backends.

O nível 1 da abstração está completo: `tools`, contexto, mídia, conhecimento e
skills são todos neutros quanto à engine (tipos nativos ou funções simples que
cada backend adapta). O que difere entre as engines hoje é interno a cada
backend — veja [Engines](engines.md) para a matriz de capacidades e
`semente/backends/bare/DECISIONS.md` para o registro de design do backend `bare`,
livre de framework.
