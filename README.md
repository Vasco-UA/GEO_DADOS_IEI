# DETIGURO – Portugal Weather & Air Quality

Trabalho de **IEI (Introdução à Engenharia Informática)** na **Universidade de Aveiro (DETI)**. É um site que mostra o estado do tempo e a qualidade do ar em 30 sítios de Portugal (Continente, Madeira e Açores) num mapa interativo.

A ideia é simples: o backend lê um CSV com as localizações, limpa os dados com Pandas e vai buscar os valores atuais à API pública da **Open-Meteo** (não precisa de chave). Para não estar sempre a fazer pedidos à API externa, guarda tudo num ficheiro JSON de cache dentro de um volume Docker. O frontend é HTML, CSS e JavaScript normal, servido pelo **Nginx**, que também reencaminha os pedidos `/api/` para o **FastAPI**. Tudo corre em dois contentores com Docker Compose.

# Índice

1. [Como funciona](#1-como-funciona)
2. [O que o site faz](#2-o-que-o-site-faz)
3. [Tecnologias usadas](#3-tecnologias-usadas)
4. [Estrutura de pastas](#4-estrutura-de-pastas)
5. [O que é preciso ter](#5-o-que-é-preciso-ter)
6. [Instalação e configuração](#6-instalação-e-configuração)
7. [Correr o projeto](#7-correr-o-projeto)
8. [Links de acesso](#8-links-de-acesso)
9. [API](#9-api)
10. [Cache](#10-cache)
11. [Docker e rede](#11-docker-e-rede)
12. [Problemas comuns](#12-problemas-comuns)
13. [Fontes de dados](#13-fontes-de-dados)
14. [Limitações](#14-limitações)
15. [O que foi pedido vs o que está feito](#15-o-que-foi-pedido-vs-o-que-está-feito)
16. [Como testar](#16-como-testar)
17. [Estado atual](#17-estado-atual)

# 1. Como funciona

O objetivo é ver rapidamente como está o tempo pelo país e comparar zonas costeiras, interiores, urbanas, de montanha e ilhas.

1. O ficheiro `backend/data/locations.csv` tem 30 locais reais de Portugal com coordenadas e categoria.
2. Quando o backend arranca, o Pandas lê e limpa o CSV (rejeita linhas com erros ou repetidas e escreve isso nos logs).
3. Para as coordenadas válidas, fazemos um pedido único por API à Open-Meteo (meteorologia e qualidade do ar).
4. O resultado fica guardado num ficheiro JSON durante 30 minutos.
5. O frontend chama `/api/data` através do Nginx e atualiza o mapa, a lista lateral, os cartões de resumo e os gráficos.

Se algum dado vier vazio ou estranho, aparece como `n/a`. Se a Open-Meteo falhar, mostramos o que estiver na cache com um aviso amarelo (ou erro 503 se ainda não houver cache).

# 2. O que o site faz

O mapa é feito com **Leaflet** e *tiles* do OpenStreetMap. Por defeito está em modo escuro para combinar com o resto da página, mas há um botão para mudar para o mapa claro normal. Cada marcador mostra a temperatura arredondada e muda de cor do azul (frio) ao vermelho (quente). Também dá para mudar a cor dos marcadores para **categoria**, onde aparecem as siglas `UR`, `CO`, `IN`, `MT` e `IS`.

Ao clicar num marcador abre um popup com o nome, distrito, categoria, temperatura, descrição do tempo, humidade, vento, precipitação, sensação térmica e hora dos dados. Há ainda botões para saltar rápido entre **Mainland**, **Madeira**, **Azores** e **All**, e os marcadores agrupam-se automaticamente (*marker clustering*) quando se afasta o mapa.

No CSV estão 30 locais válidos (6 urbanos, 9 costeiros, 8 do interior, 3 de montanha e 4 das ilhas), mais 5 linhas inválidas de propósito (`TEST-01` a `TEST-05`) só para provar que a limpeza funciona. Essas 5 nunca aparecem no site.

Na parte da **Open-Meteo**, usamos dois serviços sem chave: a Forecast API (temperatura, sensação térmica, humidade, precipitação, vento, direção do vento, nuvens, pressão, código WMO e se é dia ou noite) e a Air Quality API (índice europeu AQI, PM2.5 e PM10). Os pedidos são assíncronos com HTTPX, têm *timeout*, repetem uma vez em caso de falha e lidam com erros 429, 5xx ou JSON partido. Se só a qualidade do ar falhar, o resto dos dados meteorológicos continua a aparecer.

Na página principal dá para:
- Filtrar por categoria (faz um novo pedido a `/api/data?category=...` e atualiza tudo sem recarregar a página).
- Pesquisar por nome ou distrito (ignora acentos, por isso escrever `evora` encontra `Évora`).
- Ordenar a lista por nome, mais quente, mais frio, mais húmido ou mais ventoso.
- Ver um painel de detalhes à direita ao clicar num local no mapa, na lista ou nos gráficos.
- Consultar dois gráficos horizontais feitos com Chart.js (temperatura e humidade relativa) e 4 cartões de resumo calculados diretamente a partir da resposta da API.

# 3. Tecnologias usadas

No **backend** usamos Python 3.12 (`python:3.12-slim`), FastAPI 0.166.0, Uvicorn 0.54.0, Pydantic (para os modelos e validar o ficheiro de cache), Pandas 3.0.5 (para limpar o CSV e calcular médias/mínimos/máximos) e HTTPX 0.29.0 (para falar com a Open-Meteo).

No **frontend** é HTML5, CSS3 e JavaScript (ES6+ com módulos), mais Leaflet 1.9.4, Leaflet.markercluster 1.5.3 e Chart.js 4.6.3 carregados pelo jsDelivr com hashes de integridade (SRI). Os mapas vêm do OpenStreetMap.

Para servir tudo usamos Nginx 1.28 (`nginx:1.28-alpine`) e Docker / Docker Compose v2.

# 4. Estrutura de pastas

```text
GEO_DADOS_IEI/
├── README.md
├── docker-compose.yml
├── .env.example
├── .gitignore
├── backend/
│   ├── Dockerfile
│   ├── .dockerignore
│   ├── requirements.txt
│   ├── main.py
│   ├── app/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── models.py
│   │   ├── csv_loader.py
│   │   ├── open_meteo.py
│   │   ├── weather_codes.py
│   │   ├── cache.py
│   │   ├── data_service.py
│   │   └── api.py
│   ├── data/
│   │   └── locations.csv
│   └── cache/
│       └── .gitkeep
└── frontend/
    ├── Dockerfile
    ├── .dockerignore
    ├── nginx.conf
    ├── index.html
    ├── css/
    │   └── style.css
    └── js/
        └── script.js
```

# 5. O que é preciso ter

- Docker e Docker Compose v2 (2.17 ou mais recente, dá para confirmar com `docker compose version`).
- Internet (para descarregar as imagens na primeira vez e para falar com a Open-Meteo, jsDelivr e OpenStreetMap).
- Porta `8080` livre (se estiver ocupada dá para mudar no `.env`).
- Um browser atualizado (Chrome, Edge, Firefox ou Safari) e cerca de 0.5 GB de espaço livre.

Não é preciso instalar Python nem Nginx na máquina.

# 6. Instalação e configuração

Clonar o repositório (ou extrair o zip) e entrar na pasta:

```bash
git clone <url-do-repositorio> GEO_DADOS_IEI
cd GEO_DADOS_IEI
```

O projeto já funciona sem criar nenhum `.env`, mas se quiseres alterar alguma coisa copia o ficheiro de exemplo:

```bash
cp .env.example .env          # Linux / macOS / Git Bash
copy .env.example .env        # Windows CMD / PowerShell
```

Variáveis que podes mudar no `.env`:
- `FRONTEND_PORT` (predefinição `8080`): porta onde acedes ao site.
- `CACHE_TTL_SECONDS` (`1800`): tempo em segundos até a cache expirar (mínimo 60).
- `CACHE_MAX_STALE_SECONDS` (`86400`): até que idade se pode usar a cache antiga se a Open-Meteo cair.
- `REFRESH_MIN_INTERVAL_SECONDS` (`60`): tempo mínimo entre dois refreshes manuais (`0` desliga).
- `ENABLE_AIR_QUALITY` (`true`): ativa ou desativa a chamada à API de qualidade do ar.
- `LOG_LEVEL` (`INFO`): nível dos logs do backend.
- `CORS_ORIGINS` (`http://localhost:8080,http://127.0.0.1:8080`): origens permitidas no CORS.

No `docker-compose.yml` ficam fixas as restantes definições: `HTTP_TIMEOUT_SECONDS=8`, `HTTP_MAX_RETRIES=1`, `UPSTREAM_FAILURE_BACKOFF_SECONDS=60`, `CACHE_DIR=/app/cache` e `LOCATIONS_CSV=/app/data/locations.csv`.

Se quiseres mexer no `backend/data/locations.csv`, mantém as colunas `id,name,district,category,latitude,longitude` em UTF-8 com ponto nas casas decimais. As categorias aceites são `urban`, `coastal`, `inland`, `mountain` e `island`.

# 7. Correr o projeto

Na pasta do projeto:

```bash
docker compose up --build
```

Na primeira vez demora um pouco porque descarrega as imagens e pacotes Python. O backend arranca primeiro, lê o CSV (vais ver 5 avisos `WARNING` nos logs por causa das linhas `TEST-01` a `TEST-05`, é normal) e só quando fica saudável é que o Nginx arranca.

Outros comandos que dão jeito no dia a dia:

```bash
docker compose up --build -d     # correr em background
docker compose build --no-cache  # reconstruir do zero (ex: depois de editar HTML/CSS/JS)
docker compose ps                # confirmar que os dois contentores estão healthy
docker compose logs -f backend   # ver logs do backend em tempo real
docker compose down              # parar tudo (mantém a cache)
docker compose down -v           # parar tudo e apagar o volume da cache
```

# 8. Links de acesso

- Site: `http://localhost:8080`
- Swagger da API: `http://localhost:8080/api/docs`
- Health check: `http://localhost:8080/api/health`
- Dados em bruto: `http://localhost:8080/api/data`

A porta `8000` do backend não está exposta ao exterior de propósito, tudo passa pelo Nginx.

# 9. API

Todos os endpoints são `GET` e respondem em `/api`. As datas e horas vêm em UTC (ISO 8601) e o frontend converte para a hora de Lisboa.

- `GET /api/health` — diz se o backend está vivo e o estado da cache (não chama a Open-Meteo).
- `GET /api/categories` — devolve as categorias com a contagem de locais e a lista de distritos.
- `GET /api/locations` — devolve as localizações limpas do CSV e o relatório das linhas rejeitadas.
- `GET /api/data` — endpoint principal com tempo e qualidade do ar. Aceita `category` (pode repetir-se ou separar por vírgulas), `district`, `min_temp`, `max_temp` e `refresh=true`.
- `GET /api/stats` — estatísticas globais e por categoria feitas com Pandas. Aceita os mesmos filtros menos o `refresh`.
- `GET /api/docs` e `GET /api/openapi.json` — documentação automática do FastAPI.

Em `/api/data`, os headers da resposta incluem `Cache-Control: no-store` e `X-Cache` (`HIT`, `MISS` ou `STALE`).

Exemplo de `GET /api/health`:

```json
{
  "status": "ok",
  "app": "DETIGURO – Portugal",
  "version": "1.0.0",
  "time": "2026-12-10T15:10:31.763390Z",
  "locations_loaded": 30,
  "cache": {
    "available": true,
    "fresh": true,
    "fetched_at": "2026-12-10T15:02:11.804638Z",
    "age_seconds": 500
  }
}
```

Exemplo de `GET /api/data?category=island`:

```json
{
  "meta": {
    "generated_at": "2026-12-10T15:10:31.806473Z",
    "count": 4,
    "total_locations": 30,
    "filters": { "category": ["island"], "district": null, "min_temp": null, "max_temp": null },
    "source": {
      "weather": "Open-Meteo Forecast API (current conditions)",
      "air_quality": "Open-Meteo Air Quality API",
      "provider_url": "[https://open-meteo.com/](https://open-meteo.com/)",
      "attribution": "Weather data by Open-Meteo.com (CC BY 4.0)"
    },
    "cache": {
      "hit": false,
      "stale": false,
      "fetched_at": "2026-12-10T15:10:31.804638Z",
      "expires_at": "2026-12-10T15:40:31.804638Z",
      "age_seconds": 0,
      "ttl_seconds": 1800,
      "refresh": { "requested": false, "performed": false, "note": null }
    },
    "warnings": []
  },
  "data": [
    {
      "id": "PT-FNC",
      "name": "Funchal",
      "district": "Madeira",
      "category": "island",
      "latitude": 32.6669,
      "longitude": -16.9241,
      "weather": {
        "observed_at": "2026-12-10T15:00:00Z",
        "temperature_c": 19.8,
        "apparent_temperature_c": 18.9,
        "relative_humidity_pct": 72.0,
        "precipitation_mm": 0.0,
        "wind_speed_kmh": 11.2,
        "wind_direction_deg": 300.0,
        "cloud_cover_pct": 40.0,
        "pressure_hpa": 1020.1,
        "weather_code": 3,
        "weather_description": "Overcast",
        "weather_icon": "cloudy",
        "is_day": true,
        "model_elevation_m": 50.0
      },
      "air_quality": {
        "observed_at": "2026-12-10T15:00:00Z",
        "european_aqi": 26.0,
        "aqi_level": "Fair",
        "pm2_5_ugm3": 6.5,
        "pm10_ugm3": 12.1
      },
      "data_quality": { "complete": true, "missing_fields": [] }
    }
  ]
}
```

Códigos de erro que podem aparecer:
- `422`: parâmetro inválido ou mal formatado (ex: `category=desert`).
- `503`: Open-Meteo em baixo e sem cache utilizável.
- `502`: erro do Nginx quando o backend está parado ou demora mais de 30s.
- `403`: tentar usar outro método que não seja GET/HEAD em `/api/`.
- `405`: pedido `HEAD` (como acontece com `curl -I`).
- `500`: erro inesperado no servidor (os detalhes ficam só nos logs).

# 10. Cache

Os dados ficam em `/app/cache/weather_cache.json`, dentro do volume Docker `weather_cache`. A cache dura 30 minutos (`CACHE_TTL_SECONDS`) e os filtros são aplicados em memória, por isso mudar a categoria no site não gasta chamadas à Open-Meteo.

Se o ficheiro `locations.csv` for alterado, a cache é invalidada automaticamente. A escrita é feita primeiro num ficheiro temporário e depois renomeada para evitar ficheiros corrompidos a meio. Se por algum motivo o JSON ficar estragado, o backend muda-lhe o nome para `.corrupt-<timestamp>` e vai buscar dados novos.

Existe também um limite de 60 segundos entre refreshes forçados (`?refresh=true`). O site recarrega os dados sozinho a cada 10 minutos, mas só vai à Open-Meteo se a cache já tiver expirado.

Para espreitar o ficheiro dentro do contentor:

```bash
docker compose exec backend ls -l /app/cache
docker compose exec backend python -c "import json; d=json.load(open('/app/cache/weather_cache.json')); print(d['fetched_at'], len(d['entries']), 'locations')"
```

# 11. Docker e rede

O `docker-compose.yml` sobe dois contentores ligados na rede bridge `app_net`:
- `frontend` (`nginx:1.28-alpine`): expõe a porta `8080` para a `80` do contentor, serve o HTML/CSS/JS e reencaminha `/api/` para `http://backend:8000` resolvendo o nome via DNS interno do Docker (`127.0.0.11`).
- `backend` (`python:3.12-slim`): corre como utilizador não-root na porta interna `8000`, tem o `locations.csv` montado em modo *read-only* e guarda a cache no volume nomeado `weather_cache`.

Como o frontend só usa URLs relativos (`/api/...`), está tudo na mesma origem e não há problemas de CORS. Os *timeouts* estão afinados para o backend responder primeiro: Open-Meteo ~17s, browser 25s e Nginx 30s.

# 12. Problemas comuns

- **Porta 8080 já está a ser usada:** muda `FRONTEND_PORT=8081` no `.env`.
- **Docker daemon não encontrado:** abre o Docker Desktop (ou corre `sudo systemctl start docker` no Linux).
- **Mudei o `index.html`, CSS ou JS mas o site continua igual:** o Nginx tem os ficheiros copiados dentro da imagem. Corre `docker compose build --no-cache && docker compose up -d` e faz `Ctrl + F5` no browser.
- **Mudei o CSV e não atualizou:** o CSV só é lido no arranque, faz `docker compose restart backend`.
- **Erro 502 na API:** verifica se o backend está de pé com `docker compose ps` e vê o erro em `docker compose logs backend`.
- **Erro 503 ou aviso amarelo:** a Open-Meteo não está acessível a partir do contentor ou está a falhar; espera 60s e volta a tentar.
- **Mapa cinzento ou sem ícones:** confirma se tens internet para aceder a `cdn.jsdelivr.net` e `tile.openstreetmap.org`.
- **`localhost:8000` não abre:** é normal, a porta do backend não está publicada. Usa `localhost:8080/api/...`.
- **Quero limpar a cache toda:** corre `docker compose down -v && docker compose up --build -d`.

# 13. Fontes de dados

- Tempo e qualidade do ar: [Open-Meteo](https://open-meteo.com/) (CC BY 4.0, limite gratuito de 10.000 chamadas/dia).
- Mapas: © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL).
- Coordenadas: pontos aproximados dos centros das cidades (WGS84, 4 casas decimais) reunidos para este trabalho.
- Bibliotecas: Leaflet (BSD-2-Clause), Leaflet.markercluster (MIT), Chart.js (MIT), FastAPI (MIT), Pandas (BSD-3-Clause), HTTPX (BSD-3-Clause) e Uvicorn (BSD-3-Clause).

# 14. Limitações

- Os dados da Open-Meteo vêm de modelos meteorológicos (intervalos de 15 min) e não de estações físicas locais, por isso nas serras ou ilhas pode haver diferenças.
- Só mostramos o estado atual (não há previsão nem histórico).
- Precisa de internet para a Open-Meteo, jsDelivr e OpenStreetMap.
- O backend corre com um único worker Uvicorn (a cache em memória e o lock assumem um processo).
- Pensado para correr localmente em HTTP, sem autenticação nem HTTPS.
- A validação das coordenadas em Portugal é um retângulo simples (rejeita Madrid, mas pode deixar passar um ponto no mar).
- As horas aparecem todas no fuso horário de Lisboa, incluindo os Açores.

# 15. O que foi pedido vs o que está feito

Estão cumpridos os requisitos base do projeto: Docker Compose com dois contentores (`frontend` e `backend`), backend Python com FastAPI, Pandas para limpeza e estatísticas, CSV real com coordenadas, API pública sem chave (Open-Meteo), cache JSON em volume Docker, tratamento de valores inválidos e em falta, endpoint `GET /api/data` com filtros (`category`, `district`, `min_temp`, `max_temp`, `refresh`), CORS configurado, frontend HTML/CSS/JS com mapa Leaflet e popups, filtragem dinâmica e Nginx como servidor estático e proxy reverso. Dos extras opcionais também incluímos os gráficos em Chart.js e o *marker clustering*.

# 16. Como testar

Depois de correr `docker compose up --build -d`, podes validar tudo rapidamente (no Windows PowerShell usa `curl.exe` e `NUL` em vez de `/dev/null`):

```bash
docker compose ps                                                       # ambos devem estar healthy
docker compose logs backend                                             # confirmar: 35 rows read, 30 valid, 5 rejected
curl -s http://localhost:8080/api/health                                # status ok, 30 localizações
curl -s -m 5 http://localhost:8000/api/health                           # deve falhar (porta fechada)
curl -s http://localhost:8080/api/data                                  # deve devolver count: 30
curl -s -w " %{http_code}\n" "http://localhost:8080/api/data?category=desert"  # deve dar 422
curl -s -D - -o /dev/null http://localhost:8080/api/data                # correr 2x, na 2ª deve ter x-cache: HIT
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://localhost:8080/api/data  # deve dar 403
```

No browser, abre `http://localhost:8080` e confirma que aparece o título **DETIGURO**, os 30 marcadores, os cartões, os gráficos e que ao filtrar por `Coastal` ou redimensionar para mobile (390 px) tudo se ajusta sem scroll horizontal.

# 17. Estado atual

Durante o desenvolvimento validámos a limpeza do CSV, os endpoints, os filtros, os erros 422, o ciclo da cache (e recuperação se o ficheiro estiver corrompido), a configuração do Nginx e o layout responsivo. Na máquina final convém confirmar o arranque completo com `docker compose up --build`, as chamadas diretas à Open-Meteo, o carregamento dos CDNs/tiles e o aspeto num telemóvel real.