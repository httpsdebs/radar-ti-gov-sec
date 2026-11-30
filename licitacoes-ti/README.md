# Monitor de licitações de TI

Consulta publicações reais do PNCP por período. Informe uma modalidade ou repita `--modalidade` para combinar vários recortes. Use `--uf` para filtrar pela unidade do órgão e `--cnpj` para filtrar pelo órgão comprador.

```sh
python3 licitacoes-ti/monitor.py --demo
python3 licitacoes-ti/monitor.py --inicio 2025-05-05 --fim 2025-05-05 --modalidade 6 --uf SP > licitacoes.json
python3 licitacoes-ti/monitor.py --inicio 2025-05-05 --fim 2025-05-05 --modalidade 6 --modalidade 8 --uf SP --termo 'licenças de software' --termo 'notebooks' > recorte.json
```

O classificador identifica equipamentos, software e licenças, infraestrutura, segurança e serviços de TI. A busca ignora diferenças de acento, caixa e pontuação. Se você passar `--termo`, essas expressões substituem a classificação padrão. Cada publicação traz as expressões encontradas, o órgão, a localização, o valor estimado e homologado quando disponível, a modalidade, a situação e os prazos.

O padrão é consultar até 10 páginas de 100 registros por modalidade. Se esse teto for atingido, o comando avisa com erro. Passe `--aceitar-parcial` para gerar um JSON com o recorte coletado e `consulta.completa` igual a `false`. Os contadores em `consulta` incluem os registros antes da classificação e da deduplicação. Os resultados dependem da redação do objeto da compra e dos filtros aplicados.

Os arquivos JSON de saída podem ser importados no painel **Licitações de TI** do Observatório. A demonstração é fictícia e funciona offline.

Fontes: [Dados abertos do PNCP](https://www.gov.br/pncp/pt-br/acesso-a-informacao/dados-abertos) · [API de consultas](https://pncp.gov.br/api/consulta/swagger-ui/index.html)

Para verificar a classificação, o tratamento de respostas temporárias e a paginação, execute `python3 -B -m unittest discover -s licitacoes-ti` a partir do diretório do portfólio.
