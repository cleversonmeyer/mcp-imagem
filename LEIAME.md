# Conector de geração de imagem (OpenAI) para o Claude

O Claude ganha a ferramenta `gerar_imagem`. Ela chama a API de imagens da OpenAI (modelo padrão `gpt-image-2`), mostra uma prévia na conversa e devolve um link para baixar o arquivo em resolução original. O link vale por 24 h.

## Arquivos

- `server.py`: o servidor MCP
- `requirements.txt`: as dependências
- `Dockerfile`: a imagem para deploy
- `render.yaml`: a configuração automática do Render

## 1. Pré-requisito

Uma chave da API da OpenAI (platform.openai.com > API keys) com crédito na conta. Na primeira vez, os modelos GPT Image podem pedir que você verifique a organização em Settings > Organization > Verify.

## 2. Publicar no Render (HTTPS gratuito)

1. Em render.com, clique em New > **Blueprint** e conecte este repositório. O Render lê o `render.yaml`.
2. Quando o Render pedir, cole a sua chave da OpenAI em `OPENAI_API_KEY`. O token `MCP_TOKEN` é gerado automaticamente e a URL pública é preenchida sozinha.
3. Clique em Apply. Quando o deploy terminar, abra `https://SEU-SERVICO.onrender.com/saude`: a página deve responder `{"status":"ok"}`.
4. Para copiar o token, abra o serviço e vá em Environment > `MCP_TOKEN`.

No plano gratuito, o serviço hiberna depois de 15 min sem uso, e a primeira chamada seguinte leva cerca de 1 min. As imagens também se apagam quando o serviço reinicia. Para evitar as duas coisas, use o plano Starter.

## 3. Adicionar no Claude

1. Abra claude.ai/customize/connectors no navegador e clique em **Add custom connector**.
2. Nome: `GPT Imagem`.
3. URL, com o token dentro do endereço:
   `https://SEU-SERVICO.onrender.com/t/SEU_MCP_TOKEN/mcp`
4. Em Authentication, se houver a opção, escolha **No sign-in**.
5. Clique em **Add** e ative o conector na conversa pelo botão **+** > **Connectors**.

Se a sua conta tiver o campo **Request headers**, também funciona usar a URL `https://SEU-SERVICO.onrender.com/mcp` com o cabeçalho `Authorization: Bearer SEU_MCP_TOKEN`.

Para testar, peça: *"Gere com o GPT uma imagem de raízes de milho colonizadas por fungos micorrízicos, estilo ilustração científica."*

## Ajustes

- **Trocar de modelo:** defina a variável `IMAGE_MODEL`, por exemplo `gpt-image-1.5` ou `gpt-image-1-mini` (mais barato).
- **Custo em reais:** defina a variável `COTACAO_DOLAR` (por exemplo, `5.40`) para que cada imagem informe também o custo estimado em R$.
- **Parâmetros da ferramenta:** tamanho (quadrado, paisagem, retrato), qualidade (`low` a `high`), formato (`png`, `jpeg`, `webp`) e quantidade (1 a 4).
- **Teste local:**
  ```bash
  pip install -r requirements.txt
  OPENAI_API_KEY=... MCP_TOKEN=teste PUBLIC_URL=http://localhost:8000 python server.py
  ```
