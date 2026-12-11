#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Garimpo de ofertas públicas do Mercado Livre para o grupo "Achadinho".

Princípios de operação (leia antes de editar):

* Sem login de conta. O modo principal usa a **API oficial** do Mercado Livre
  com credenciais de aplicativo (``client_credentials``), que dão acesso apenas
  a dados públicos. O modo web continua disponível como fallback e não usa
  cookie nem sessão de usuário.
* Nada é enviado automaticamente. O robô imprime mensagens prontas no log e
  registra o que já viu em ``ja_enviados.json`` para não repetir oferta.
* Falha de rede, HTTP 403/429, token inválido ou página anti-bot ("acesse sua
  conta") não derrubam o workflow: o erro é logado, há fallback e o processo
  termina com código 0.

Uso:
    python garimpo.py                    # fonte auto (API se houver credenciais)
    python garimpo.py --fonte web        # força a página pública /ofertas
    python garimpo.py --fonte api        # força a API oficial
    python garimpo.py --dry-run          # não grava ja_enviados.json
    python garimpo.py --min-desconto 30  # filtro mais rígido
    python garimpo.py --min-nota 4.5     # só bem avaliados
    python garimpo.py --consulta notebook --consulta "air fryer"
    python garimpo.py --html ofertas.html  # testa com página salva no navegador
    python garimpo.py --sem-video        # não gera o vídeo da oferta
    python garimpo.py --afiliado-template "https://encurta/?u={url_codificada}"
    python garimpo.py --verbose          # log detalhado

Variáveis de ambiente (todas opcionais):
    MELI_CLIENT_ID           Client ID do aplicativo (API oficial)
    MELI_CLIENT_SECRET       Client Secret do aplicativo (API oficial)
    MELI_ACCESS_TOKEN        token pronto; dispensa client_id/secret
    MELI_SITE_ID             site da API (padrão: MLB)
    MELI_QUERIES             termos de busca separados por vírgula
    FONTE                    "auto", "api" ou "web" (padrão: auto)
    MIN_DESCONTO             desconto mínimo em % (padrão: 20)
    MIN_NOTA                 nota mínima de 0 a 5 (padrão: 0 = desligado)
    ORDENAR                  "desconto" ou "nota" (padrão: desconto)
    MAX_OFERTAS_POR_RUN      limite de ofertas novas por execução (padrão: 10)
    MAX_CONSULTAS_API        buscas por execução na API (padrão: 10)
    MAX_AVALIACOES_API       notas consultadas por execução (padrão: 20)
    OFERTAS_URLS             URLs públicas separadas por vírgula (modo web)
    AFILIADO_TEMPLATE        template do link ({url}, {url_codificada}, {id})
    AFILIADOS_ARQUIVO        JSON {ID: link} (padrão: afiliados.json)
    AFILIADOS_JSON           mesmo JSON acima, direto no env (tem prioridade)
    ARQUIVO_URLS_AFILIADO    URLs novas para gerar links no painel (afiliar_urls.txt)
    GERAR_VIDEO              "0" desliga o vídeo vertical (padrão: 1)
    PASTA_VIDEO              pasta dos mp4/txt (padrão: ofertas_video)
    ARQUIVO_ENVIADOS         caminho do JSON de controle (padrão: ja_enviados.json)
    ARQUIVO_SAIDA            caminho do relatório textual (padrão: ultimas_ofertas.txt)
    TIMEOUT_SEGUNDOS         timeout de cada requisição (padrão: 25)
"""

from __future__ import annotations

import argparse
import io
import json
import logging
import os
import random
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup, Tag

# --------------------------------------------------------------------------- #
# Configuração
# --------------------------------------------------------------------------- #

GRUPO = "Achadinho"
PLACEHOLDER_AFILIADO = "[COLE_SEU_LINK_AFILIADO]"

URL_OFERTAS_PADRAO = "https://www.mercadolivre.com.br/ofertas"
ARQUIVO_ENVIADOS_PADRAO = Path("ja_enviados.json")
ARQUIVO_SAIDA_PADRAO = Path("ultimas_ofertas.txt")
AFILIADOS_ARQUIVO_PADRAO = Path("afiliados.json")
ARQUIVO_URLS_AFILIADO_PADRAO = Path("afiliar_urls.txt")
PASTA_VIDEO_PADRAO = Path("ofertas_video")

# Vídeo vertical curto (9:16), gerado a partir das fotos do anúncio.
VIDEO_LARGURA = 1080
VIDEO_ALTURA = 1920
VIDEO_DURACAO_POR_IMAGEM = 2.6
VIDEO_MAX_IMAGENS_PADRAO = 2
VIDEO_FPS = 30
GERAR_VIDEO_PADRAO = os.getenv("GERAR_VIDEO", "1").strip().lower() not in {
    "0",
    "false",
    "nao",
    "não",
    "off",
    "no",
}

FONTES_VIDEO = (
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
)

API_BASE = "https://api.mercadolibre.com"
API_TOKEN_URL = f"{API_BASE}/oauth/token"
SITE_API_PADRAO = "MLB"
FONTE_PADRAO = "auto"
MAX_RESULTADOS_API_PADRAO = 50
MAX_DETALHES_CATALOGO_POR_TERMO = 3

# Termos usados na busca oficial quando MELI_QUERIES não é configurado.
CONSULTAS_API_PADRAO = (
    "celular",
    "notebook",
    "smart tv",
    "fone bluetooth",
    "air fryer",
    "tênis",
    "perfume",
    "creatina",
    "robô aspirador",
    "cafeteira",
    "monitor",
    "cadeira gamer",
)

DESCONTO_MINIMO_PADRAO = 20.0
MAX_OFERTAS_POR_RUN_PADRAO = 10
MAX_CONSULTAS_API_PADRAO = 10
MAX_AVALIACOES_API_PADRAO = 20
TIMEOUT_PADRAO = 25
TENTATIVAS_PADRAO = 3

TITULO_MAXIMO = 120

USER_AGENTS = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) "
    "Gecko/20100101 Firefox/133.0",
)

CABECALHOS_BASE = {
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,"
        "image/avif,image/webp,*/*;q=0.8"
    ),
    "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Sec-CH-UA": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
    "Sec-CH-UA-Mobile": "?0",
    "Sec-CH-UA-Platform": '"Windows"',
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "DNT": "1",
}

# Cards de oferta usados pela página pública /ofertas e pela busca (fallback).
SELETORES_CARD_ESPECIFICOS = (
    "li.promotion-item",
    "div.promotion-item",
    "li.ui-search-layout__item",
    "div.poly-card",
)
SELETOR_CARD_GENERICO = "div.andes-card"

# Sinaliza página de verificação anti-bot ("Olá! Para continuar, acesse sua conta").
SINAIS_BLOQUEIO = (
    "/gz/account-verification",
    "suspicious_traffic",
    "acesse sua conta",
    "account-verification",
)

# Sinaliza o desafio JavaScript/proof-of-work ("This page requires JavaScript").
SINAIS_DESAFIO_JS = (
    "requires javascript to work",
    "micro-landing-container",
    '"isbot":true',
    '"isbot": true',
)

RE_NOTA_ACESSIVEL = re.compile(
    r"classifica[çc][ãa]o\s*(\d(?:[.,]\d)?)\s*de\s*5", re.IGNORECASE
)
RE_VENDIDOS = re.compile(
    r"(?:mais de\s*)?([\d.,]+)\s*(milh[õo]es|milh[ãa]o|mil)?\s*"
    r"(?:produtos\s+)?vendidos",
    re.IGNORECASE,
)

RE_ID_PRODUTO = re.compile(r"\bMLB-?(\d{6,})\b", re.IGNORECASE)
RE_PERCENTUAL = re.compile(r"(\d{1,3})\s*%")
RE_PERCENTUAL_DESCONTO = re.compile(
    r"(\d{1,3})\s*%\s*(?:OFF|off|de\s+desconto)", re.IGNORECASE
)
RE_LINK_PROIBIDO = ("/social/", "/gz/", "/jms/", "/noindex", "/ofertas", "click1.")

logger = logging.getLogger("garimpo")


# --------------------------------------------------------------------------- #
# Modelo de dados
# --------------------------------------------------------------------------- #


@dataclass
class Oferta:
    """Uma oferta pública normalizada."""

    id: str
    titulo: str
    preco: float
    preco_original: float | None
    desconto: float
    url: str
    nota: float | None = None
    vendidos: int | None = None
    # ID usado só para consultar avaliações (pode diferir do ID de dedupe).
    id_avaliacao: str | None = None
    # URLs das fotos do produto (usadas para montar o vídeo da oferta).
    imagens: list[str] = field(default_factory=list)

    def como_registro(self) -> dict[str, Any]:
        """Formato guardado em ja_enviados.json."""
        return {
            "titulo": self.titulo,
            "preco": self.preco,
            "preco_original": self.preco_original,
            "desconto": round(self.desconto, 1),
            "url": self.url,
            "nota": self.nota,
            "vendidos": self.vendidos,
            "registrado_em": agora_iso(),
        }


class FalhaRede(RuntimeError):
    """Erro de rede/HTTP que impediu a leitura da página."""


class PaginaBloqueada(FalhaRede):
    """A resposta veio da tela anti-bot do Mercado Livre."""


class FalhaAPI(FalhaRede):
    """Erro da API oficial (token, permissão, quota ou resposta inesperada)."""

    def __init__(self, mensagem: str, status: int | None = None) -> None:
        super().__init__(mensagem)
        self.status = status


# --------------------------------------------------------------------------- #
# Utilitários
# --------------------------------------------------------------------------- #


def agora_iso() -> str:
    """Data/hora UTC em ISO-8601, sem microssegundos."""
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def aviso_ci(mensagem: str) -> None:
    """Destaca um aviso na interface do GitHub Actions (quando aplicável)."""
    if os.getenv("GITHUB_ACTIONS") == "true":
        print(f"::warning::{mensagem}", flush=True)


def texto_limpo(elemento: Tag | None) -> str:
    """Texto de um elemento, com espaços normalizados."""
    if elemento is None:
        return ""
    return re.sub(r"\s+", " ", elemento.get_text(" ", strip=True)).strip()


def parse_preco(bruto: Any) -> float | None:
    """Converte 'R$ 1.299,90', '1299.9' ou 1299.9 em float (pt-BR)."""
    if bruto is None:
        return None
    if isinstance(bruto, (int, float)):
        return round(float(bruto), 2)

    valor = str(bruto).replace("R$", " ").replace("\xa0", " ")
    valor = re.sub(r"[^\d.,]", "", valor).strip(".,")
    if not valor:
        return None

    if "," in valor:  # formato brasileiro: 1.299,90
        valor = valor.replace(".", "").replace(",", ".")
    elif valor.count(".") >= 1 and len(valor.split(".")[-1]) == 3:
        valor = valor.replace(".", "")  # 1.299 -> 1299

    try:
        return round(float(valor), 2)
    except ValueError:
        return None


def formatar_preco(valor: float | None) -> str:
    """Formata 1299.9 como 'R$ 1.299,90'."""
    if valor is None:
        return "-"
    inteiro, _, centavos = f"{valor:.2f}".partition(".")
    milhares = f"{int(inteiro):,}".replace(",", ".")
    return f"R$ {milhares},{centavos}"


def normalizar_url(url: str) -> str:
    """Remove fragmento/parâmetros de rastreio mantendo o link do produto."""
    url = (url or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    if url.startswith("/"):
        url = "https://www.mercadolivre.com.br" + url
    return url.split("#", 1)[0].split("?", 1)[0].rstrip("/")


def extrair_id_produto(url: str) -> str | None:
    """Extrai o ID MLB do link; usa hash estável do link como plano B."""
    achado = RE_ID_PRODUTO.search(url or "")
    if achado:
        return f"MLB{achado.group(1)}"
    if not url:
        return None
    import hashlib

    return "url-" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def percentual_de(texto: str) -> float | None:
    achado = RE_PERCENTUAL.search(texto or "")
    if not achado:
        return None
    valor = float(achado.group(1))
    return valor if 0 < valor < 100 else None


def percentual_com_contexto(texto: str) -> float | None:
    achado = RE_PERCENTUAL_DESCONTO.search(texto or "")
    if not achado:
        return None
    valor = float(achado.group(1))
    return valor if 0 < valor < 100 else None


def numero_abreviado(valor: str, escala: str | None = None) -> int | None:
    """Converte '10mil' ou '1,5 milhão' em inteiro."""
    try:
        base = float((valor or "").replace(".", "").replace(",", "."))
    except ValueError:
        return None
    multiplicador = {
        "mil": 1_000,
        "milhao": 1_000_000,
        "milhão": 1_000_000,
        "milhoes": 1_000_000,
        "milhões": 1_000_000,
    }.get((escala or "").lower(), 1)
    return int(base * multiplicador)


def formatar_vendidos(quantidade: int | None) -> str:
    if not quantidade:
        return ""
    if quantidade >= 1_000_000:
        texto = f"{quantidade / 1_000_000:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{texto} mi+"
    if quantidade >= 1_000:
        texto = f"{quantidade / 1_000:.1f}".rstrip("0").rstrip(".").replace(".", ",")
        return f"{texto} mil+"
    return str(quantidade)


# --------------------------------------------------------------------------- #
# Persistência de ja_enviados.json
# --------------------------------------------------------------------------- #


def carregar_enviados(caminho: Path | str = ARQUIVO_ENVIADOS_PADRAO) -> dict[str, Any]:
    """Carrega o controle de ofertas já processadas.

    Aceita o formato atual (dicionário com a chave ``ofertas``) e também
    versões antigas (lista simples de IDs), sem quebrar a execução.
    """
    caminho = Path(caminho)
    vazio = {
        "versao": 1,
        "grupo": GRUPO,
        "atualizado_em": None,
        "total": 0,
        "ofertas": {},
        "pendentes": {},
    }

    if not caminho.exists():
        logger.info("Controle %s não existe; começando do zero.", caminho)
        return vazio

    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as erro:
        logger.warning("Não foi possível ler %s (%s). Recomeçando.", caminho, erro)
        return vazio

    if isinstance(dados, list):  # formato antigo: ["MLB123", ...]
        registros = {
            str(item): {"url": None, "registrado_em": None}
            for item in dados
            if item
        }
        return {**vazio, "ofertas": registros, "total": len(registros)}

    if not isinstance(dados, dict):
        logger.warning("Formato inesperado em %s. Recomeçando.", caminho)
        return vazio

    ofertas = dados.get("ofertas")
    if isinstance(ofertas, list):
        registros = {
            str(item): {"url": None, "registrado_em": None}
            for item in ofertas
            if item
        }
    elif isinstance(ofertas, dict):
        registros = ofertas
    else:
        registros = {}

    dados["ofertas"] = registros
    dados.setdefault("versao", 1)
    dados.setdefault("grupo", GRUPO)
    dados.setdefault("pendentes", {})
    dados["total"] = len(registros)
    return dados


def salvar_enviados(
    caminho: Path | str, dados: dict[str, Any], dry_run: bool = False
) -> bool:
    """Grava o controle de forma atômica. Retorna True se o arquivo mudou."""
    caminho = Path(caminho)
    dados = dict(dados)
    dados["total"] = len(dados.get("ofertas") or {})

    novo = json.dumps(dados, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    anterior = ""
    if caminho.exists():
        try:
            anterior = caminho.read_text(encoding="utf-8")
        except OSError:
            anterior = ""

    if novo == anterior:
        logger.debug("Nenhuma mudança em %s.", caminho)
        return False

    if dry_run:
        logger.info("[dry-run] %s não foi gravado.", caminho)
        return False

    temporario = caminho.with_suffix(caminho.suffix + ".tmp")
    temporario.write_text(novo, encoding="utf-8")
    temporario.replace(caminho)
    logger.info("Controle atualizado: %s (%d ofertas).", caminho, dados["total"])
    return True


# --------------------------------------------------------------------------- #
# Busca pública
# --------------------------------------------------------------------------- #


def criar_sessao() -> requests.Session:
    sessao = requests.Session()
    sessao.headers.update(CABECALHOS_BASE)
    # Proxies do ambiente (HTTPS_PROXY etc.) são respeitados por padrão.
    sessao.trust_env = True
    return sessao


def _requisitar(
    sessao: requests.Session,
    url: str,
    timeout: int = TIMEOUT_PADRAO,
    tentativas: int = TENTATIVAS_PADRAO,
) -> requests.Response:
    """GET público com retentativas e backoff exponencial."""
    ultimo_erro: Exception | None = None

    for tentativa in range(1, tentativas + 1):
        cabecalhos = {"User-Agent": random.choice(USER_AGENTS)}
        try:
            resposta = sessao.get(
                url, headers=cabecalhos, timeout=(10, timeout), allow_redirects=True
            )
        except requests.RequestException as erro:
            ultimo_erro = erro
            espera = min(2**tentativa, 10) + random.random()
            logger.warning(
                "Rede falhou (%d/%d) em %s: %s. Retentando em %.1fs.",
                tentativa,
                tentativas,
                url,
                erro,
                espera,
            )
            time.sleep(espera)
            continue

        if resposta.status_code in (403, 429):
            if tentativa < tentativas:
                espera = float(resposta.headers.get("Retry-After", 0) or 0)
                espera = espera or min(2**tentativa, 15) + random.random()
                logger.warning(
                    "HTTP %d em %s (%d/%d). Retentando em %.1fs.",
                    resposta.status_code,
                    url,
                    tentativa,
                    tentativas,
                    espera,
                )
                time.sleep(espera)
                continue
            raise PaginaBloqueada(f"HTTP {resposta.status_code} em {url}")

        if resposta.status_code >= 500:
            ultimo_erro = FalhaRede(f"HTTP {resposta.status_code} em {url}")
            if tentativa < tentativas:
                espera = min(2**tentativa, 10) + random.random()
                logger.warning(
                    "Servidor instável (%d) em %s. Retentando em %.1fs.",
                    resposta.status_code,
                    url,
                    espera,
                )
                time.sleep(espera)
                continue
            break

        if resposta.status_code >= 400:
            raise FalhaRede(f"HTTP {resposta.status_code} em {url}")

        return resposta

    raise FalhaRede(f"Falha ao acessar {url}: {ultimo_erro or 'sem resposta'}")


def _parece_desafio_js(html: str) -> bool:
    """Detecta o desafio 'This page requires JavaScript' (proof-of-work)."""
    alvo = (html or "").lower()
    return any(sinal in alvo for sinal in SINAIS_DESAFIO_JS)


def _parece_bloqueio(status: int, url_final: str, html: str) -> bool:
    """Detecta a tela anti-bot que o Mercado Livre mostra para IPs de nuvem."""
    if status in (401, 403, 429):
        return True
    alvo = f"{url_final}\n{html[:60000]}".lower()
    if any(sinal in alvo for sinal in SINAIS_BLOQUEIO):
        return True
    return _parece_desafio_js(html)


def _motivo_bloqueio(html: str, url_final: str) -> str:
    if _parece_desafio_js(html):
        return (
            "desafio JavaScript/proof-of-work (a página só renderiza ofertas "
            "com navegador real)"
        )
    if "acesse sua conta" in (html or "").lower():
        return 'tela "acesse sua conta" (tráfego anônimo sinalizado)'
    return f"página de verificação anti-bot ({url_final})"


def extrair_ofertas_de_html(html: str, origem: str = "html") -> list[Oferta]:
    """Extrai ofertas de um HTML já baixado (ou salvo pelo navegador)."""
    sopa = BeautifulSoup(html, "html.parser")

    ofertas = _deduplicar(_extrair_dos_cards(sopa) + _extrair_do_json_ld(sopa))
    if not ofertas:
        logger.info("Cards não reconhecidos em %s; tentando fallback por links.", origem)
        ofertas = _deduplicar(_extrair_dos_links(sopa))

    logger.info("Página %s -> %d ofertas lidas.", origem, len(ofertas))
    return ofertas


def _ofertas_de_arquivo(caminho: Path) -> list[Oferta]:
    """Lê um HTML salvo manualmente (útil para testar sem rede)."""
    try:
        html = caminho.read_text(encoding="utf-8", errors="replace")
    except OSError as erro:
        raise FalhaRede(f"não foi possível ler {caminho}: {erro}") from erro

    if _parece_bloqueio(200, str(caminho), html):
        raise PaginaBloqueada(
            f"{caminho} contém {_motivo_bloqueio(html, str(caminho))}, não ofertas."
        )
    return extrair_ofertas_de_html(html, origem=str(caminho))


def buscar_ofertas(
    sessao: requests.Session,
    url: str = URL_OFERTAS_PADRAO,
    timeout: int = TIMEOUT_PADRAO,
    tentativas: int = TENTATIVAS_PADRAO,
) -> list[Oferta]:
    """Baixa uma página pública de ofertas e devolve as ofertas encontradas."""
    resposta = _requisitar(sessao, url, timeout=timeout, tentativas=tentativas)

    if _parece_bloqueio(resposta.status_code, resposta.url, resposta.text):
        raise PaginaBloqueada(
            f"{_motivo_bloqueio(resposta.text, resposta.url)} "
            f"(HTTP {resposta.status_code}, URL final: {resposta.url})"
        )

    return extrair_ofertas_de_html(resposta.text, origem=url)


# --------------------------------------------------------------------------- #
# API oficial (client_credentials) — dados públicos, sem login de conta
# --------------------------------------------------------------------------- #


def _credenciais_api() -> tuple[str, str, str]:
    """Lê token/app das variáveis de ambiente. Nada é gravado em disco."""
    return (
        os.getenv("MELI_ACCESS_TOKEN", "").strip(),
        os.getenv("MELI_CLIENT_ID", "").strip(),
        os.getenv("MELI_CLIENT_SECRET", "").strip(),
    )


def fonte_api_disponivel() -> bool:
    """True quando há token pronto ou Client ID + Secret configurados."""
    token, client_id, client_secret = _credenciais_api()
    return bool(token or (client_id and client_secret))


def obter_token_api(
    sessao: requests.Session,
    timeout: int = TIMEOUT_PADRAO,
    tentativas: int = TENTATIVAS_PADRAO,
) -> str:
    """Obtém um token de aplicativo via ``client_credentials``.

    O token fica apenas em memória durante a execução; nunca é logado nem
    gravado em ``ja_enviados.json``.
    """
    token, client_id, client_secret = _credenciais_api()
    if token:
        logger.info("API oficial: usando MELI_ACCESS_TOKEN fornecido.")
        return token

    if not (client_id and client_secret):
        raise FalhaAPI(
            "credenciais ausentes: defina MELI_CLIENT_ID e MELI_CLIENT_SECRET "
            "(aplicativo do Mercado Livre) ou MELI_ACCESS_TOKEN."
        )

    logger.info("API oficial: obtendo token com client_credentials.")
    formulario = {
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": client_secret,
    }
    ultimo_erro: Exception | None = None

    for tentativa in range(1, tentativas + 1):
        try:
            resposta = sessao.post(
                API_TOKEN_URL,
                data=formulario,
                headers={"Accept": "application/json"},
                timeout=(10, timeout),
            )
        except requests.RequestException as erro:
            ultimo_erro = erro
            espera = min(2**tentativa, 10) + random.random()
            logger.warning(
                "Token: rede falhou (%d/%d): %s. Retentando em %.1fs.",
                tentativa,
                tentativas,
                erro,
                espera,
            )
            time.sleep(espera)
            continue

        if resposta.status_code == 200:
            try:
                corpo = resposta.json()
            except ValueError as erro:
                raise FalhaAPI("token: resposta não-JSON da API.") from erro
            token = str((corpo or {}).get("access_token") or "").strip()
            if token:
                logger.info("API oficial: token obtido (válido por alguns horas).")
                return token
            raise FalhaAPI("token: resposta sem 'access_token'.")

        if resposta.status_code in (400, 401, 403):
            raise FalhaAPI(
                f"token recusado (HTTP {resposta.status_code}): confira "
                "MELI_CLIENT_ID/MELI_CLIENT_SECRET e se o aplicativo está ativo.",
                status=resposta.status_code,
            )

        if resposta.status_code == 429 or resposta.status_code >= 500:
            ultimo_erro = FalhaAPI(f"HTTP {resposta.status_code} ao obter token")
            if tentativa < tentativas:
                espera = min(2**tentativa, 15) + random.random()
                logger.warning(
                    "Token: HTTP %d (%d/%d). Retentando em %.1fs.",
                    resposta.status_code,
                    tentativa,
                    tentativas,
                    espera,
                )
                time.sleep(espera)
                continue
            break

        raise FalhaAPI(
            f"token: HTTP {resposta.status_code} inesperado.", status=resposta.status_code
        )

    raise FalhaAPI(f"não foi possível obter o token: {ultimo_erro or 'sem resposta'}")


def _requisitar_api(
    sessao: requests.Session,
    url: str,
    token: str,
    params: dict[str, Any] | None = None,
    timeout: int = TIMEOUT_PADRAO,
    tentativas: int = TENTATIVAS_PADRAO,
) -> Any:
    """GET autenticado na API, com retentativas e erros claros."""
    cabecalhos = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }
    ultimo_erro: Exception | None = None

    for tentativa in range(1, tentativas + 1):
        try:
            resposta = sessao.get(
                url,
                headers=cabecalhos,
                params=params,
                timeout=(10, timeout),
            )
        except requests.RequestException as erro:
            ultimo_erro = erro
            espera = min(2**tentativa, 10) + random.random()
            logger.warning(
                "API: rede falhou (%d/%d) em %s: %s. Retentando em %.1fs.",
                tentativa,
                tentativas,
                url,
                erro,
                espera,
            )
            time.sleep(espera)
            continue

        if resposta.status_code == 200:
            try:
                return resposta.json()
            except ValueError as erro:
                raise FalhaAPI(f"{url}: resposta não-JSON da API.") from erro

        if resposta.status_code == 401:
            raise FalhaAPI(
                "token recusado (HTTP 401); configure um app/token válido.",
                status=401,
            )
        if resposta.status_code == 403:
            raise FalhaAPI(
                "acesso negado (HTTP 403); o app pode não ter permissão "
                "para este endpoint.",
                status=403,
            )
        if resposta.status_code == 404:
            raise FalhaAPI(f"recurso não encontrado (HTTP 404): {url}", status=404)

        if resposta.status_code == 429 or resposta.status_code >= 500:
            ultimo_erro = FalhaAPI(f"HTTP {resposta.status_code} em {url}")
            if tentativa < tentativas:
                espera = min(2**tentativa, 15) + random.random()
                logger.warning(
                    "API: HTTP %d em %s (%d/%d). Retentando em %.1fs.",
                    resposta.status_code,
                    url,
                    tentativa,
                    tentativas,
                    espera,
                )
                time.sleep(espera)
                continue
            break

        raise FalhaAPI(
            f"HTTP {resposta.status_code} em {url}", status=resposta.status_code
        )

    raise FalhaAPI(f"falha ao acessar {url}: {ultimo_erro or 'sem resposta'}")


def _api_resultados(dados: Any) -> list[dict[str, Any]]:
    """Extrai a lista de resultados de respostas de busca da API."""
    if isinstance(dados, list):
        return [item for item in dados if isinstance(item, dict)]
    if isinstance(dados, dict):
        resultados = dados.get("results")
        if isinstance(resultados, list):
            return [item for item in resultados if isinstance(item, dict)]
        if isinstance(resultados, dict):
            return [resultados]
    return []


def _imagens_api(origem: Any) -> list[str]:
    """Normaliza fotos vindas da API (string, lista ou lista de dicts)."""
    urls: list[str] = []
    if isinstance(origem, str):
        urls.append(origem)
    elif isinstance(origem, list):
        for valor in origem:
            if isinstance(valor, str):
                urls.append(valor)
            elif isinstance(valor, dict):
                urls.append(str(valor.get("secure_url") or valor.get("url") or ""))
    vistos: set[str] = set()
    saida: list[str] = []
    for url in urls:
        if url.startswith("http") and url not in vistos:
            vistos.add(url)
            saida.append(url)
    return saida[:4]


def _api_oferta(
    identificador: Any,
    titulo: Any,
    preco_bruto: Any,
    original_bruto: Any,
    url_bruta: Any,
    vendidos_bruto: Any = None,
    id_avaliacao: Any = None,
    imagens_bruto: Any = None,
) -> Oferta | None:
    """Normaliza um item/produto da API no mesmo modelo usado pelo modo web."""
    titulo = re.sub(r"\s+", " ", str(titulo or "")).strip()
    preco = parse_preco(preco_bruto)
    original = parse_preco(original_bruto)
    url = normalizar_url(str(url_bruta or ""))

    identificador = str(identificador or "").strip()
    if not identificador and url:
        identificador = extrair_id_produto(url) or ""
    if not url and identificador:
        url = f"https://www.mercadolivre.com.br/p/{identificador}"

    if not titulo or not preco or not identificador or not _link_produto_valido(url):
        return None

    if original is not None and original <= preco:
        original = None
    desconto = round((1 - preco / original) * 100, 1) if original else 0.0

    try:
        vendidos = int(vendidos_bruto) if vendidos_bruto else None
    except (TypeError, ValueError):
        vendidos = None

    id_avaliacao = str(id_avaliacao or "").strip() or None

    return Oferta(
        id=identificador,
        titulo=titulo[:TITULO_MAXIMO],
        preco=preco,
        preco_original=original,
        desconto=desconto,
        url=url,
        nota=None,
        vendidos=vendidos if vendidos and vendidos > 0 else None,
        id_avaliacao=id_avaliacao,
        imagens=_imagens_api(imagens_bruto),
    )


def _item_para_oferta(item: dict[str, Any]) -> Oferta | None:
    if not isinstance(item, dict):
        return None
    if str(item.get("status") or "").lower() in {
        "closed",
        "paused",
        "inactive",
        "under_review",
    }:
        return None
    # Quando o anúncio pertence ao catálogo, usa o ID do produto para que o
    # mesmo item não seja postado de novo ao alternar entre API e modo web.
    identificador = item.get("catalog_product_id") or item.get("id")
    return _api_oferta(
        identificador,
        item.get("title") or item.get("name"),
        item.get("price"),
        item.get("original_price"),
        item.get("permalink") or item.get("url"),
        item.get("sold_quantity"),
        id_avaliacao=item.get("id"),
        imagens_bruto=(
            item.get("pictures")
            or item.get("secure_thumbnail")
            or item.get("thumbnail")
        ),
    )


def _produto_para_oferta(produto: dict[str, Any]) -> Oferta | None:
    if not isinstance(produto, dict):
        return None
    if str(produto.get("status") or "").lower() in {
        "closed",
        "inactive",
        "under_review",
    }:
        return None

    vencedor = produto.get("buy_box_winner")
    if not isinstance(vencedor, dict):
        vencedor = {}

    identificador = produto.get("id") or vencedor.get("item_id")
    return _api_oferta(
        identificador,
        produto.get("name") or produto.get("title"),
        vencedor.get("price") or produto.get("price"),
        vencedor.get("original_price") or produto.get("original_price"),
        produto.get("permalink") or vencedor.get("permalink"),
        vencedor.get("sold_quantity") or produto.get("sold_quantity"),
        id_avaliacao=vencedor.get("item_id") or produto.get("id"),
        imagens_bruto=(
            produto.get("pictures")
            or produto.get("thumbnail")
            or vencedor.get("thumbnail")
        ),
    )


def _buscar_api_itens(
    sessao: requests.Session,
    token: str,
    termo: str,
    site_id: str,
    limite: int,
    timeout: int,
) -> list[Oferta]:
    dados = _requisitar_api(
        sessao,
        f"{API_BASE}/sites/{site_id}/search",
        token,
        params={"q": termo, "limit": limite},
        timeout=timeout,
    )
    return [
        oferta
        for oferta in (_item_para_oferta(item) for item in _api_resultados(dados))
        if oferta
    ]


def _buscar_api_catalogo(
    sessao: requests.Session,
    token: str,
    termo: str,
    site_id: str,
    limite: int,
    timeout: int,
) -> list[Oferta]:
    dados = _requisitar_api(
        sessao,
        f"{API_BASE}/products/search",
        token,
        params={"site_id": site_id, "q": termo, "limit": limite},
        timeout=timeout,
    )

    ofertas: list[Oferta] = []
    detalhes_buscados = 0

    for produto in _api_resultados(dados):
        oferta = _produto_para_oferta(produto)
        if oferta:
            ofertas.append(oferta)
            continue

        # Alguns resultados de busca trazem só id/nome, sem o buy box.
        # Busca o detalhe de poucos produtos por termo para não estourar quota.
        identificador = str(produto.get("id") or "").strip()
        if not identificador or detalhes_buscados >= MAX_DETALHES_CATALOGO_POR_TERMO:
            continue
        detalhes_buscados += 1
        try:
            detalhe = _requisitar_api(
                sessao,
                f"{API_BASE}/products/{identificador}",
                token,
                timeout=timeout,
            )
        except FalhaAPI as erro:
            logger.debug("Detalhe do produto %s indisponível: %s", identificador, erro)
            continue
        if isinstance(detalhe, dict):
            oferta = _produto_para_oferta(detalhe)
            if oferta:
                ofertas.append(oferta)

    return ofertas


def buscar_ofertas_api(
    sessao: requests.Session,
    token: str,
    consultas: Iterable[str],
    site_id: str = SITE_API_PADRAO,
    limite: int = MAX_RESULTADOS_API_PADRAO,
    timeout: int = TIMEOUT_PADRAO,
) -> tuple[list[Oferta], int, int]:
    """Busca ofertas na API oficial.

    Tenta ``/sites/{site}/search`` e, se o app não tiver acesso a esse endpoint,
    cai para ``/products/search`` (catálogo). Devolve
    ``(ofertas, buscas_ok, falhas)``.
    """
    ofertas: list[Oferta] = []
    consultas = [c for c in consultas if str(c).strip()]
    buscas_ok = 0
    falhas = 0
    modalidade = "itens"
    indice = 0
    ja_tentou = False

    while indice < len(consultas):
        termo = consultas[indice]
        if ja_tentou:
            time.sleep(random.uniform(0.2, 0.5))
        ja_tentou = True

        try:
            if modalidade == "itens":
                encontradas = _buscar_api_itens(
                    sessao, token, termo, site_id, limite, timeout
                )
            else:
                encontradas = _buscar_api_catalogo(
                    sessao, token, termo, site_id, limite, timeout
                )
        except FalhaAPI as erro:
            falhas += 1
            logger.warning('API %s: busca por "%s" falhou: %s', modalidade, termo, erro)

            if erro.status in (401, 403, 404) and modalidade == "itens":
                modalidade = "catalogo"
                logger.warning(
                    "Busca de itens indisponível; tentando o catálogo "
                    "(/products/search) com os mesmos termos."
                )
                continue  # repete o mesmo termo no catálogo

            if erro.status in (401, 403, 404):
                logger.warning("API oficial sem acesso aos endpoints de busca; parando.")
                break

            indice += 1
            continue

        buscas_ok += 1
        ofertas.extend(encontradas)
        logger.info('API %s: "%s" -> %d oferta(s).', modalidade, termo, len(encontradas))
        indice += 1

    return _deduplicar(ofertas), buscas_ok, falhas


def _avaliacao_api(
    sessao: requests.Session,
    token: str,
    item_id: str,
    timeout: int = TIMEOUT_PADRAO,
) -> float | None:
    """Consulta a nota média no endpoint de avaliações (item ou produto)."""
    for recurso in ("item", "product"):
        try:
            dados = _requisitar_api(
                sessao,
                f"{API_BASE}/reviews/{recurso}/{item_id}",
                token,
                params={"limit": 1},
                timeout=timeout,
            )
        except FalhaAPI as erro:
            if erro.status == 404:
                continue  # tenta o outro tipo de recurso
            raise

        if not isinstance(dados, dict):
            return None

        nota = parse_preco(dados.get("rating_average"))
        if nota is None:
            avaliacoes = dados.get("reviews")
            if isinstance(avaliacoes, list):
                notas = [
                    parse_preco(avaliacao.get("rate"))
                    for avaliacao in avaliacoes
                    if isinstance(avaliacao, dict)
                ]
                notas = [n for n in notas if n is not None]
                if notas:
                    nota = sum(notas) / len(notas)

        if nota is not None and 0 < nota <= 5:
            return round(float(nota), 1)
        return None  # endpoint respondeu, mas o anúncio não tem avaliações

    return None


def enriquecer_avaliacoes_api(
    sessao: requests.Session,
    token: str,
    ofertas: Iterable[Oferta],
    desconto_minimo: float = DESCONTO_MINIMO_PADRAO,
    enviados: dict[str, Any] | None = None,
    limite: int = MAX_AVALIACOES_API_PADRAO,
    timeout: int = TIMEOUT_PADRAO,
) -> tuple[int, int]:
    """Preenche a nota das ofertas candidatas consultando ``/reviews``.

    Consulta no máximo ``limite`` anúncios, priorizando os maiores descontos e
    ignorando o que já foi enviado ou está abaixo do desconto mínimo. Devolve
    ``(quantidade_com_nota, falhas)``.
    """
    ja_vistas = (enviados or {}).get("ofertas") or {}
    candidatas = [
        oferta
        for oferta in ofertas
        if oferta.id not in ja_vistas
        and oferta.nota is None
        and oferta.desconto + 1e-9 >= desconto_minimo
    ]
    candidatas.sort(key=lambda oferta: -oferta.desconto)
    candidatas = candidatas[: max(limite, 0)]

    com_nota = 0
    falhas = 0

    for indice, oferta in enumerate(candidatas):
        if indice:
            time.sleep(random.uniform(0.15, 0.35))
        alvo_avaliacao = oferta.id_avaliacao or oferta.id
        try:
            nota = _avaliacao_api(sessao, token, alvo_avaliacao, timeout=timeout)
        except FalhaAPI as erro:
            falhas += 1
            logger.debug("Nota indisponível para %s: %s", alvo_avaliacao, erro)
            if erro.status in (401, 403):
                falhas += len(candidatas) - indice - 1
                logger.warning(
                    "Endpoint de avaliações sem permissão para o app; "
                    "seguindo sem notas."
                )
                break
            continue
        except Exception as erro:  # avaliação nunca derruba a varredura
            falhas += 1
            logger.debug("Erro ao consultar nota de %s: %s", oferta.id, erro)
            continue

        if nota is not None:
            oferta.nota = nota
            com_nota += 1

    logger.info(
        "Notas via API: %d anúncio(s) consultado(s), %d com nota, %d falha(s).",
        len(candidatas),
        com_nota,
        falhas,
    )
    return com_nota, falhas


def _deduplicar(ofertas: Iterable[Oferta]) -> list[Oferta]:
    """Mantém uma oferta por ID, preferindo o menor preço quando repetir."""
    unicas: dict[str, Oferta] = {}
    for oferta in ofertas:
        atual = unicas.get(oferta.id)
        if atual is None or oferta.preco < atual.preco:
            unicas[oferta.id] = oferta
    return list(unicas.values())


def _link_produto_valido(href: str) -> bool:
    if not href or "mercadolivre.com.br" not in href:
        return False
    minusculo = href.lower()
    if any(proibido in minusculo for proibido in RE_LINK_PROIBIDO):
        return False
    return bool(RE_ID_PRODUTO.search(href))


def _link_do_card(card: Tag) -> str | None:
    seletores = (
        "a.promotion-item__link-container",
        "a.poly-component__title",
        "h2 a",
        "a[href]",
    )
    for seletor in seletores:
        for link in card.select(seletor):
            href = link.get("href") or ""
            if _link_produto_valido(href):
                return normalizar_url(href)
    return None


def _preco_do_amount(elemento: Tag) -> float | None:
    fracao = elemento.select_one(".andes-money-amount__fraction")
    if fracao:
        bruto = texto_limpo(fracao).replace(".", "")
        centavos = elemento.select_one(".andes-money-amount__cents")
        if centavos:
            bruto = f"{bruto},{texto_limpo(centavos)}"
        return parse_preco(bruto)

    rotulo = elemento.get("aria-label") or ""
    if rotulo:
        return parse_preco(rotulo)
    return parse_preco(texto_limpo(elemento))


def _preco_atual(card: Tag) -> float | None:
    preferidos = (
        ".promotion-item__price .andes-money-amount",
        ".poly-price__current .andes-money-amount",
        ".ui-search-price__second-line .andes-money-amount",
    )
    for seletor in preferidos:
        elemento = card.select_one(seletor)
        if elemento:
            preco = _preco_do_amount(elemento)
            if preco:
                return preco

    for elemento in card.select(".andes-money-amount"):
        classes = " ".join(elemento.get("class") or []).lower()
        if "previous" in classes or "installment" in classes:
            continue
        preco = _preco_do_amount(elemento)
        if preco:
            return preco
    return None


def _preco_original(card: Tag) -> float | None:
    seletores = (
        ".andes-money-amount--previous",
        "s.andes-money-amount",
        "del .andes-money-amount",
        ".promotion-item__price-and-discount s",
        "[class*='previous']",
    )
    for seletor in seletores:
        elemento = card.select_one(seletor)
        if elemento:
            preco = _preco_do_amount(elemento)
            if preco:
                return preco
    return None


def _desconto_do_card(card: Tag) -> float | None:
    seletores = (
        ".promotion-item__discount",
        ".andes-money-amount__discount",
        "[class*='discount']",
    )
    for seletor in seletores:
        elemento = card.select_one(seletor)
        if elemento:
            desconto = percentual_de(texto_limpo(elemento))
            if desconto:
                return desconto

    bloco = card.select_one(".promotion-item__price-and-discount") or card
    return percentual_com_contexto(texto_limpo(bloco))


def _titulo_do_card(card: Tag) -> str:
    for seletor in (
        ".promotion-item__title",
        ".poly-component__title",
        "h2",
        "h3",
        "[class*='title']",
    ):
        titulo = texto_limpo(card.select_one(seletor))
        if len(titulo) >= 8:
            return titulo

    imagem = card.select_one("img[alt]")
    if imagem:
        return texto_limpo(imagem.get("alt"))
    return ""


def _avaliacao_do_card(card: Tag) -> tuple[float | None, int | None]:
    """Lê nota (0-5) e quantidade de vendidos quando o card informa."""
    nota: float | None = None
    vendidos: int | None = None

    textos: list[str] = []
    for seletor in (
        ".andes-visually-hidden",
        ".poly-component__review-compacted",
        ".ui-search-reviews",
        "[class*='review']",
    ):
        elemento = card.select_one(seletor)
        if elemento:
            textos.append(texto_limpo(elemento))
    texto = " ".join(textos)

    achado = RE_NOTA_ACESSIVEL.search(texto)
    if achado:
        nota = float(achado.group(1).replace(",", "."))
    elif texto:
        # Formato compacto "4.9 | +10mil vendidos"
        inicial = re.match(r"(\d(?:[.,]\d)?)\b", texto)
        if inicial:
            nota = float(inicial.group(1).replace(",", "."))

    if nota is not None and not 0 < nota <= 5:
        nota = None

    achado = RE_VENDIDOS.search(texto)
    if achado:
        vendidos = numero_abreviado(achado.group(1), achado.group(2))

    return nota, vendidos


def _imagens_do_card(card: Tag) -> list[str]:
    """URLs das fotos do card, priorizando a imagem principal do produto."""
    urls: list[str] = []
    for seletor in ("img.poly-component__picture", "img[data-testid='picture']", "img"):
        for imagem in card.select(seletor):
            src = str(imagem.get("data-src") or imagem.get("src") or "").strip()
            if src.startswith("http") and ("mlstatic" in src or "mlcdn" in src):
                urls.append(src)
        if urls:
            break

    for source in card.select("source[srcset]"):
        for parte in str(source.get("srcset") or "").split(","):
            url = parte.strip().split(" ")[0]
            if url.startswith("http") and ("mlstatic" in url or "mlcdn" in url):
                urls.append(url)

    vistos: set[str] = set()
    saida: list[str] = []
    for url in urls:
        if url not in vistos:
            vistos.add(url)
            saida.append(url)
    return saida[:4]


def _oferta_do_card(card: Tag) -> Oferta | None:
    url = _link_do_card(card)
    if not url:
        return None

    identificador = extrair_id_produto(url)
    titulo = _titulo_do_card(card)
    preco = _preco_atual(card)
    original = _preco_original(card)
    desconto = _desconto_do_card(card)
    nota, vendidos = _avaliacao_do_card(card)

    if not identificador or not titulo or not preco:
        return None

    if not desconto and original and original > preco:
        desconto = round((1 - preco / original) * 100, 1)

    return Oferta(
        id=identificador,
        titulo=titulo[:TITULO_MAXIMO],
        preco=preco,
        preco_original=original,
        desconto=float(desconto or 0.0),
        url=url,
        nota=nota,
        vendidos=vendidos,
        imagens=_imagens_do_card(card),
    )


def _extrair_dos_cards(sopa: BeautifulSoup) -> list[Oferta]:
    cards: list[Tag] = []
    for seletor in SELETORES_CARD_ESPECIFICOS:
        cards.extend(sopa.select(seletor))
    if not cards:
        cards = sopa.select(SELETOR_CARD_GENERICO)

    ofertas = []
    for card in cards:
        try:
            oferta = _oferta_do_card(card)
        except Exception as erro:  # um card estranho não pode parar a varredura
            logger.debug("Card ignorado (%s).", erro)
            continue
        if oferta:
            ofertas.append(oferta)
    return ofertas


def _extrair_dos_links(sopa: BeautifulSoup) -> list[Oferta]:
    """Fallback: acha links de produto e sobe até um ancestral com preço."""
    ofertas = []
    for link in sopa.select("a[href]"):
        href = link.get("href") or ""
        if not _link_produto_valido(href):
            continue

        container: Tag = link
        for _ in range(4):
            if container.select_one(".andes-money-amount"):
                break
            if not isinstance(container.parent, Tag):
                break
            container = container.parent

        try:
            oferta = _oferta_do_card(container)
        except Exception as erro:
            logger.debug("Link ignorado (%s).", erro)
            continue
        if oferta:
            ofertas.append(oferta)
    return ofertas


def _percorrer_json(dado: Any) -> Iterable[dict[str, Any]]:
    if isinstance(dado, dict):
        yield dado
        for valor in dado.values():
            yield from _percorrer_json(valor)
    elif isinstance(dado, list):
        for valor in dado:
            yield from _percorrer_json(valor)


def _preco_do_offers(offers: Any) -> float | None:
    if isinstance(offers, list):
        precos = [p for p in (_preco_do_offers(item) for item in offers) if p]
        return min(precos) if precos else None
    if isinstance(offers, dict):
        for chave in ("price", "lowPrice", "highPrice"):
            preco = parse_preco(offers.get(chave))
            if preco:
                return preco
    return None


def _avaliacao_json_ld(item: dict[str, Any]) -> float | None:
    agregado = item.get("aggregateRating")
    if not isinstance(agregado, dict):
        return None
    nota = parse_preco(agregado.get("ratingValue"))
    if nota is not None and 0 < nota <= 5:
        return nota
    return None


def _imagens_json_ld(item: dict[str, Any]) -> list[str]:
    bruto = item.get("image")
    urls: list[str] = []
    if isinstance(bruto, str):
        urls.append(bruto)
    elif isinstance(bruto, list):
        for valor in bruto:
            if isinstance(valor, str):
                urls.append(valor)
            elif isinstance(valor, dict) and valor.get("url"):
                urls.append(str(valor["url"]))
    elif isinstance(bruto, dict) and bruto.get("url"):
        urls.append(str(bruto["url"]))
    return [url for url in urls if url.startswith("http")][:4]


def _oferta_do_json_ld(item: dict[str, Any]) -> Oferta | None:
    tipos = item.get("@type")
    tipos = [tipos] if isinstance(tipos, str) else (tipos or [])
    if "Product" not in tipos:
        return None

    titulo = re.sub(r"\s+", " ", str(item.get("name") or "")).strip()
    url_bruta = item.get("url") or item.get("@id") or ""
    url = normalizar_url(str(url_bruta))
    preco = _preco_do_offers(item.get("offers"))

    if not titulo or not preco or not _link_produto_valido(url):
        return None

    identificador = extrair_id_produto(url)
    if not identificador:
        return None

    return Oferta(
        id=identificador,
        titulo=titulo[:TITULO_MAXIMO],
        preco=preco,
        preco_original=None,
        desconto=0.0,
        url=url,
        nota=_avaliacao_json_ld(item),
        imagens=_imagens_json_ld(item),
    )


def _extrair_do_json_ld(sopa: BeautifulSoup) -> list[Oferta]:
    ofertas = []
    for script in sopa.select('script[type="application/ld+json"]'):
        try:
            dados = json.loads(script.string or script.get_text() or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for item in _percorrer_json(dados):
            try:
                oferta = _oferta_do_json_ld(item)
            except Exception as erro:
                logger.debug("JSON-LD ignorado (%s).", erro)
                continue
            if oferta:
                ofertas.append(oferta)
    return ofertas


def filtrar_ofertas(
    ofertas: Iterable[Oferta],
    desconto_minimo: float = DESCONTO_MINIMO_PADRAO,
    enviados: dict[str, Any] | None = None,
    nota_minima: float = 0.0,
    ordenar: str = "desconto",
) -> list[Oferta]:
    """Mantém ofertas inéditas, com preço válido, desconto e nota mínimos."""
    ja_vistas = set((enviados or {}).get("ofertas") or {})
    pendentes = (enviados or {}).get("pendentes") or {}
    if isinstance(pendentes, dict):
        ja_vistas.update(pendentes.keys())
    selecionadas: list[Oferta] = []
    ids: set[str] = set()

    for oferta in ofertas:
        if oferta.id in ja_vistas or oferta.id in ids:
            continue
        if not oferta.preco or oferta.preco <= 0:
            continue
        if oferta.desconto + 1e-9 < desconto_minimo:
            continue
        if nota_minima > 0 and (oferta.nota or 0.0) < nota_minima:
            continue
        selecionadas.append(oferta)
        ids.add(oferta.id)

    if ordenar == "nota":
        selecionadas.sort(key=lambda o: (-(o.nota or 0.0), -o.desconto))
    else:
        selecionadas.sort(key=lambda o: (-o.desconto, -(o.nota or 0.0)))
    return selecionadas


# --------------------------------------------------------------------------- #
# Links de afiliado
# --------------------------------------------------------------------------- #


def _mapa_de_afiliados(dados: Any) -> dict[str, str]:
    """Normaliza um JSON ``{ID: link}`` descartando entradas inválidas.

    Chaves começando com ``_`` são tratadas como comentários/documentação.
    """
    if not isinstance(dados, dict):
        return {}
    return {
        str(chave).strip(): str(valor).strip()
        for chave, valor in dados.items()
        if not str(chave).strip().startswith("_")
        and isinstance(valor, str)
        and valor.strip()
    }


def carregar_afiliados(caminho: Path) -> dict[str, str]:
    """Lê os links de afiliado do env ``AFILIADOS_JSON`` ou do arquivo JSON.

    ``AFILIADOS_JSON`` (opcional) tem prioridade e evita versionar os links
    quando o repositório é público; o formato é o mesmo do arquivo:
    ``{"MLB3527480923": "https://mercadolivre.com/sec/..."}``.
    """
    bruto = os.getenv("AFILIADOS_JSON", "").strip()
    if bruto:
        try:
            mapa = _mapa_de_afiliados(json.loads(bruto))
        except json.JSONDecodeError as erro:
            logger.warning("Afiliados: AFILIADOS_JSON inválido (%s).", erro)
            mapa = {}
        if mapa:
            logger.info(
                "Afiliados: %d link(s) carregado(s) de AFILIADOS_JSON.", len(mapa)
            )
            return mapa

    if not caminho.exists():
        return {}
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as erro:
        logger.warning("Afiliados: não consegui ler %s (%s).", caminho, erro)
        return {}
    mapa = _mapa_de_afiliados(dados)
    if not mapa:
        logger.warning("Afiliados: %s deve ser um objeto {ID: link}.", caminho)
        return {}
    logger.info("Afiliados: %d link(s) carregado(s) de %s.", len(mapa), caminho)
    return mapa


def link_afiliado(
    oferta: Oferta,
    mapa: dict[str, str] | None = None,
    template: str = "",
) -> str:
    """Resolve o link de afiliado: mapa por ID > template > placeholder.

    O template aceita ``{url}``, ``{url_codificada}`` e ``{id}``, por exemplo:
    ``https://mercadolivre.com/sec/XXXX?url={url_codificada}``.
    """
    if mapa:
        for chave in (oferta.id, oferta.id_avaliacao or ""):
            if chave and chave in mapa:
                return mapa[chave]
    if template:
        try:
            return template.format(
                url=oferta.url,
                url_codificada=quote(oferta.url, safe=""),
                id=oferta.id,
            )
        except (KeyError, IndexError, ValueError) as erro:
            logger.warning("Afiliado: template inválido (%s); usando placeholder.", erro)
    return PLACEHOLDER_AFILIADO


def _tem_link_para_oferta(
    oferta: Oferta,
    mapa: dict[str, str] | None = None,
    template: str = "",
) -> bool:
    """Indica se a oferta já tem link resolvido (mapa ou template)."""
    if template:
        return True
    if mapa:
        for chave in (oferta.id, oferta.id_avaliacao or ""):
            if chave and chave in mapa:
                return True
    return False


def _tem_link_para_registro(
    registro: dict[str, Any],
    mapa: dict[str, str] | None = None,
    template: str = "",
) -> bool:
    """Mesma verificação para registros salvos em ``ja_enviados.json``."""
    if template:
        return True
    if mapa:
        chave = registro.get("id") or ""
        if chave and chave in mapa:
            return True
    return False


def _registro_da_oferta(oferta: Oferta) -> dict[str, Any]:
    """Converte uma Oferta em registro persistível (inclui o id)."""
    registro = oferta.como_registro()
    registro["id"] = oferta.id
    if oferta.id_avaliacao:
        registro["id_avaliacao"] = oferta.id_avaliacao
    return registro


def _oferta_do_registro(registro: dict[str, Any]) -> Oferta:
    """Reconstrói uma Oferta (básica) a partir de um registro salvo."""
    return Oferta(
        id=str(registro.get("id") or ""),
        titulo=registro.get("titulo") or "",
        preco=float(registro.get("preco") or 0.0),
        preco_original=registro.get("preco_original"),
        desconto=float(registro.get("desconto") or 0.0),
        url=registro.get("url") or "",
        nota=registro.get("nota"),
        vendidos=registro.get("vendidos"),
        id_avaliacao=registro.get("id_avaliacao"),
    )


def gravar_urls_afiliado(
    caminho: Path,
    ofertas: Iterable[Oferta],
    mapa: dict[str, str] | None = None,
    template: str = "",
    caminho_ids: Path | None = None,
    dry_run: bool = False,
) -> int:
    """Grava as URLs que ainda precisam de link, uma por linha.

    O ``Gerador de links`` do painel de afiliados aceita várias URLs de uma vez
    (uma por linha) e devolve os links curtos na mesma ordem. Este arquivo é o
    que o usuário cola lá; por isso não pode ter cabeçalho nem comentários.

    Também grava um arquivo irmão com os IDs na mesma ordem, usado por
    ``preencher_afiliados.py`` para montar o mapa sem erro de pareamento.

    Ofertas já resolvidas (mapa por ID ou template) são ignoradas. Retorna
    quantas URLs foram gravadas.
    """
    if template:
        return 0

    pendentes: list[str] = []
    ids: list[str] = []
    vistos: set[str] = set()
    for oferta in ofertas:
        if mapa and (oferta.id in mapa or (oferta.id_avaliacao or "") in mapa):
            continue
        url = (oferta.url or "").strip()
        if not url or url in vistos:
            continue
        vistos.add(url)
        pendentes.append(url)
        ids.append(oferta.id)

    if not pendentes:
        return 0

    if caminho_ids is None:
        caminho_ids = caminho.with_name("afiliar_ids.txt")

    if dry_run:
        logger.info("[dry-run] %s e %s não gravados.", caminho, caminho_ids)
        return len(pendentes)

    try:
        caminho.write_text("\n".join(pendentes) + "\n", encoding="utf-8")
        caminho_ids.write_text("\n".join(ids) + "\n", encoding="utf-8")
    except OSError as erro:
        logger.warning("Afiliado: não foi possível gravar %s (%s).", caminho, erro)
        return 0

    logger.info(
        "Afiliado: %d URL(s) sem link gravada(s) em %s (IDs em %s).",
        len(pendentes),
        caminho,
        caminho_ids,
    )
    logger.info(
        "Próximo passo: cole as URLs no Gerador de links do painel, copie os "
        "links curtos e rode: python preencher_afiliados.py links_afiliado.txt"
    )
    return len(pendentes)


# --------------------------------------------------------------------------- #
# Mensagens para o grupo "Achadinho"
# --------------------------------------------------------------------------- #


def formatar_mensagem(
    oferta: Oferta, grupo: str = GRUPO, afiliado: str | None = None
) -> str:
    """Mensagem pronta para copiar/colar no grupo, sem envio automático."""
    linhas = [f"🔥 OFERTA {grupo.upper()} 🔥", "", f"📦 {oferta.titulo}"]

    if oferta.preco_original and oferta.preco_original > oferta.preco:
        linhas.append(
            f"💸 De {formatar_preco(oferta.preco_original)} "
            f"por {formatar_preco(oferta.preco)}"
        )
    else:
        linhas.append(f"💸 {formatar_preco(oferta.preco)}")

    linhas.append(f"🏷️ {oferta.desconto:.0f}% OFF")

    if oferta.nota:
        avaliacao = f"⭐ {oferta.nota:.1f}/5"
        if oferta.vendidos:
            avaliacao += f" · {formatar_vendidos(oferta.vendidos)} vendidos"
        linhas.append(avaliacao)

    linhas.extend(
        [
            "",
            f"🔗 Link de afiliado: {afiliado or PLACEHOLDER_AFILIADO}",
            f"🔗 Link original: {oferta.url}",
            "",
            f"#{grupo} #OfertaDoDia",
        ]
    )
    return "\n".join(linhas)


def formatar_mensagens(
    ofertas: Iterable[Oferta],
    grupo: str = GRUPO,
    afiliados: dict[str, str] | None = None,
    template: str = "",
) -> list[str]:
    return [
        formatar_mensagem(oferta, grupo, link_afiliado(oferta, afiliados, template))
        for oferta in ofertas
    ]


def formatar_lote(mensagens: Iterable[str]) -> str:
    """Junta várias mensagens com um separador visual para o log."""
    separador = "\n\n" + "─" * 42 + "\n\n"
    return separador.join(mensagens)


# --------------------------------------------------------------------------- #
# Vídeo curto da oferta (9:16), a partir das fotos do anúncio
# --------------------------------------------------------------------------- #


def _modulos_video() -> tuple[Any, Any, Any, Any, Any] | None:
    """Importa Pillow/imageio-ffmpeg sob demanda; sem eles o robô segue normal."""
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
        import imageio_ffmpeg
    except ImportError as erro:
        logger.warning(
            "Vídeo desativado: instale Pillow e imageio-ffmpeg (%s).", erro
        )
        return None
    return Image, ImageDraw, ImageFilter, ImageFont, imageio_ffmpeg


def _fonte_video(ImageFont: Any, tamanho: int) -> Any:
    for caminho in FONTES_VIDEO:
        try:
            if Path(caminho).exists():
                return ImageFont.truetype(caminho, tamanho)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=tamanho)
    except TypeError:  # Pillow antigo
        return ImageFont.load_default()


def gerar_video_oferta(
    oferta: Oferta,
    sessao: requests.Session,
    pasta: Path = PASTA_VIDEO_PADRAO,
    timeout: int = TIMEOUT_PADRAO,
    max_imagens: int = VIDEO_MAX_IMAGENS_PADRAO,
) -> Path | None:
    """Monta um mp4 vertical (1080x1920) com as fotos, preço e desconto.

    Não faz nada (devolve ``None``) se faltar Pillow/ffmpeg ou se não houver
    foto acessível. Nunca derruba a execução.
    """
    modulos = _modulos_video()
    if not modulos:
        return None
    Image, ImageDraw, ImageFilter, ImageFont, imageio_ffmpeg = modulos

    urls = [url for url in oferta.imagens if url][: max(int(max_imagens), 1)]
    if not urls:
        logger.debug("Vídeo: %s não tem foto para montar o vídeo.", oferta.id)
        return None

    def baixar(url: str) -> Any:
        try:
            resposta = sessao.get(
                url,
                headers={"User-Agent": random.choice(USER_AGENTS)},
                timeout=(10, timeout),
            )
            if resposta.status_code != 200 or not resposta.content:
                return None
            return Image.open(io.BytesIO(resposta.content)).convert("RGB")
        except Exception as erro:  # foto quebrada não impede as outras
            logger.debug("Vídeo: foto ignorada (%s): %s", url, erro)
            return None

    def capa(imagem: Any) -> Any:
        escala = max(VIDEO_LARGURA / imagem.width, VIDEO_ALTURA / imagem.height)
        nova = imagem.resize(
            (max(1, round(imagem.width * escala)), max(1, round(imagem.height * escala))),
            Image.LANCZOS,
        )
        esquerda = (nova.width - VIDEO_LARGURA) // 2
        topo = (nova.height - VIDEO_ALTURA) // 2
        return nova.crop(
            (esquerda, topo, esquerda + VIDEO_LARGURA, topo + VIDEO_ALTURA)
        )

    def conter(imagem: Any, largura: int, altura: int) -> Any:
        escala = min(largura / imagem.width, altura / imagem.height)
        return imagem.resize(
            (max(1, round(imagem.width * escala)), max(1, round(imagem.height * escala))),
            Image.LANCZOS,
        )

    def quebrar(texto: str, fonte: Any, limite: int, draw: Any) -> list[str]:
        linhas: list[str] = []
        atual = ""
        for palavra in texto.split():
            teste = f"{atual} {palavra}".strip()
            if not atual or draw.textlength(teste, font=fonte) <= limite:
                atual = teste
            else:
                linhas.append(atual)
                atual = palavra
        if atual:
            linhas.append(atual)
        return linhas

    def slide(imagem: Any) -> Any:
        base = capa(imagem)
        fundo = base.filter(ImageFilter.GaussianBlur(26))
        fundo = Image.blend(
            fundo, Image.new("RGB", fundo.size, (8, 8, 12)), 0.55
        ).convert("RGBA")

        produto = conter(imagem, 860, 860)
        fundo.paste(
            produto, ((VIDEO_LARGURA - produto.width) // 2, 290)
        )

        camada = Image.new("RGBA", (VIDEO_LARGURA, VIDEO_ALTURA), (0, 0, 0, 0))
        draw = ImageDraw.Draw(camada)

        fonte_badge = _fonte_video(ImageFont, 38)
        fonte_titulo = _fonte_video(ImageFont, 52)
        fonte_info = _fonte_video(ImageFont, 44)
        fonte_desconto = _fonte_video(ImageFont, 64)
        fonte_preco = _fonte_video(ImageFont, 100)

        draw.rounded_rectangle((60, 70, 640, 140), radius=35, fill=(255, 214, 0, 235))
        draw.text((92, 86), "OFERTA ACHADINHO", font=fonte_badge, fill=(20, 20, 20, 255))

        draw.rounded_rectangle(
            (40, 1150, VIDEO_LARGURA - 40, 1850), radius=40, fill=(10, 10, 14, 215)
        )

        y = 1190
        for linha in quebrar(
            oferta.titulo, fonte_titulo, VIDEO_LARGURA - 160, draw
        )[:4]:
            draw.text((80, y), linha, font=fonte_titulo, fill=(255, 255, 255, 255))
            y += 66

        y = max(y + 10, 1490)
        if oferta.preco_original and oferta.preco_original > oferta.preco:
            draw.text(
                (80, y),
                f"De {formatar_preco(oferta.preco_original)}",
                font=fonte_info,
                fill=(205, 205, 205, 255),
            )
            y += 58
        draw.text(
            (80, y),
            f"POR {formatar_preco(oferta.preco)}",
            font=fonte_preco,
            fill=(255, 235, 59, 255),
        )
        y += 118

        draw.rounded_rectangle((80, y, 320, y + 70), radius=35, fill=(0, 200, 120, 255))
        draw.text(
            (112, y + 12),
            f"-{oferta.desconto:.0f}%",
            font=fonte_desconto,
            fill=(10, 10, 10, 255),
        )

        return Image.alpha_composite(fundo, camada).convert("RGB")

    pasta.mkdir(parents=True, exist_ok=True)
    slides: list[Path] = []
    try:
        for indice, url in enumerate(urls):
            imagem = baixar(url)
            if not imagem:
                continue
            caminho = pasta / f".{oferta.id}_slide{indice}.png"
            slide(imagem).save(caminho, "PNG")
            slides.append(caminho)

        if not slides:
            logger.warning(
                "Vídeo: nenhuma foto de %s pôde ser baixada; seguindo sem vídeo.",
                oferta.id,
            )
            return None

        try:
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as erro:
            logger.warning("Vídeo: ffmpeg indisponível (%s); seguindo sem vídeo.", erro)
            return None

        destino = pasta / f"{oferta.id}.mp4"
        comando = [ffmpeg, "-y", "-loglevel", "error"]
        for caminho in slides:
            comando += ["-loop", "1", "-t", f"{VIDEO_DURACAO_POR_IMAGEM}"]
            comando += ["-i", str(caminho)]
        filtro = (
            "".join(f"[{i}:v]" for i in range(len(slides)))
            + f"concat=n={len(slides)}:v=1:a=0[out]"
        )
        comando += [
            "-filter_complex",
            filtro,
            "-map",
            "[out]",
            "-r",
            str(VIDEO_FPS),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(destino),
        ]

        try:
            processo = subprocess.run(comando, capture_output=True, timeout=240)
        except subprocess.TimeoutExpired:
            logger.warning("Vídeo: ffmpeg demorou demais em %s.", oferta.id)
            return None

        if processo.returncode != 0 or not destino.exists() or destino.stat().st_size == 0:
            erro = (processo.stderr or b"").decode("utf-8", "replace")[-300:]
            logger.warning("Vídeo: ffmpeg falhou em %s (%s).", oferta.id, erro)
            return None

        logger.info(
            "Vídeo pronto: %s (%.1f KB, %d foto(s))",
            destino,
            destino.stat().st_size / 1024,
            len(slides),
        )
        return destino
    finally:
        for caminho in slides:
            try:
                caminho.unlink()
            except OSError:
                pass


# --------------------------------------------------------------------------- #
# Execução
# --------------------------------------------------------------------------- #


def _urls_de_busca(cli: list[str] | None) -> list[str]:
    if cli:
        return cli
    bruto = os.getenv("OFERTAS_URLS", "").strip()
    if bruto:
        return [parte.strip() for parte in bruto.split(",") if parte.strip()]
    return [URL_OFERTAS_PADRAO]


def _consultas_api(cli: list[str] | None) -> list[str]:
    """Termos de busca: CLI, MELI_QUERIES ou a lista padrão (limitada)."""
    if cli:
        return [termo.strip() for termo in cli if termo.strip()]
    bruto = os.getenv("MELI_QUERIES", "").strip()
    if bruto:
        return [parte.strip() for parte in bruto.split(",") if parte.strip()]
    limite = max(int(_ambiente_numero("MAX_CONSULTAS_API", MAX_CONSULTAS_API_PADRAO)), 1)
    return list(CONSULTAS_API_PADRAO)[:limite]


def _site_api() -> str:
    return os.getenv("MELI_SITE_ID", SITE_API_PADRAO).strip() or SITE_API_PADRAO


def _fonte_padrao() -> str:
    valor = os.getenv("FONTE", FONTE_PADRAO).strip().lower()
    return valor if valor in ("auto", "api", "web") else FONTE_PADRAO


def _coletar_api(
    sessao: requests.Session,
    args: argparse.Namespace,
    enviados: dict[str, Any],
) -> tuple[list[Oferta], int, int, int, int]:
    """Token + buscas + notas via API oficial.

    Devolve ``(ofertas, buscas_ok, falhas_busca, com_nota, falhas_nota)``.
    """
    token = obter_token_api(sessao, timeout=args.timeout)
    consultas = _consultas_api(args.consultas)
    site_id = _site_api()
    logger.info(
        "Fonte: API oficial (%s) | %d termo(s): %s",
        site_id,
        len(consultas),
        ", ".join(consultas),
    )

    ofertas, buscas_ok, falhas = buscar_ofertas_api(
        sessao,
        token,
        consultas,
        site_id=site_id,
        timeout=args.timeout,
    )

    limite_avaliacoes = max(
        int(_ambiente_numero("MAX_AVALIACOES_API", MAX_AVALIACOES_API_PADRAO)), 0
    )
    com_nota, falhas_nota = enriquecer_avaliacoes_api(
        sessao,
        token,
        ofertas,
        desconto_minimo=args.min_desconto,
        enviados=enviados,
        limite=limite_avaliacoes,
        timeout=args.timeout,
    )

    logger.info(
        "Resumo API: %d oferta(s) em %d busca(s) ok, %d falha(s) de busca.",
        len(ofertas),
        buscas_ok,
        falhas,
    )
    return ofertas, buscas_ok, falhas, com_nota, falhas_nota


def _ambiente_numero(nome: str, padrao: float) -> float:
    bruto = os.getenv(nome, "").strip()
    if not bruto:
        return padrao
    try:
        return float(bruto.replace(",", "."))
    except ValueError:
        logger.warning("Valor inválido em %s=%r; usando %s.", nome, bruto, padrao)
        return padrao


def _ordenacao_padrao() -> str:
    valor = os.getenv("ORDENAR", "desconto").strip().lower()
    return valor if valor in ("desconto", "nota") else "desconto"


def _gravar_relatorio(caminho: Path, mensagens: list[str]) -> None:
    if not mensagens:
        return
    try:
        caminho.write_text(formatar_lote(mensagens) + "\n", encoding="utf-8")
        logger.info("Relatório com as mensagens gravado em %s.", caminho)
    except OSError as erro:
        logger.warning("Não foi possível gravar %s (%s).", caminho, erro)


def diagnostico(
    args: argparse.Namespace, sessao: requests.Session | None = None
) -> int:
    """Testa credenciais e endpoints da API sem publicar nada nem expor segredos."""
    logger.info("=== Diagnóstico da API do Mercado Livre ===")
    token, client_id, client_secret = _credenciais_api()
    if token:
        logger.info("Credenciais: MELI_ACCESS_TOKEN fornecido.")
    elif client_id and client_secret:
        logger.info("Credenciais: MELI_CLIENT_ID + MELI_CLIENT_SECRET configurados.")
    else:
        logger.warning(
            "Credenciais: ausentes. Defina MELI_CLIENT_ID/MELI_CLIENT_SECRET "
            "ou MELI_ACCESS_TOKEN para testar as buscas."
        )

    sessao = sessao or criar_sessao()
    site = _site_api()

    def checar(
        rotulo: str,
        metodo: str,
        url: str,
        cabecalhos: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        try:
            resposta = sessao.request(
                metodo,
                url,
                headers=cabecalhos,
                params=params,
                data=data,
                timeout=(10, args.timeout),
            )
        except requests.RequestException as erro:
            logger.warning("%-26s ERRO de rede: %s", rotulo, erro)
            return
        detalhe = ""
        if resposta.status_code != 200:
            try:
                corpo = resposta.json()
            except ValueError:
                corpo = None
            if isinstance(corpo, dict):
                detalhe = str(
                    corpo.get("message") or corpo.get("code") or corpo.get("error") or ""
                )[:80]
        estado = "OK" if resposta.status_code == 200 else "FALHOU"
        logger.info(
            "%-26s HTTP %d %s%s",
            rotulo,
            resposta.status_code,
            estado,
            f" ({detalhe})" if detalhe else "",
        )

    base = {"Accept": "application/json"}
    checar(f"GET /sites/{site}", "GET", f"{API_BASE}/sites/{site}", cabecalhos=base)

    if not token and client_id and client_secret:
        try:
            token = obter_token_api(sessao, timeout=args.timeout)
        except FalhaAPI as erro:
            logger.error("POST /oauth/token          %s", erro)
            token = ""

    if token:
        auth = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
        checar(
            f"GET /sites/{site}/search",
            "GET",
            f"{API_BASE}/sites/{site}/search",
            cabecalhos=auth,
            params={"q": "notebook", "limit": 1},
        )
        checar(
            "GET /products/search",
            "GET",
            f"{API_BASE}/products/search",
            cabecalhos=auth,
            params={"q": "notebook", "limit": 1},
        )
    else:
        logger.info("Sem token: as buscas autenticadas não foram testadas.")

    logger.info("Diagnóstico concluído. Nenhum segredo foi exibido.")
    return 0


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Garimpeiro de ofertas públicas do Mercado Livre para o grupo "Achadinho".'
    )
    parser.add_argument(
        "--min-desconto",
        type=float,
        default=_ambiente_numero("MIN_DESCONTO", DESCONTO_MINIMO_PADRAO),
        help="desconto mínimo em %% (padrão: 20)",
    )
    parser.add_argument(
        "--max",
        type=int,
        default=int(_ambiente_numero("MAX_OFERTAS_POR_RUN", MAX_OFERTAS_POR_RUN_PADRAO)),
        help="máximo de ofertas novas por execução (padrão: 10)",
    )
    parser.add_argument(
        "--min-nota",
        type=float,
        default=_ambiente_numero("MIN_NOTA", 0.0),
        help="nota mínima de 0 a 5; 0 desliga o filtro (padrão: 0)",
    )
    parser.add_argument(
        "--ordenar",
        choices=("desconto", "nota"),
        default=_ordenacao_padrao(),
        help="prioridade: maior desconto ou melhor nota (padrão: desconto)",
    )
    parser.add_argument(
        "--fonte",
        choices=("auto", "api", "web"),
        default=_fonte_padrao(),
        help=(
            "origem das ofertas: auto (API se houver credenciais), "
            "api (API oficial) ou web (página pública)"
        ),
    )
    parser.add_argument(
        "--consulta",
        action="append",
        dest="consultas",
        help="termo de busca da API oficial (pode repetir)",
    )
    parser.add_argument(
        "--afiliado-template",
        default=os.getenv("AFILIADO_TEMPLATE", "").strip(),
        help=(
            "template do link de afiliado com {url}, {url_codificada} e {id} "
            "(padrão: placeholder)"
        ),
    )
    parser.add_argument(
        "--afiliado-arquivo",
        type=Path,
        default=Path(
            os.getenv("AFILIADOS_ARQUIVO", str(AFILIADOS_ARQUIVO_PADRAO))
        ),
        help="JSON {ID do produto: link de afiliado} (opcional)",
    )
    parser.add_argument(
        "--urls-afiliado",
        type=Path,
        default=Path(
            os.getenv(
                "ARQUIVO_URLS_AFILIADO", str(ARQUIVO_URLS_AFILIADO_PADRAO)
            )
        ),
        help=(
            "arquivo texto, uma URL por linha, das ofertas novas que ainda "
            "não têm link de afiliado (padrão: afiliar_urls.txt)"
        ),
    )
    parser.add_argument(
        "--video",
        dest="video",
        action="store_true",
        default=GERAR_VIDEO_PADRAO,
        help="gera um mp4 vertical por oferta nova (padrão: ligado)",
    )
    parser.add_argument(
        "--sem-video",
        dest="video",
        action="store_false",
        help="não gera vídeo nesta execução",
    )
    parser.add_argument(
        "--pasta-video",
        type=Path,
        default=Path(os.getenv("PASTA_VIDEO", str(PASTA_VIDEO_PADRAO))),
        help="pasta dos vídeos e legendas gerados (padrão: ofertas_video)",
    )
    parser.add_argument(
        "--html",
        type=Path,
        default=None,
        help="lê um HTML salvo do navegador em vez de acessar a rede",
    )
    parser.add_argument(
        "--url",
        action="append",
        dest="urls",
        help="URL pública de ofertas (pode repetir)",
    )
    parser.add_argument(
        "--arquivo",
        type=Path,
        default=Path(os.getenv("ARQUIVO_ENVIADOS", str(ARQUIVO_ENVIADOS_PADRAO))),
        help="caminho do ja_enviados.json",
    )
    parser.add_argument(
        "--saida",
        type=Path,
        default=Path(os.getenv("ARQUIVO_SAIDA", str(ARQUIVO_SAIDA_PADRAO))),
        help="arquivo texto com as mensagens do run",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=int(_ambiente_numero("TIMEOUT_SEGUNDOS", TIMEOUT_PADRAO)),
        help="timeout por requisição em segundos (padrão: 25)",
    )
    parser.add_argument(
        "--diagnostico",
        action="store_true",
        help="testa credenciais e endpoints da API e sai (não publica nada)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="não grava ja_enviados.json (apenas mostra o que faria)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="sai com código 2 se nenhuma oferta for coletada",
    )
    parser.add_argument("--verbose", action="store_true", help="log detalhado")
    return parser.parse_args(argv)


def _configurar_saida_utf8() -> None:
    """Evita UnicodeEncodeError com emojis no console do Windows."""
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _configurar_saida_utf8()
    args = _parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-8s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )

    if args.diagnostico:
        return diagnostico(args)

    logger.info("=== Garimpo %s | início %s ===", GRUPO, agora_iso())
    logger.info(
        "Filtro: desconto >= %.0f%% | nota >= %.1f | ordem: %s | "
        "fonte: %s | limite por execução: %d | dry-run: %s",
        args.min_desconto,
        args.min_nota,
        args.ordenar,
        args.fonte,
        max(args.max, 1),
        args.dry_run,
    )

    enviados = carregar_enviados(args.arquivo)
    logger.info("Controle atual: %d ofertas já processadas.", len(enviados["ofertas"]))

    sessao = criar_sessao()
    urls = _urls_de_busca(args.urls)
    coletadas: list[Oferta] = []
    paginas_ok = 0
    falhas = 0
    avaliacoes_com_nota = 0
    avaliacoes_falhas = 0
    usou_api = False

    if args.html:
        logger.info("Modo offline: lendo %s (nada é baixado da rede).", args.html)
        try:
            coletadas = _ofertas_de_arquivo(args.html)
            paginas_ok = 1
        except PaginaBloqueada as erro:
            falhas += 1
            mensagem = f"HTML sem ofertas: {erro}"
            logger.warning(mensagem)
            aviso_ci(mensagem)
        except FalhaRede as erro:
            falhas += 1
            logger.error("Falha ao ler %s: %s", args.html, erro)
        except Exception as erro:
            falhas += 1
            logger.exception("Erro inesperado ao ler %s: %s", args.html, erro)
    else:
        if args.fonte in ("auto", "api"):
            if fonte_api_disponivel():
                try:
                    (
                        ofertas_api,
                        buscas_api,
                        falhas_api,
                        avaliacoes_com_nota,
                        avaliacoes_falhas,
                    ) = _coletar_api(sessao, args, enviados)
                except FalhaAPI as erro:
                    falhas += 1
                    mensagem = f"API oficial indisponível: {erro}"
                    logger.warning(mensagem)
                    aviso_ci(mensagem)
                except Exception as erro:
                    falhas += 1
                    logger.exception("Erro inesperado na API oficial: %s", erro)
                else:
                    coletadas.extend(ofertas_api)
                    paginas_ok += buscas_api
                    falhas += falhas_api
                    usou_api = bool(ofertas_api)
                    if not ofertas_api:
                        if args.fonte == "auto":
                            logger.warning(
                                "A API oficial não retornou ofertas; "
                                "tentando o modo web como fallback."
                            )
                        else:
                            logger.warning(
                                "A API oficial não retornou ofertas; "
                                "o modo web está desativado (--fonte api)."
                            )
                    else:
                        logger.info(
                            "Fonte API: %d oferta(s) coletada(s); "
                            "o fallback web não é necessário.",
                            len(ofertas_api),
                        )
            elif args.fonte == "api":
                mensagem = (
                    "Fonte api escolhida, mas MELI_CLIENT_ID/MELI_CLIENT_SECRET "
                    "não estão configurados. Configure os secrets e rode de novo."
                )
                logger.error(mensagem)
                aviso_ci(mensagem)
                return 0

        if not usou_api and args.fonte in ("auto", "web"):
            logger.info("Fonte: página pública (modo web).")
            for indice, url in enumerate(urls):
                if indice:
                    time.sleep(random.uniform(1.5, 3.0))  # intervalo educado
                try:
                    coletadas.extend(buscar_ofertas(sessao, url, timeout=args.timeout))
                    paginas_ok += 1
                except PaginaBloqueada as erro:
                    falhas += 1
                    mensagem = (
                        f"Sem ofertas em {url}: {erro}. O acesso anônimo foi "
                        "limitado pelo Mercado Livre; o robô segue sem quebrar."
                    )
                    logger.warning(mensagem)
                    aviso_ci(mensagem)
                except FalhaRede as erro:
                    falhas += 1
                    logger.error("Falha ao buscar %s: %s", url, erro)
                except Exception as erro:  # nunca deixar o workflow cair por parser
                    falhas += 1
                    logger.exception("Erro inesperado ao processar %s: %s", url, erro)

    coletadas = _deduplicar(coletadas)
    logger.info(
        "Resumo da coleta: %d ofertas lidas em %d página(s) ok, %d falha(s).",
        len(coletadas),
        paginas_ok,
        falhas,
    )

    nota_efetiva = args.min_nota
    if (
        usou_api
        and args.min_nota > 0
        and avaliacoes_com_nota == 0
        and avaliacoes_falhas > 0
    ):
        logger.warning(
            "Não foi possível obter nenhuma nota via API (permissão/quota). "
            "O filtro de nota será ignorado neste run para não perder as ofertas."
        )
        nota_efetiva = 0.0
    elif usou_api and args.min_nota > 0 and avaliacoes_com_nota == 0:
        logger.info(
            "As ofertas candidatas não tinham nota disponível na API. "
            "Use --min-nota 0 se quiser listá-las mesmo sem avaliação."
        )

    afiliados = carregar_afiliados(args.afiliado_arquivo)
    template = args.afiliado_template or os.getenv("AFILIADO_TEMPLATE", "")
    if not template and not afiliados:
        logger.warning(
            "Afiliado: nenhum link configurado; as ofertas novas ficam "
            "pendentes (em ja_enviados.json) até você preencher "
            "afiliados.json ou usar --afiliado-template."
        )

    pendentes_originais = enviados.get("pendentes") or {}
    pendentes = {
        id_: rec
        for id_, rec in pendentes_originais.items()
        if not _tem_link_para_registro(rec, afiliados, template)
    }
    mudou = pendentes != pendentes_originais
    enviados["pendentes"] = pendentes

    selecionadas = filtrar_ofertas(
        coletadas,
        desconto_minimo=args.min_desconto,
        enviados=enviados,
        nota_minima=nota_efetiva,
        ordenar=args.ordenar,
    )
    logger.info(
        "%d oferta(s) inédita(s) com desconto >= %.0f%% e nota >= %.1f.",
        len(selecionadas),
        args.min_desconto,
        nota_efetiva,
    )

    novas: list[Oferta] = []
    for oferta in selecionadas:
        if _tem_link_para_oferta(oferta, afiliados, template):
            novas.append(oferta)
        else:
            if oferta.id not in pendentes:
                mudou = True
            pendentes[oferta.id] = _registro_da_oferta(oferta)

    limite = max(args.max, 1)
    if len(novas) > limite:
        logger.info(
            "Limitando a %d oferta(s) neste run para não floodar o grupo; "
            "as demais ficam para os próximos ciclos.",
            limite,
        )
        novas = novas[:limite]

    pendente_ofertas = [_oferta_do_registro(rec) for rec in pendentes.values()]
    gravar_urls_afiliado(
        args.urls_afiliado,
        pendente_ofertas,
        mapa=afiliados,
        template=template,
        dry_run=args.dry_run,
    )
    if not pendente_ofertas and not args.dry_run:
        caminho_ids_padrao = args.urls_afiliado.with_name("afiliar_ids.txt")
        for caminho in (args.urls_afiliado, caminho_ids_padrao):
            try:
                caminho.unlink()
            except (FileNotFoundError, IsADirectoryError, PermissionError, OSError):
                pass

    if not novas:
        if not pendentes:
            if not coletadas:
                logger.warning(
                    "Nenhuma oferta coletada nesta execução. Isso normalmente indica "
                    "bloqueio anti-bot, credenciais/quota da API ou mudança no HTML; "
                    "o workflow continua verde."
                )
                if args.strict:
                    return 2
            else:
                logger.info("Nada novo para o grupo Achadinho neste ciclo.")
        else:
            logger.info(
                "Nenhuma oferta nova com link de afiliado neste ciclo; "
                "%d URL(s) gravada(s) para o painel de afiliados.",
                len(pendente_ofertas),
            )
        enviados["grupo"] = GRUPO
        if mudou:
            enviados["atualizado_em"] = agora_iso()
            salvar_enviados(args.arquivo, enviados, dry_run=args.dry_run)
        return 0

    mensagens = formatar_mensagens(
        novas,
        afiliados=afiliados,
        template=template,
    )

    logger.info("Mensagens prontas para o grupo %s:", GRUPO)
    for oferta, mensagem in zip(novas, mensagens):
        logger.info(
            "Oferta %s (%s) | %s -> %s | %.0f%% OFF | nota %s | %s vendidos",
            oferta.id,
            oferta.titulo[:60],
            formatar_preco(oferta.preco_original),
            formatar_preco(oferta.preco),
            oferta.desconto,
            f"{oferta.nota:.1f}" if oferta.nota else "-",
            formatar_vendidos(oferta.vendidos) or "-",
        )
        print("\n" + mensagem + "\n", flush=True)

    if args.video:
        logger.info("Gerando vídeos verticais em %s ...", args.pasta_video)
        for oferta, mensagem in zip(novas, mensagens):
            video = gerar_video_oferta(
                oferta,
                sessao,
                args.pasta_video,
                timeout=args.timeout,
            )
            if video:
                legenda = video.with_suffix(".txt")
                legenda.write_text(mensagem, encoding="utf-8")
                logger.info("Legenda pronta: %s", legenda)
    else:
        logger.info("Geração de vídeo desativada nesta execução (--sem-video).")

    _gravar_relatorio(args.saida, mensagens)

    for oferta in novas:
        enviados["ofertas"][oferta.id] = oferta.como_registro()

    enviados["atualizado_em"] = agora_iso()
    enviados["grupo"] = GRUPO
    salvar_enviados(args.arquivo, enviados, dry_run=args.dry_run)

    logger.info(
        "=== Fim: %d oferta(s) %s | total no controle: %d ===",
        len(novas),
        "simulada(s) (dry-run)" if args.dry_run else "registrada(s)",
        len(enviados["ofertas"]),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
