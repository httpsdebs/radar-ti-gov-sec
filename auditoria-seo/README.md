# Auditoria de links e SEO

O auditor usa Python 3.10+ e a biblioteca padrão. Rode os comandos na pasta do portfólio.

```sh
python3 auditoria-seo/auditar.py --demo > seo-demo.json
python3 auditoria-seo/auditar.py --url https://www.python.org/ --limite 10 > seo.json
```

Abra **Links e SEO** no Observatório, clique em **Importar JSON** e selecione o relatório. Em **Detalhes**, veja os metadados, as páginas que referenciam a URL e a ação sugerida para cada ocorrência.

- **Crítico** identifica links quebrados, outros erros HTTP e falhas de requisição.
- **Ajuste** identifica metadados e sinais de acessibilidade que podem ser corrigidos no HTML.
- **Revisão** destaca redirecionamentos, `noindex`, metadados duplicados e páginas cujo HTML não foi analisado.

A auditoria segue links do HTML recebido e visita até 100 URLs da mesma origem. Registra destinos de redirecionamento sem segui-los e analisa até 1 MB de HTML por resposta. As ocorrências sobre indexação são verificações do HTML. A auditoria não consulta o índice de buscadores, interpreta JavaScript nem inspeciona cabeçalhos `X-Robots-Tag`. Quando o limite de URLs é atingido, os totais correspondem à amostra rastreada.
