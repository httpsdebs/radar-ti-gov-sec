# Observatório de Tecnologia | Radar TI Gov Sec

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-Coleta%20di%C3%A1ria-2088FF?logo=githubactions&logoColor=white)
![GitHub Pages](https://img.shields.io/badge/GitHub%20Pages-Interface%20est%C3%A1tica-222222?logo=github&logoColor=white)
![Zero-Cost Architecture](https://img.shields.io/badge/Zero--Cost%20Architecture-Sem%20servidor%20dedicado-2E7D32)

**[Abrir o Observatório no GitHub Pages](https://httpsdebs.github.io/radar-ti-gov-sec/)**

Acompanhe compras públicas de TI, verifique vulnerabilidades nas suas dependências e consulte auditorias técnicas de sites em uma única interface.

- **Licitações de TI.** Explore relatórios de São Paulo e Rio de Janeiro do Portal Nacional de Contratações Públicas (PNCP). Veja modalidades, valores estimados e os cinco órgãos com mais publicações no recorte filtrado.
- **Monitor de vulnerabilidades.** Consulte em tempo real no navegador a base Open Source Vulnerabilities (OSV) e veja identificadores Common Vulnerabilities and Exposures (CVE). Informe os pacotes manualmente ou importe `requirements.txt` ou `package.json`.
- **Auditoria técnica de sites.** Consulte relatórios de SEO com meta tags, links quebrados, cabeçalhos de segurança HTTP, certificado TLS e registro do domínio via RDAP.

## Arquitetura híbrida

```text
PNCP + sites públicos ──► coletores Python no GitHub Actions ──► relatórios JSON
                                      GitHub Pages ◄── interface + relatórios JSON
                                           │
                                           ▼
                                       navegador ◄──► API OSV ao vivo

Modo local opcional: navegador ◄──► servidor Python ◄──► fontes públicas
```

A versão pública combina hospedagem estática no Pages, coleta programada no GitHub Actions e consultas à OSV feitas pelo navegador. O servidor Python local permite acionar coletas sob demanda, inclusive para auditar uma URL própria.

## Publicar grátis no GitHub Pages

O modo híbrido usa a OSV diretamente no navegador e relatórios públicos atualizados no GitHub Actions. O Pages hospeda apenas os arquivos estáticos de `interface/`. Em um repositório público, o GitHub Pages e o runner padrão do Actions estão disponíveis no plano gratuito.

1. Crie um repositório **público** vazio no GitHub. Na raiz deste projeto, envie o código para a branch `main`.

   ```sh
   git init -b main
   git add .
   git commit -m "Publica Observatório em modo híbrido"
   git remote add origin https://github.com/SEU_USUARIO/SEU_REPOSITORIO.git
   git push -u origin main
   ```

2. Em **Settings → Pages → Build and deployment → Source**, selecione **GitHub Actions**. O workflow publica o conteúdo de `interface/` na raiz do site e também em `/interface/`, com os relatórios e recursos disponíveis nos dois caminhos.
3. Em **Actions → Atualizar e publicar Observatório**, clique em **Run workflow** na branch `main`. Se a configuração inicial do repositório impedir a escrita, permita ao workflow gravar na branch ou ajuste a regra de proteção que bloqueia o push do bot.
4. Abra o endereço indicado em **Settings → Pages** ou no ambiente `github-pages` da execução. Normalmente é `https://SEU_USUARIO.github.io/SEU_REPOSITORIO/`.

O workflow roda diariamente às **08h de Brasília** (11h UTC), aceita disparo manual e também publica mudanças da interface enviadas a `main`. Ele grava os JSONs no repositório e publica o artefato na mesma execução. Se uma fonte falhar, o relatório anterior dela permanece com o timestamp original. A falha aparece no resultado do workflow. [Configuração do GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

### Relatórios no modo estático

- **Licitações de TI** usa `interface/data/pncp.json` para selecionar SP ou RJ nos últimos 15 dias da coleta. O gerador consulta SP e RJ em sequência e lê até duas páginas por modalidade, com pausa de 1,2 s entre requisições.
- **Auditoria de SEO** usa `interface/data/seo.json` para selecionar Banco Central, IBGE, Gov.br, Python.org ou Wikipédia em português. Cada relatório inclui a auditoria de infraestrutura disponível.
- **Monitor de vulnerabilidades** consulta a OSV ao abrir a aba com pandas, fastapi, requests e vite. Formulário, presets e importação usam a mesma fonte ao vivo. [API da OSV](https://google.github.io/osv.dev/post-v1-query/)

Antes da primeira coleta bem-sucedida, PNCP e SEO mostram a indisponibilidade do relatório. Para gerar e testar os arquivos estáticos localmente, execute em uma rede com acesso às fontes:

```sh
python3 gerar_dados_publicos.py
python3 -m http.server 8080 --bind 127.0.0.1 --directory interface
```

Abra `http://127.0.0.1:8080/`. O navegador usa HTTP para carregar os JSONs.

## Executar localmente

Use Python 3.10 ou superior. Na raiz do projeto, execute:

```sh
python3 server.py
```

Abra [http://127.0.0.1:8765/](http://127.0.0.1:8765/). O servidor usa a biblioteca padrão do Python e precisa de acesso à internet para fazer as coletas.

- **Licitações de TI.** Selecione a UF, informe o período e clique em **Buscar no PNCP agora**. A consulta percorre em sequência pregão eletrônico (6), dispensa de licitação (8) e concorrência eletrônica (4). Períodos longos são divididos em janelas de até 30 dias, com até dez páginas de 50 registros por modalidade e janela. O ticket médio usa publicações com estimativa, e o volume por órgão usa a contagem de publicações. O painel sinaliza consultas parciais e permite filtrar por modalidade e ocultar prazos encerrados. Na indisponibilidade do PNCP, o servidor usa o último relatório salvo em `cache_pncp.json` e mostra a UF, o período e a hora da coleta original.
- **Monitor de vulnerabilidades.** Adicione até dez pacotes e escolha PyPI ou npm ou mantenha a detecção automática. Uma versão instalada limita a consulta aos avisos aplicáveis. Sem versão, o painel mostra o histórico do pacote na OSV. Importe até 150 dependências únicas via `requirements.txt` ou `package.json`, ou use os presets. Faixas e marcadores não são resolvidos para versões instaladas. Os comandos na gaveta atualizam o pacote quando a OSV informa correções. Revise a versão instalada depois da atualização.
- **Auditoria de SEO.** Informe uma URL pública HTTP ou HTTPS. A auditoria cobre até 20 URLs da mesma origem e registra redirecionamentos, erros de HTTP e problemas no HTML. O painel também exibe registro RDAP, certificado TLS e quatro cabeçalhos da resposta inicial. O titular e o documento mascarado dependem dos campos públicos do registro. O índice técnico soma até 30 pontos pelo registro, 50 pelo TLS e 20 pelos cabeçalhos. O domínio recém-criado, o registro restritivo e o TLS perto de vencer aparecem como alertas.

Cada painel mostra a hora da última coleta real. Ao tentar atualizar, ele mantém a última coleta disponível em memória até receber um novo relatório. Busca, filtros, detalhes e exportação CSV funcionam com o relatório exibido.

## Consultar pela API

Com o servidor em execução:

```sh
curl -fsS 'http://127.0.0.1:8765/api/licitacoes?uf=SP&dias=7'

curl -fsS 'http://127.0.0.1:8765/api/cve' \
  -H 'Content-Type: application/json' \
  -d '{"pacotes":["pandas","fastapi","requests","next"]}'

curl -fsS 'http://127.0.0.1:8765/api/seo' \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://example.org/"}'
```

Para consultar um manifesto, envie `{"manifesto":{"formato":"requirements.txt","conteudo":"requests==2.19.0"}}` para `POST /api/cve`. O formato alternativo é `package.json`.

Para declarar o ecossistema ou a versão de um pacote, use um objeto como `{"ecosystem":"npm","name":"next","version":"14.2.0"}`. Nomes sem ecossistema usam PyPI, com exceção de `next` e pacotes com escopo, que usam npm. As respostas de sucesso incluem `gerado_em` em UTC. Licitações aceita períodos positivos em `dias` e consulta janelas de até 30 dias. A resposta inclui `cache: true` quando servida do arquivo local.

Os scripts de linha de comando continuam disponíveis. Consulte [Licitações de TI](licitacoes-ti/README.md), [Monitor de vulnerabilidades](monitor-cve/README.md) e [Auditoria de links e SEO](auditoria-seo/README.md).

## Abrir no Habblaud

Mantenha o servidor Python em execução. Em outro terminal, no diretório do Habblaud, execute:

```sh
HABBLAUD_PORTFOLIO_DIR="$HOME/Downloads/portfolio/interface" npm run dev
```

Use **Abrir Observatório** na barra superior ou acesse `http://localhost:4747/observatorio/`. O Habblaud encaminha as três coletas ao servidor Python local. Se você iniciar o Python com `--port`, informe a mesma porta ao Habblaud em `HABBLAUD_PORTFOLIO_API_PORT`.

O cartão **Escritório local** atualiza o resumo de agentes reais presentes, trabalhando ou aguardando resposta a cada dez segundos enquanto a aba estiver visível.
