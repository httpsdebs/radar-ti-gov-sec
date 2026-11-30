import argparse
import json
import math
import re
import time
import unicodedata
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from threading import Lock
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ENDPOINT = "https://pncp.gov.br/api/consulta/v1/contratacoes/publicacao"
MODALIDADES_WEB = (6, 8, 4)
PAUSA_PNCP = 1.2
REQUISICAO_PNCP = Lock()
UFS = set("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())
CLASSIFICACAO = {
    "Software e licenças": ("software", "softwares", "licença de uso", "licenças de uso", "saas",
                            "sistema de gestão", "licenciamento de software", "postgresql", "postgres",
                            "banco de dados", "bancos de dados", "sgbd"),
    "Equipamentos": ("computador", "computadores", "notebook", "notebooks", "desktop", "desktops",
                     "equipamentos de informática", "switch de rede", "servidor de rede", "servidores de rede"),
    "Nuvem e infraestrutura": ("computação em nuvem", "armazenamento em nuvem", "backup em nuvem",
                                "cloud computing", "data center", "datacenter", "infraestrutura de ti"),
    "Segurança": ("segurança da informação", "segurança cibernética", "cibersegurança", "firewall", "antivírus"),
    "Serviços de TI": ("tecnologia da informação", "desenvolvimento de sistemas", "suporte de informática",
                      "suporte de ti", "serviços de ti"),
}


def normalizar(texto):
    sem_acentos = "".join(char for char in unicodedata.normalize("NFKD", texto.casefold())
                         if not unicodedata.combining(char))
    return re.sub(r"[^\w]+", " ", sem_acentos).strip()


def preparar_classificacao(termos):
    categorias = {"Busca personalizada": termos} if termos else CLASSIFICACAO
    return {
        categoria: [(termo, re.compile(r"\b" + re.escape(normalizar(termo)) + r"\b")) for termo in palavras]
        for categoria, palavras in categorias.items()
    }


def carregar_pagina(filtros):
    url = f"{ENDPOINT}?{urlencode(filtros)}"
    pedido = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (compatible; Observatorio-PNCP/2.1)",
    })
    # Mantém o intervalo também quando há consultas locais simultâneas.
    with REQUISICAO_PNCP:
        return solicitar_pagina(pedido)


def solicitar_pagina(pedido):
    for tentativa in range(3):
        espera = 2 ** tentativa
        time.sleep(PAUSA_PNCP)
        try:
            with urlopen(pedido, timeout=20) as resposta:
                if resposta.status == 204:
                    return None
                lote = json.load(resposta)
            if not isinstance(lote, dict) or "data" not in lote:
                raise ValueError("Resposta do PNCP sem o campo data.")
            if lote["data"] is None:
                lote["data"] = []
            if not isinstance(lote["data"], list):
                raise ValueError("O campo data do PNCP não contém uma lista.")
            return lote
        except HTTPError as erro:
            codigo = erro.code
            retry_after = erro.headers.get("Retry-After", "").strip()
            if tentativa == 2 or (codigo != 429 and not 500 <= codigo <= 599):
                with erro:
                    try:
                        dados = json.loads(erro.read(4096))
                    except (OSError, ValueError):
                        dados = {}
                mensagem = next((dados[k] for k in ("detail", "message", "mensagem", "error")
                                 if isinstance(dados.get(k), str) and dados[k].strip()), erro.reason) if isinstance(dados, dict) else erro.reason
                raise ValueError(f"PNCP HTTP {codigo}: {str(mensagem)[:300]}") from erro
            erro.close()
            if codigo == 429:
                espera = 5 * 2 ** tentativa
            if retry_after.isdecimal() and len(retry_after) < 8:
                espera = max(espera, int(retry_after))
        except (OSError, HTTPException) as erro:
            if tentativa == 2:
                raise ValueError(f"API do PNCP indisponível: {erro}") from erro
        time.sleep(espera)


def inteiro_nao_negativo(valor):
    if isinstance(valor, str) and re.fullmatch(r"[0-9]{1,12}", valor):
        valor = int(valor)
    return valor if type(valor) is int and valor >= 0 else None


def paginas_do_lote(lote, pagina, tamanho):
    for campo in ("totalPaginas", "paginasRestantes", "totalRegistros"):
        total = inteiro_nao_negativo(lote.get(campo))
        if total is None:
            continue
        if campo == "paginasRestantes":
            total += pagina
        elif campo == "totalRegistros":
            total = (total + tamanho - 1) // tamanho
        if total >= pagina:
            return total
    return None


def consultar_modalidade(args, modalidade, cobertura):
    for pagina in range(1, args.paginas + 1):
        filtros = dict(
            dataInicial=args.inicio.isoformat().replace("-", ""), dataFinal=args.fim.isoformat().replace("-", ""),
            codigoModalidadeContratacao=modalidade,
        )
        if args.uf:
            filtros["uf"] = args.uf
        filtros.update(pagina=pagina, tamanhoPagina=args.tamanho_pagina)
        if args.cnpj:
            filtros["cnpj"] = args.cnpj
        lote = carregar_pagina(filtros)
        cobertura["paginas_lidas"] += 1
        if lote is None:
            cobertura["completa"] = True
            return
        cobertura["registros_lidos"] += len(lote["data"])
        total = paginas_do_lote(lote, pagina, args.tamanho_pagina)
        if total is not None:
            cobertura["paginas_informadas"] = total
        yield from lote["data"]
        if (not lote["data"] or (total is not None and pagina >= total)
                or (total is None and len(lote["data"]) < args.tamanho_pagina)):
            cobertura["completa"] = True
            return
    if not args.aceitar_parcial:
        raise ValueError(f"A modalidade {modalidade} excedeu --paginas. Reduza o período, aumente o limite "
                         "ou use --aceitar-parcial para obter o recorte disponível.")


def texto_ou_nulo(valor):
    if isinstance(valor, str):
        return valor.strip() or None
    return None


def valor_ou_nulo(valor):
    if type(valor) not in (int, float) or not math.isfinite(valor) or valor < 0:
        return None
    return valor


def registro_resumido(item, classificacao):
    if not isinstance(item, dict):
        return None
    objeto = texto_ou_nulo(item.get("objetoCompra"))
    if not objeto:
        return None
    objeto_normalizado = normalizar(objeto)
    resultado = {
        categoria: [termo for termo, padrao in padroes if padrao.search(objeto_normalizado)]
        for categoria, padroes in classificacao.items()
    }
    categorias = [categoria for categoria, encontrados in resultado.items() if encontrados]
    if not categorias:
        return None
    identificador = texto_ou_nulo(item.get("numeroControlePNCP"))
    orgao = item.get("orgaoEntidade")
    unidade = item.get("unidadeOrgao")
    orgao = orgao if isinstance(orgao, dict) else {}
    unidade = unidade if isinstance(unidade, dict) else {}
    cnpj = texto_ou_nulo(orgao.get("cnpj"))
    ano = inteiro_nao_negativo(item.get("anoCompra"))
    sequencial = inteiro_nao_negativo(item.get("sequencialCompra"))
    edital = None
    controle = re.fullmatch(r"([0-9]{14})-1-([0-9]{1,12})/([0-9]{4})", identificador or "")
    if controle:
        if not cnpj or not re.fullmatch(r"[0-9]{14}", cnpj):
            cnpj = controle[1]
        ano = ano or int(controle[3])
        sequencial = sequencial or int(controle[2])
    if cnpj and re.fullmatch(r"[0-9]{14}", cnpj) and 1000 <= (ano or 0) <= 9999 and sequencial:
        edital = f"https://pncp.gov.br/app/editais/{cnpj}/{ano}/{sequencial}"
        identificador = identificador or f"{cnpj}-1-{sequencial:06d}/{ano}"
    if not identificador:
        return None
    return {
        "id": identificador,
        "orgao": texto_ou_nulo(orgao.get("razaoSocial")),
        "cnpj": cnpj,
        "objeto": objeto,
        "valor_estimado_brl": valor_ou_nulo(item.get("valorTotalEstimado")),
        "valor_homologado_brl": valor_ou_nulo(item.get("valorTotalHomologado")),
        "publicacao": texto_ou_nulo(item.get("dataPublicacaoPncp")),
        "fim_das_propostas": texto_ou_nulo(item.get("dataEncerramentoProposta")),
        "edital": edital,
        "uf": texto_ou_nulo(unidade.get("ufSigla")),
        "municipio": texto_ou_nulo(unidade.get("municipioNome")),
        "modalidade": texto_ou_nulo(item.get("modalidadeNome")),
        "modalidade_id": item.get("modalidadeId"),
        "situacao": texto_ou_nulo(item.get("situacaoCompraNome")),
        "categorias": categorias,
        "termos_encontrados": list(dict.fromkeys(termo for termos in resultado.values() for termo in termos)),
    }


def demonstracao():
    def item(numero, objeto, valor, uf, municipio, orgao, dia):
        return {
            "numeroControlePNCP": f"DEMO-{numero}", "objetoCompra": objeto, "valorTotalEstimado": valor,
            "orgaoEntidade": {"razaoSocial": orgao}, "unidadeOrgao": {"ufSigla": uf, "municipioNome": municipio},
            "modalidadeNome": "Pregão eletrônico", "situacaoCompraNome": "Divulgada no PNCP",
            "dataPublicacaoPncp": f"2025-05-0{dia}", "dataEncerramentoProposta": f"2025-05-2{dia}",
        }
    return [
        item(1, "Aquisição de notebooks", 42000, "SP", "Campinas", "Secretaria fictícia de tecnologia", 2),
        item(2, "Licenças de uso de software de gestão", 21600, "PE", "Recife", "Fundação pública fictícia", 1),
        item(3, "Serviço de backup em nuvem", None, "PR", "Curitiba", "Instituto público fictício", 1),
    ]


def janelas(inicio, fim):
    while fim >= inicio:
        primeiro_dia = fim - timedelta(days=min(29, (fim - inicio).days))
        yield primeiro_dia, fim
        if primeiro_dia == inicio:
            break
        fim = primeiro_dia - timedelta(days=1)


def coletar_modalidade(args, modalidade, classificacao):
    registros = {}
    janelas_lidas = []
    for inicio, fim in janelas(args.inicio, args.fim):
        recorte = Namespace(**(vars(args) | {"inicio": inicio, "fim": fim}))
        cobertura = {"inicio": inicio.isoformat(), "fim": fim.isoformat(), "paginas_lidas": 0,
                     "registros_lidos": 0, "paginas_informadas": 0, "completa": False}
        try:
            for item in consultar_modalidade(recorte, modalidade, cobertura):
                resultado = registro_resumido(item, classificacao)
                if resultado:
                    resultado["modalidade_id"] = modalidade
                    resultado["uf"] = resultado["uf"] or args.uf
                    registros.setdefault(resultado["id"], resultado)
        except (OSError, ValueError, HTTPException) as erro:
            if not getattr(args, "tolerar_falhas", False):
                raise
            cobertura["erro"] = str(erro)
            janelas_lidas.append(cobertura)
            break
        janelas_lidas.append(cobertura)
    total = {campo: sum(j[campo] for j in janelas_lidas)
             for campo in ("paginas_lidas", "registros_lidos", "paginas_informadas")}
    return registros, {"modalidade": modalidade, **total,
                       "completa": all(j["completa"] for j in janelas_lidas), "janelas": janelas_lidas}


def gerar_relatorio(args):
    classificacao = preparar_classificacao(args.termo)
    consulta = None
    encontrados = {}
    coberturas = []
    if args.demo:
        for item in demonstracao():
            resultado = registro_resumido(item, classificacao)
            if resultado:
                encontrados[resultado["id"]] = resultado
    else:
        def coletar(modalidade):
            return coletar_modalidade(args, modalidade, classificacao)

        with ThreadPoolExecutor(max_workers=getattr(args, "paralelismo", 1)) as executor:
            for registros, cobertura in executor.map(coletar, args.modalidade):
                encontrados.update(registros)
                coberturas.append(cobertura)
    publicacoes = sorted(encontrados.values(), key=lambda item: (item["publicacao"] or "", item["id"]), reverse=True)

    if not args.demo:
        falhas = [{"modalidade": c["modalidade"], "inicio": j["inicio"], "fim": j["fim"], "erro": j["erro"]}
                  for c in coberturas for j in c["janelas"] if "erro" in j]
        if falhas and not any(c["paginas_lidas"] for c in coberturas):
            raise ValueError("; ".join(f'Modalidade {f["modalidade"]}: {f["erro"]}' for f in falhas))
        consulta = {
            "inicio": args.inicio.isoformat(),
            "fim": args.fim.isoformat(),
            "modalidades": args.modalidade,
            "uf": args.uf,
            "cnpj": args.cnpj,
            "termos_personalizados": args.termo or [],
            "paginas_lidas": sum(c["paginas_lidas"] for c in coberturas),
            "registros_lidos": sum(c["registros_lidos"] for c in coberturas),
            "completa": all(c["completa"] for c in coberturas),
            "cobertura_por_modalidade": coberturas,
            "falhas": falhas,
        }
    return {
        "demonstracao": args.demo, "fonte": ENDPOINT if not args.demo else None,
        "gerado_em": datetime.now(timezone.utc).isoformat(), "consulta": consulta,
        "publicacoes": publicacoes,
    }


def main():
    parser = argparse.ArgumentParser(description="Monitor de publicações de TI no PNCP")
    parser.add_argument("--demo", action="store_true", help="exibe dados fictícios sem usar a rede")
    parser.add_argument("--inicio", type=date.fromisoformat, help="primeiro dia de publicação (AAAA-MM-DD)")
    parser.add_argument("--fim", type=date.fromisoformat, help="último dia de publicação (AAAA-MM-DD)")
    parser.add_argument("--modalidade", type=int, action="append", help="código PNCP, repetível (padrão 6)")
    parser.add_argument("--paginas", type=int, default=10, help="limite de páginas por modalidade (padrão 10)")
    parser.add_argument("--tamanho-pagina", type=int, default=50, help="registros por página (10 a 500)")
    parser.add_argument("--aceitar-parcial", action="store_true", help="inclui o recorte até o limite informado")
    parser.add_argument("--uf", type=str.upper, choices=sorted(UFS))
    parser.add_argument("--cnpj", help="CNPJ do órgão com 14 dígitos")
    parser.add_argument("--termo", action="append", help="expressão literal, repetível, substitui as categorias padrão")
    args = parser.parse_args()
    args.modalidade = list(dict.fromkeys(args.modalidade or [6]))
    if args.termo and any(not normalizar(termo) for termo in args.termo):
        parser.error("Informe termos de busca com letras ou números.")
    if not args.demo:
        if not args.inicio or not args.fim or args.inicio > args.fim:
            parser.error("Informe as datas inicial e final em ordem cronológica.")
        if args.paginas < 1 or not 10 <= args.tamanho_pagina <= 500:
            parser.error("Informe um limite positivo de páginas e um tamanho de página entre 10 e 500.")
        if any(codigo <= 0 for codigo in args.modalidade):
            parser.error("Informe códigos de modalidade positivos.")
        if args.cnpj and not re.fullmatch(r"[0-9]{14}", args.cnpj):
            parser.error("Informe um CNPJ com 14 dígitos.")
    try:
        print(json.dumps(gerar_relatorio(args), ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError) as erro:
        parser.exit(1, f"Falha na consulta ao PNCP: {erro}\n")


if __name__ == "__main__":
    main()
