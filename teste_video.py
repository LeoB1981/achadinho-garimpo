# -*- coding: utf-8 -*-
"""Teste manual do gerador de vídeo do Achadinho.

Gera duas imagens sintéticas, serve por HTTP local e monta um MP4 vertical
(1080x1920) usando a MESMA função do garimpo. Serve para validar no GitHub
Actions (ou localmente) que Pillow + imageio-ffmpeg + fontes funcionam,
sem depender do Mercado Livre.

Uso:
    python teste_video.py
"""
from __future__ import annotations

import functools
import http.server
import socketserver
import tempfile
import threading
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFont

import garimpo


class _HandlerSilencioso(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:  # noqa: D102 - sem ruído no log
        pass


def _criar_imagem(caminho: Path, cor_fundo: tuple[int, int, int], rotulo: str) -> None:
    largura = altura = 1200
    imagem = Image.new("RGB", (largura, altura), cor_fundo)
    draw = ImageDraw.Draw(imagem)
    draw.rounded_rectangle(
        (160, 160, largura - 160, altura - 160), radius=90, fill=(250, 250, 250)
    )
    fonte = garimpo._fonte_video(ImageFont, 120)
    caixa = draw.textbbox((0, 0), rotulo, font=fonte)
    x = (largura - (caixa[2] - caixa[0])) / 2
    y = (altura - (caixa[3] - caixa[1])) / 2
    draw.text((x, y), rotulo, font=fonte, fill=(30, 30, 40))
    imagem.save(caminho, "PNG")


def main() -> int:
    pasta = Path("ofertas_video")
    pasta.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _criar_imagem(tmp_path / "frente.png", (255, 196, 0), "FRENTE")
        _criar_imagem(tmp_path / "verso.png", (0, 170, 255), "VERSO")

        handler = functools.partial(_HandlerSilencioso, directory=str(tmp_path))
        with socketserver.TCPServer(("127.0.0.1", 0), handler) as servidor:
            porta = servidor.server_address[1]
            thread = threading.Thread(target=servidor.serve_forever, daemon=True)
            thread.start()
            try:
                oferta = garimpo.Oferta(
                    id="teste-actions",
                    titulo="Fone Bluetooth Achadinho Teste com Cancelamento de Ruído",
                    preco=199.9,
                    preco_original=349.9,
                    desconto=42.9,
                    url="https://www.mercadolivre.com.br/p/MLB123",
                    imagens=[
                        f"http://127.0.0.1:{porta}/frente.png",
                        f"http://127.0.0.1:{porta}/verso.png",
                    ],
                )
                sessao = requests.Session()
                destino = garimpo.gerar_video_oferta(oferta, sessao, pasta=pasta)
            finally:
                servidor.shutdown()

    if not destino or not destino.exists():
        print("FALHOU: o gerador nao produziu nenhum mp4.")
        return 1

    tamanho = destino.stat().st_size
    print(f"OK: {destino} ({tamanho / 1024:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
