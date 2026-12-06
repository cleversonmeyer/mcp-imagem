"""Servidor MCP remoto para gerar imagens com a API da OpenAI a partir do Claude.

Variáveis de ambiente:
  OPENAI_API_KEY   chave da API da OpenAI (obrigatória)
  MCP_TOKEN        segredo que o Claude envia no cabeçalho Authorization (obrigatório)
  PUBLIC_URL       endereço público do servidor (no Render é preenchido sozinho)
  IMAGE_MODEL      modelo de imagem (padrão: gpt-image-2)
  PORT             porta HTTP (padrão: 8000; Render e Cloud Run definem sozinhos)
"""

import base64
import io
import os
import secrets
import time
import uuid
from pathlib import Path
from typing import Literal

import uvicorn
from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent
from mcp.server.transport_security import TransportSecuritySettings
from openai import OpenAI
from PIL import Image as PILImage
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.routing import Route

OPENAI_API_KEY = os.environ["OPENAI_API_KEY"]
MCP_TOKEN = os.environ["MCP_TOKEN"]
PUBLIC_URL = (os.environ.get("PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/")
IMAGE_MODEL = os.environ.get("IMAGE_MODEL", "gpt-image-2")
PORT = int(os.environ.get("PORT", "8000"))

IMAGE_DIR = Path(os.environ.get("IMAGE_DIR", "/tmp/imagens"))
IMAGE_DIR.mkdir(parents=True, exist_ok=True)
IMAGE_TTL_SECONDS = 24 * 3600

client = OpenAI(api_key=OPENAI_API_KEY)

mcp = FastMCP(
    "gpt-imagem",
    instructions=(
        "Gera imagens com o modelo de imagem da OpenAI. Escreva o prompt de forma "
        "detalhada (assunto, estilo, composição, luz, cores, texto que deve aparecer). "
        "Depois de gerar, entregue ao usuário o link de download retornado."
    ),
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


def _miniatura(dados: bytes) -> str:
    """Prévia leve em JPEG para o Claude visualizar; o arquivo original fica no link."""
    img = PILImage.open(io.BytesIO(dados)).convert("RGB")
    img.thumbnail((768, 768))
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=85)
    return base64.b64encode(buffer.getvalue()).decode()


# Preços do gpt-image-2 em US$ por milhão de tokens (tabela da OpenAI)
PRECO_TEXTO_ENTRADA = float(os.environ.get("PRECO_TEXTO_ENTRADA", "5"))
PRECO_IMAGEM_ENTRADA = float(os.environ.get("PRECO_IMAGEM_ENTRADA", "8"))
PRECO_IMAGEM_SAIDA = float(os.environ.get("PRECO_IMAGEM_SAIDA", "30"))
COTACAO_DOLAR = float(os.environ.get("COTACAO_DOLAR", "0"))


def _consumo(uso) -> str:
    if uso is None:
        return ""
    entrada = getattr(uso, "input_tokens", 0) or 0
    saida = getattr(uso, "output_tokens", 0) or 0
    detalhes = getattr(uso, "input_tokens_details", None)
    texto_in = getattr(detalhes, "text_tokens", entrada) if detalhes else entrada
    imagem_in = getattr(detalhes, "image_tokens", 0) if detalhes else 0
    custo = (texto_in * PRECO_TEXTO_ENTRADA + imagem_in * PRECO_IMAGEM_ENTRADA
             + saida * PRECO_IMAGEM_SAIDA) / 1_000_000
    linha = (f"\n\nConsumo: {entrada} tokens de entrada e {saida} tokens de saída. "
             f"Custo estimado: US$ {custo:.4f}")
    if COTACAO_DOLAR > 0:
        linha += f" (cerca de R$ {custo * COTACAO_DOLAR:.2f})"
    return linha + "."


def _limpar_antigas() -> None:
    limite = time.time() - IMAGE_TTL_SECONDS
    for arquivo in IMAGE_DIR.iterdir():
        if arquivo.stat().st_mtime < limite:
            arquivo.unlink(missing_ok=True)


@mcp.tool()
def gerar_imagem(
    prompt: str,
    tamanho: Literal["1024x1024", "1536x1024", "1024x1536", "auto"] = "1024x1024",
    qualidade: Literal["low", "medium", "high", "auto"] = "high",
    formato: Literal["png", "jpeg", "webp"] = "png",
    quantidade: int = 1,
) -> list[TextContent | ImageContent]:
    """Gera imagens a partir de um texto descritivo usando a API da OpenAI.

    Args:
        prompt: descrição detalhada da imagem desejada.
        tamanho: 1024x1024 (quadrada), 1536x1024 (paisagem), 1024x1536 (retrato) ou auto.
        qualidade: low, medium, high ou auto. Qualidade maior custa mais.
        formato: png, jpeg ou webp.
        quantidade: número de imagens (1 a 4).
    """
    _limpar_antigas()
    quantidade = max(1, min(quantidade, 4))

    resposta = client.images.generate(
        model=IMAGE_MODEL,
        prompt=prompt,
        size=tamanho,
        quality=qualidade,
        output_format=formato,
        n=quantidade,
    )

    previas: list[ImageContent] = []
    links: list[str] = []
    for item in resposta.data:
        dados = base64.b64decode(item.b64_json)
        nome = f"{uuid.uuid4().hex}.{formato}"
        (IMAGE_DIR / nome).write_bytes(dados)
        links.append(f"{PUBLIC_URL}/imagens/{nome}")
        previas.append(ImageContent(type="image", data=_miniatura(dados), mimeType="image/jpeg"))

    texto = "Imagens geradas. Links para download (válidos por 24 h):\n" + "\n".join(links)
    if getattr(resposta, "data", None) and getattr(resposta.data[0], "revised_prompt", None):
        texto += f"\n\nPrompt revisado pelo modelo: {resposta.data[0].revised_prompt}"
    texto += _consumo(getattr(resposta, "usage", None))
    return [TextContent(type="text", text=texto), *previas]


async def baixar_imagem(request):
    nome = request.path_params["nome"]
    caminho = IMAGE_DIR / nome
    if "/" in nome or ".." in nome or not caminho.is_file():
        return PlainTextResponse("Imagem não encontrada", status_code=404)
    return FileResponse(caminho)


async def saude(_request):
    return JSONResponse({"status": "ok", "modelo": IMAGE_MODEL})


class ExigirToken:
    """Protege o endpoint /mcp; downloads e /saude ficam abertos.

    O token é aceito de duas formas:
      - cabeçalho  Authorization: Bearer <MCP_TOKEN>
      - na URL     https://servidor/t/<MCP_TOKEN>/mcp
    """

    def __init__(self, app):
        self.app = app
        self.prefixo = f"/t/{MCP_TOKEN}"

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            caminho = scope["path"]
            autorizado = False
            if caminho.startswith(self.prefixo + "/"):
                caminho = caminho[len(self.prefixo):]
                scope = dict(scope, path=caminho, raw_path=caminho.encode())
                autorizado = True
            elif caminho.startswith("/t/"):
                await JSONResponse({"erro": "não autorizado"}, status_code=401)(scope, receive, send)
                return
            if caminho.startswith("/mcp") and not autorizado:
                cabecalhos = dict(scope.get("headers") or [])
                recebido = cabecalhos.get(b"authorization", b"").decode()
                if not secrets.compare_digest(recebido, f"Bearer {MCP_TOKEN}"):
                    await JSONResponse({"erro": "não autorizado"}, status_code=401)(scope, receive, send)
                    return
        await self.app(scope, receive, send)


app = mcp.streamable_http_app()
app.router.routes.append(Route("/imagens/{nome}", baixar_imagem))
app.router.routes.append(Route("/saude", saude))
app.add_middleware(ExigirToken)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
