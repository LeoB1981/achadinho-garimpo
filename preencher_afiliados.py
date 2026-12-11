# -*- coding: utf-8 -*-
"""Mescla links de afiliado copiados do painel em ``afiliados.json``.

O garimpo grava ``afiliar_urls.txt`` (URLs) e ``afiliar_ids.txt`` (IDs) na
mesma ordem. No painel do Mercado Livre, os links curtos saem na mesma ordem
das URLs. Basta colar os links em ``links_afiliado.txt`` (um por linha) e
rodar:

    python preencher_afiliados.py links_afiliado.txt

O script valida a quantidade de linhas, preserva os links que já existiam e
mostra o que foi adicionado. Use ``--dry-run`` para conferir sem gravar.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

IDS_PADRAO = Path("afiliar_ids.txt")
AFILIADOS_PADRAO = Path("afiliados.json")


def ler_linhas(caminho: Path) -> list[str]:
    """Lê um arquivo de texto ignorando linhas vazias.

    Usa ``utf-8-sig`` para tolerar o BOM que o PowerShell/Bloco de Notas
    costumam adicionar ao salvar.
    """
    linhas = []
    for linha in caminho.read_text(encoding="utf-8-sig").splitlines():
        limpa = linha.strip().lstrip("\ufeff")
        if limpa:
            linhas.append(limpa)
    return linhas


def _carregar_existentes(caminho: Path) -> dict[str, str]:
    if not caminho.exists():
        return {}
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as erro:
        raise SystemExit(f"ERRO: não consegui ler {caminho}: {erro}") from erro
    if not isinstance(dados, dict):
        raise SystemExit(f"ERRO: {caminho} deve conter um objeto JSON.")
    return {str(chave): str(valor) for chave, valor in dados.items()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "links",
        type=Path,
        nargs="?",
        default=Path("links_afiliado.txt"),
        help="arquivo com um link por linha (padrão: links_afiliado.txt)",
    )
    parser.add_argument(
        "--ids",
        type=Path,
        default=IDS_PADRAO,
        help="IDs na ordem das URLs (padrão: afiliar_ids.txt)",
    )
    parser.add_argument(
        "--afiliados",
        type=Path,
        default=AFILIADOS_PADRAO,
        help="JSON de saída (padrão: afiliados.json)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="mostra o que faria sem gravar o JSON",
    )
    args = parser.parse_args()

    if not args.ids.exists():
        raise SystemExit(
            f"ERRO: {args.ids} não existe. Rode o garimpo primeiro para gerá-lo."
        )
    if not args.links.exists():
        raise SystemExit(
            f"ERRO: {args.links} não existe. Cole nele os links copiados do painel."
        )

    ids = ler_linhas(args.ids)
    links = ler_linhas(args.links)

    if not ids:
        raise SystemExit(f"ERRO: {args.ids} está vazio.")
    if len(ids) != len(links):
        raise SystemExit(
            f"ERRO: {len(ids)} ID(s) em {args.ids}, mas {len(links)} link(s) em "
            f"{args.links}. Copie todos os links na mesma ordem das URLs."
        )

    suspeitos = [
        (indice, link)
        for indice, link in enumerate(links, start=1)
        if not link.startswith(("https://", "http://"))
    ]
    if suspeitos:
        linhas = ", ".join(str(indice) for indice, _ in suspeitos)
        raise SystemExit(f"ERRO: linha(s) sem link http(s): {linhas}.")

    existentes = _carregar_existentes(args.afiliados)
    adicionados = 0
    for id_produto, link in zip(ids, links):
        if existentes.get(id_produto) == link:
            print(f"= {id_produto} já estava igual")
            continue
        existentes[id_produto] = link
        adicionados += 1
        print(f"+ {id_produto} -> {link}")

    if args.dry_run:
        print(f"[dry-run] {adicionados} link(s) seriam gravados em {args.afiliados}.")
        return 0

    if adicionados:
        args.afiliados.write_text(
            json.dumps(existentes, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(f"OK: {adicionados} link(s) gravado(s) em {args.afiliados}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
