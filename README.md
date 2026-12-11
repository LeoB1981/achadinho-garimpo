# Garimpo Achadinho 🛒🔥

Robô de ofertas **públicas** do Mercado Livre para o grupo **Achadinho**.

Funciona de duas formas:

1. **API oficial (recomendado):** usa as credenciais de um **aplicativo** do
   Mercado Livre (`client_credentials`) para ler buscas e avaliações públicas.
   Não é login de conta: nenhum cookie, sessão ou dado de usuário é usado.
2. **Modo web (fallback):** lê a página pública `/ofertas` com cabeçalhos de
   navegador. Serve quando não há credenciais configuradas.

Nada é enviado automaticamente: o robô apenas imprime mensagens prontas (com
espaço para o seu link de afiliado) e evita repetir ofertas usando o arquivo
`ja_enviados.json`.

## Estrutura

```
.
├── .github/workflows/garimpo.yml   # agendamento + commit automático
├── .github/workflows/teste-video.yml # teste manual do gerador de vídeo
├── afiliados.json                  # mapa ID do produto -> link de afiliado
├── garimpo.py                      # API/web, filtros, formatação e main()
├── ja_enviados.json                # controle de ofertas já vistas
├── preencher_afiliados.py          # mescla os links copiados do painel
├── requirements.txt                # requests + beautifulsoup4 + Pillow/ffmpeg
└── teste_video.py                  # gera um mp4 de exemplo (sem Mercado Livre)
```

## Como funciona

1. Com `FONTE=auto` (padrão), tenta a **API oficial** se existir
   `MELI_CLIENT_ID` + `MELI_CLIENT_SECRET` (ou um `MELI_ACCESS_TOKEN`).
2. Na API, busca os termos configurados em `/sites/MLB/search`; se o app não
   tiver acesso a esse endpoint, tenta `/products/search` (catálogo).
3. Calcula o desconto comparando `price` com `original_price`, consulta a nota
   média em `/reviews/item/{id}` (ou `/reviews/product/{id}`) e lê a quantidade
   de vendidos do anúncio.
4. Descarta o que já está em `ja_enviados.json`, o que tem desconto abaixo do
   mínimo (padrão **20%**) e o que tem nota abaixo da mínima (padrão **4.5**
   no workflow; `0` desliga).
5. Ordena por desconto (ou por nota com `--ordenar nota`), imprime no log até 10
   mensagens por execução (evita spam) e grava o relatório
   `ultimas_ofertas.txt` como artifact do Actions.
6. Se a API não estiver configurada, falhar ou não retornar nada, cai para a
   página pública `/ofertas`. Se o Mercado Livre bloquear o acesso anônimo, o
   robô avisa e termina com sucesso.
7. Se houver oferta nova, o workflow commita e faz push **apenas** de
   `ja_enviados.json`. Sem novidade, o arquivo não é alterado.

### Fase pendente de afiliado

Se alguma oferta ainda não tem link de afiliado (sem `afiliados.json`,
`AFILIADOS_JSON` ou `AFILIADO_TEMPLATE`), ela **não é publicada**. Ela entra em
`pendentes` do `ja_enviados.json` e sua URL vai para `afiliar_urls.txt` e
`afiliar_ids.txt`. Quando você criar o link (painel de afiliados →
`python preencher_afiliados.py links_afiliado.txt`), a próxima execução
publica a oferta normalmente, com o link no lugar do
`[COLE_SEU_LINK_AFILIADO]`.

Cada mensagem tem o formato:

```
🔥 OFERTA ACHADINHO 🔥

📦 Título do produto
💸 De R$ 299,00 por R$ 199,90
🏷️ 33% OFF
⭐ 4.9/5 · 10 mil+ vendidos

🔗 Link original: https://produto.mercadolivre.com.br/MLB-...
🔗 Link de afiliado: https://meli.la/2jRnQVr

#Achadinho #OfertaDoDia
```

## API oficial (recomendado)

A API é o caminho estável para rodar na nuvem: não depende de IP residencial nem
do desafio JavaScript da página de ofertas.

### 1. Crie um aplicativo

1. Acesse <https://developers.mercadolivre.com.br> (ou o portal de developers do
   seu país) e entre com a sua conta de desenvolvedor.
2. Crie uma aplicação (**Crie uma aplicação**). Ela gera **Client ID** e
   **Client Secret**.
3. Não é necessário configurar URL de callback nem permissões de usuário: o
   fluxo usado é `client_credentials`, só para dados públicos.

> Use as credenciais do **aplicativo**, nunca login/senha, cookies ou token de
> conta pessoal/afiliado.

### 2. Configure os secrets no GitHub

Em **Settings → Secrets and variables → Actions → Secrets**, crie:

| Secret | Conteúdo |
| --- | --- |
| `MELI_CLIENT_ID` | Client ID do aplicativo |
| `MELI_CLIENT_SECRET` | Client Secret do aplicativo |

Opcional: `MELI_ACCESS_TOKEN` para testar localmente com um token já emitido
(dispensa Client ID/Secret).

O token é pedido a cada execução, fica **apenas em memória** e nunca é gravado
em `ja_enviados.json` nem impresso no log.

### 3. Rode o workflow

Com os secrets configurados, o log mostra:

```
Fonte: API oficial (MLB) | 10 termo(s): celular, notebook, ...
API itens: "notebook" -> 50 oferta(s).
Notas via API: 20 anúncio(s) consultado(s), 18 com nota, 0 falha(s).
```

Cada execução faz até **10 buscas** (50 resultados cada) e até **20 consultas de
nota**, o que é leve para o limite da API. Ajuste com `MELI_QUERIES`,
`MAX_CONSULTAS_API` e `MAX_AVALIACOES_API` se quiser.

## Primeiro envio para o GitHub

O repositório de destino pode ser novo (vazio) ou já existente na sua conta.

**Repositório novo/vazio** — crie-o no GitHub **sem** README e, nesta pasta:

```bash
git init -b main
git add .
git commit -m "feat: robô garimpeiro de ofertas do Mercado Livre"
git remote add origin https://github.com/SEU_USUARIO/achadinho-garimpo.git
git push -u origin main
```

**Repositório já existente com conteúdo** — clone, copie estes arquivos para a
raiz do clone e envie:

```bash
git clone https://github.com/SEU_USUARIO/SEU_REPO.git
# copie requirements.txt, garimpo.py, README.md, ja_enviados.json e .github/ para dentro do clone
cd SEU_REPO
git add .
git commit -m "feat: robô garimpeiro de ofertas do Mercado Livre"
git push
```

Alternativa com GitHub CLI: `gh repo create achadinho-garimpo --public --source . --remote origin --push`.

## Primeiro teste manual (aba Actions)

1. Abra o repositório no GitHub → aba **Actions**.
2. Se aparecer aviso, clique em **I understand my workflows, go ahead and enable them**.
3. Selecione **Garimpo de ofertas (Achadinho)** → **Run workflow** → **Run workflow**.
4. Abra a execução → job **Varrer ofertas públicas** → step **Garimpar ofertas**.
5. Confira no log:
   - `Fonte: API oficial` → a API respondeu;
   - `Fonte: página pública` → não havia credenciais ou a API falhou;
   - as ofertas aparecem entre as linhas `Mensagens prontas para o grupo`.
6. Baixe o artifact `ofertas-achadinho-N` para ver o mesmo conteúdo em arquivo.

Se o log mostrar `Página anti-bot ...` e o job terminar verde no modo web, o IP
do runner foi barrado — configure a API oficial para não depender disso.

## Diagnóstico rápido da API

Antes de confiar no agendamento, rode o diagnóstico. Ele mostra quais endpoints
respondem **sem exibir segredos**:

```bash
python garimpo.py --diagnostico
```

Saída esperada quando está tudo certo:

```
GET /sites/MLB             HTTP 200 OK
GET /sites/MLB/search      HTTP 200 OK
GET /products/search       HTTP 200 OK
```

Se aparecer `HTTP 403 FALHOU` nas buscas, o aplicativo (ou a rede) não tem
acesso àquele endpoint. Rode o mesmo comando no seu PC **e** no GitHub Actions
para comparar: se funcionar no seu PC mas falhar no runner, é bloqueio de IP de
datacenter; se falhar nos dois, é permissão do aplicativo.

## Configuração (opcional)

Em **Settings → Secrets and variables → Actions → Variables**:

| Variável | Padrão | Efeito |
| --- | --- | --- |
| `FONTE` | `auto` | `auto` (API se houver credenciais), `api` ou `web` |
| `MIN_DESCONTO` | `20` | desconto mínimo em % |
| `MIN_NOTA` | `4.5` | nota mínima (0 a 5); `0` desliga |
| `MAX_OFERTAS_POR_RUN` | `10` | limite de ofertas por execução |
| `MELI_SITE_ID` | `MLB` | site da API (`MLB`, `MLA`, `MLM`...) |
| `MELI_QUERIES` | lista interna | termos separados por vírgula |
| `MAX_CONSULTAS_API` | `10` | buscas por execução |
| `MAX_AVALIACOES_API` | `20` | notas consultadas por execução |

Localmente, sem expor segredo no shell:

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# API oficial (credenciais só na memória do processo)
export MELI_CLIENT_ID="..." MELI_CLIENT_SECRET="..."   # Windows: $env:MELI_CLIENT_ID="..."
python garimpo.py --fonte api --dry-run --min-desconto 30 --min-nota 4.5 --ordenar nota --verbose

# Forçar o modo web
python garimpo.py --fonte web --dry-run
```

## Teste com página salva

Se a sua conexão/navegador abre as ofertas normalmente, salve a página
(Ctrl+S → "Página da Web, somente HTML") e rode offline:

```bash
python garimpo.py --html ofertas.html --dry-run --min-nota 4.5 --ordenar nota --max 5
```

O parser lê o arquivo exatamente como faria com a resposta HTTP. Foi assim que o
robô foi validado com um snapshot real da página `/ofertas`.

## Links de afiliado (painel oficial)

O painel gera **um link curto por produto** (`https://meli.la/...`), sem
parâmetro de URL. Por isso o robô trabalha com um **mapa ID do produto → link**:

```json
{
  "MLB3527480923": "https://meli.la/2jRnQVr"
}
```

### Fluxo recomendado (em lote)

1. Rode o garimpo (workflow ou `python garimpo.py --dry-run`). Além das
   mensagens, o robô grava **`afiliar_urls.txt`** com as URLs das ofertas novas
   que ainda não têm link — uma por linha, sem cabeçalho.
2. Baixe esse arquivo no artifact do run (ou abra no runner local).
3. No painel de afiliados, abra **Ferramentas → Gerador de links**
   (`mercadolivre.com.br/afiliados/linkbuilder`).
4. Cole o conteúdo de `afiliar_urls.txt` na caixa "Insira 1 ou mais URLs
   separados por 1 linha" e clique em **Gerar**.
5. Selecione **Links curtos** e clique em **Copiar todos**.
6. Cole o resultado em `links_afiliado.txt` (um link por linha) e rode:

   ```bash
   python preencher_afiliados.py links_afiliado.txt
   ```

   O script pareia os links com `afiliar_ids.txt` (mesma ordem), valida a
   quantidade e atualiza `afiliados.json` sem apagar o que já existia:

   ```json
   {
     "MLB3527480923": "https://meli.la/2jRnQVr",
     "MLB9876543210": "https://meli.la/1o6nexS"
   }
   ```

   Dá para editar o JSON à mão, se preferir. Use `--dry-run` para conferir
   antes de gravar.

7. Rode de novo: a legenda passa a sair com o link de afiliado no lugar do
   `[COLE_SEU_LINK_AFILIADO]`.

> O gerador usa a **sua sessão logada** no Mercado Livre. O robô do GitHub
> **nunca** faz login: ele apenas gera a lista de URLs e consome o mapa pronto.

### Fluxo manual (produto a produto)

No **hub de afiliados**, cada card tem **Compartilhar → Copiar link**. O link
copiado é o mesmo link curto `meli.la` daquele produto. Serve para poucas
ofertas, mas o fluxo em lote acima é mais rápido.

### Detalhes

- Ofertas sem link de afiliado **não são publicadas**: elas ficam em
  `pendentes` do `ja_enviados.json` e suas URLs são gravadas em
  `afiliar_urls.txt`/`afiliar_ids.txt`. Quando o link existir, a próxima
  execução publica a oferta normalmente (com o link no lugar do
  `[COLE_SEU_LINK_AFILIADO]`).
- Chaves começando com `_` em `afiliados.json` são tratadas como comentário.
- Os links de afiliado **não são segredo** (aparecem nos posts). O arquivo
  `afiliados.json` versionado é o jeito mais simples. Se preferir não
  versioná-los, cadastre o mesmo JSON no secret `AFILIADOS_JSON`
  (Settings → Secrets and variables → Actions); ele tem prioridade sobre o
  arquivo. Lembre de atualizar o secret a cada lote.
- `afiliar_urls.txt`, `afiliar_ids.txt` e `links_afiliado.txt` não são
  versionados (ficam no `.gitignore` e no artifact).
- Use `--dry-run` para conferir as legendas sem gravar `ja_enviados.json`.
- Para serviços de terceiros que aceitam a URL como parâmetro, ainda existe o
  `AFILIADO_TEMPLATE` com `{url}`, `{url_codificada}` e `{id}`, por exemplo
  `https://servico/?u={url_codificada}`. Quando ele está configurado, o robô
  não gera `afiliar_urls.txt` (não há o que preencher à mão).

## Limitações importantes (leia)

- **API oficial:** depende de o aplicativo estar ativo e com acesso aos
  endpoints de busca/avaliações. Se a busca de itens responder `403`, o robô
  tenta o catálogo (`/products/search`); se nada funcionar, cai para o modo web.
  Respeite os termos de uso e os limites de chamadas do Mercado Livre.
- **Bloqueio de rede (PolicyAgent):** além da permissão do app, o Mercado Livre
  aplica um filtro de rede que pode devolver `403` (`blocked_by: PolicyAgent`)
  para `/sites/MLB/search`, `/products/search` e até `/trends` mesmo com token
  válido — há relatos públicos (2025–2026) de apps legítimos recebendo 403 nesse
  endpoint. O `--diagnostico` identifica isso na hora. Nesse cenário, as saídas
  realistas são: rodar o modo web num IP residencial (PC/runner self-hosted),
  aguardar liberação do app no portal de developers ou usar um proxy autorizado.
- **Notas:** se o app não tiver permissão para `/reviews`, o log avisa e o filtro
  de nota é ignorado naquele run (para não perder todas as ofertas). O restante
  dos filtros continua valendo.
- **Modo web/anti-bot:** o Mercado Livre pode devolver a tela "acesse sua conta"
  ou um desafio JavaScript/proof-of-work ("This page requires JavaScript to
  work"). O script reconhece os dois, avisa e termina com sucesso. Não tente
  burlar o desafio; use a API oficial, um runner self-hosted residencial ou um
  proxy (`HTTPS_PROXY`) autorizado.
- **HTML dinâmico:** os seletores podem mudar sem aviso. O script tem fallbacks
  (JSON-LD e links), mas revise `garimpo.py` se as ofertas pararem de aparecer.
- **Agendamento:** o cron do GitHub é em UTC e pode atrasar alguns minutos em
  horários de pico; `*/30` é o mínimo prático.
- **Afiliado:** sem `afiliados.json`/`AFILIADOS_JSON` (ou template), nenhuma
  oferta é publicada. As ofertas novas ficam em `pendentes` do
  `ja_enviados.json` e as URLs vão para `afiliar_urls.txt`; veja a seção
  "Links de afiliado" para preencher o mapa. Respeite os termos do Mercado Livre
  e as regras do grupo.
- **Sem envio automático:** por design, o robô não fala com WhatsApp/Telegram.
  Assim você revisa preço e link antes de postar e não há risco de spam.

## Segurança

- Use somente credenciais de **aplicativo** (`client_credentials`). Não coloque
  login, senha, cookie ou token de conta em secrets, arquivos ou issues.
- O token é mantido em memória durante a execução. Os secrets do GitHub são
  mascarados no log; ainda assim, evite imprimir variáveis de ambiente.
- Se um secret vazar, rotacione o Client Secret no portal de developers.
