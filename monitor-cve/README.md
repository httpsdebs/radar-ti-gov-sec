# Monitor de CVEs

Identifica avisos ativos da [OSV](https://google.github.io/osv.dev/post-v1-query/) para versões instaladas. Usa Python 3.10+ e a biblioteca padrão.

## Uso

```sh
python3 monitor.py --demo
python3 monitor.py --stack stack.exemplo.json > relatorio.json
python3 monitor.py --package-lock /caminho/do/projeto/package-lock.json > relatorio.json
python3 monitor.py --stack stack.exemplo.json --formato markdown
```

Use um inventário JSON com `ecosystem`, `name` e `version` ou importe o [lockfile npm](https://docs.npmjs.com/cli/v11/configuring-npm/package-lock-json/) no formato 2 ou 3. O lockfile inclui dependências diretas, transitivas, de desenvolvimento e opcionais declaradas nele. Entradas que apontam para pacotes locais ou não trazem nome e versão npm consultáveis ficam registradas na contagem de entradas ignoradas. O monitor consulta a OSV após validar o inventário e reúne repetições da mesma versão.

Por padrão o relatório usa uma janela de sete dias em UTC para destacar avisos recentes, com os anteriores ainda ativos na fila de revisão. Use `--dias 30` para mudar a janela. A severidade qualitativa vem do aviso quando a fonte a declara. Avisos sem esse rótulo ficam sem classificação, inclusive quando a fonte fornece apenas um vetor CVSS. Os totais de avisos são agregados por ID OSV. Relatórios podem mencionar IDs distintos relacionados ao mesmo CVE.

As versões de correção refletem o que a fonte publicou para o pacote e podem se referir a ramos diferentes. Revise o aviso antes de atualizar. O JSON é compatível com a importação do Observatório. O Markdown inclui a fila de revisão e os links para os avisos.

## Resumo semanal

Para executar às segundas às 9h e substituir o último arquivo somente após uma consulta bem-sucedida, adapte o caminho e o inventário abaixo.

```cron
0 9 * * 1 cd /caminho/portfolio/monitor-cve && python3 monitor.py --stack stack.exemplo.json --formato markdown > resumo-semanal.tmp && mv resumo-semanal.tmp resumo-semanal.md
```
