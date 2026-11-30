import argparse
import html
import json
import math
import shlex
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

OSV_QUERY = "https://api.osv.dev/v1/query"
CAMPOS_PACOTE = ("ecosystem", "name", "version")
SEVERIDADES = ("critical", "high", "moderate", "low", "unknown")
ROTULOS = dict(zip(SEVERIDADES, ("Crítica", "Alta", "Moderada", "Baixa", "Sem classificação")))
PRIORITARIAS = frozenset(("critical", "high"))
EXEMPLO = {"ecosystem": "npm", "name": "painel-exemplo", "version": "1.0.0"}
NOME_NPM = re.compile(r"(?:@[a-zA-Z0-9~._-]+/)?[a-zA-Z0-9~._-]+")
VERSAO_NPM = re.compile(r"v?\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?")


def identificar(ecossistema, nome):
    if ecossistema == "PyPI":
        return re.sub(r"[-_.]+", "-", nome).lower()
    if ecossistema == "NuGet":
        return nome.lower()
    if ecossistema == "crates.io":
        return nome.lower().replace("_", "-")
    return nome


def validar_stack(dados):
    if not isinstance(dados, list) or not dados:
        raise ValueError("A stack deve ser uma lista não vazia de pacotes.")
    inventario = {}
    for numero, pacote in enumerate(dados, 1):
        if not isinstance(pacote, dict) or any(
            not isinstance(pacote.get(campo), str) or not pacote[campo].strip()
            for campo in CAMPOS_PACOTE
        ):
            raise ValueError(f"Pacote {numero}: informe ecosystem, name e version.")
        ecossistema, nome, versao = (pacote[campo].strip() for campo in CAMPOS_PACOTE)
        if re.search(r"\s|[<>=~^*|]", versao) or versao.lower() in {"latest", "next", "beta", "stable"}:
            raise ValueError(f"Pacote {numero} ({nome}): informe a versão instalada.")
        if ecossistema == "npm" and (not NOME_NPM.fullmatch(nome) or not VERSAO_NPM.fullmatch(versao)):
            raise ValueError(f"Pacote {numero} ({nome}): nome ou versão npm inválida.")
        identidade = (ecossistema, identificar(ecossistema, nome), versao)
        inventario.setdefault(identidade, dict(zip(CAMPOS_PACOTE, (ecossistema, nome, versao))))
    return list(inventario.values())


def ler_package_lock(dados):
    if not isinstance(dados, dict) or dados.get("lockfileVersion") not in (2, 3):
        raise ValueError("Use um package-lock.json no formato 2 ou 3.")
    entradas = dados.get("packages")
    if not isinstance(entradas, dict):
        raise ValueError("O package-lock.json não contém um mapa de pacotes.")
    pacotes = []
    ignorados = 0
    for caminho, item in entradas.items():
        encontrado = re.search(r"(?:^|/)node_modules/([^/]+|@[^/]+/[^/]+)$", caminho)
        if encontrado is None:
            continue
        nome_instalado = encontrado[1]
        if not isinstance(item, dict):
            raise ValueError("Entrada inválida no mapa de pacotes.")
        versao = item.get("version")
        nome = item.get("name", nome_instalado)
        resolvido = item.get("resolved", "")
        if (item.get("link") or not isinstance(nome, str) or not NOME_NPM.fullmatch(nome)
                or not isinstance(versao, str) or not VERSAO_NPM.fullmatch(versao)
                or (isinstance(resolvido, str) and resolvido.startswith(("file:", "git", "github:")))):
            ignorados += 1
            continue
        pacotes.append({"ecosystem": "npm", "name": nome, "version": versao})
    return (validar_stack(pacotes) if pacotes else []), ignorados


def solicitar(consulta):
    pedido = Request(
        OSV_QUERY, data=json.dumps(consulta).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    for tentativa in range(3):
        try:
            with urlopen(pedido, timeout=25) as resposta:
                return json.load(resposta)
        except HTTPError as erro:
            erro.close()
            temporario = erro.code in {429, 500, 502, 503, 504}
            if tentativa == 2 or not temporario:
                raise
            espera = (erro.headers.get("Retry-After") or "").strip()
            if espera.isdecimal() and len(espera) <= 4:
                sleep(min(int(espera), 30))
                continue
        except (URLError, TimeoutError):
            if tentativa == 2:
                raise
        sleep(2 ** tentativa)


NOME_PYPI = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")
REQUISITO = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*(.*)$")


def importar_manifesto(formato, texto):
    if not isinstance(texto, str) or not texto.strip():
        raise ValueError("Cole ou envie um manifesto com dependências.")
    pacotes = []
    ignorados = []

    def adicionar(nome, versao, ecossistema):
        if ecossistema == "npm" and versao.startswith("npm:"):
            nome_alias, divisor, versao_alias = versao[4:].rpartition("@")
            nome, versao = (nome_alias, versao_alias) if divisor and nome_alias else (versao[4:], "")
        padrao = NOME_NPM if ecossistema == "npm" else NOME_PYPI
        if not padrao.fullmatch(nome) or (ecossistema == "npm" and versao.startswith(("file:", "link:", "workspace:"))):
            ignorados.append(nome)
            return
        exata = (VERSAO_NPM.fullmatch(versao) if ecossistema == "npm"
                 else re.fullmatch(r"[0-9][0-9A-Za-z.!+_-]*", versao))
        pacotes.append({"name": nome, "ecosystem": ecossistema, "version": versao if exata else ""})

    if formato == "package.json":
        dados = json.loads(texto.lstrip("\ufeff"))
        if not isinstance(dados, dict):
            raise ValueError("package.json deve conter um objeto JSON.")
        for campo in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            secao = dados.get(campo, {})
            if not isinstance(secao, dict) or any(not isinstance(v, str) for v in secao.values()):
                raise ValueError(f"A seção {campo} do package.json é inválida.")
            for nome, versao in secao.items():
                adicionar(nome, versao.strip(), "npm")
    elif formato == "requirements.txt":
        for numero, linha in enumerate(re.sub(r"\\\r?\n", " ", texto.lstrip("\ufeff")).splitlines(), 1):
            linha = linha.split("#", 1)[0].split(";", 1)[0].strip()
            if not linha:
                continue
            requisito = REQUISITO.fullmatch(linha)
            if not requisito or (requisito[2] and not requisito[2].startswith(("<", ">", "=", "!", "~", "@"))):
                ignorados.append(f"Linha {numero}")
                continue
            fixada = re.fullmatch(r"={2,3}\s*([^\s,]+)(?:\s+--hash=.*)?", requisito[2])
            adicionar(requisito[1], fixada[1] if fixada else "", "PyPI")
    else:
        raise ValueError("Selecione requirements.txt ou package.json.")
    if not pacotes:
        raise ValueError("O manifesto não contém dependências reconhecidas.")
    return pacotes, ignorados


def comando_atualizacao(pacote, correcoes):
    if not correcoes:
        return None
    nome = pacote["name"]
    if pacote["ecosystem"] == "npm" and NOME_NPM.fullmatch(nome) and not nome.startswith("-"):
        return f"npm install {shlex.quote(nome + '@latest')}"
    if pacote["ecosystem"] == "PyPI" and NOME_PYPI.fullmatch(nome):
        return f"pip install -U {shlex.quote(nome)}"
    return None


def consultar(pacote):
    consulta = {
        "package": {campo: pacote[campo] for campo in ("ecosystem", "name")},
    }
    if pacote["version"]:
        consulta["version"] = pacote["version"]
    vistos = set()
    for _ in range(100):
        lote = solicitar(consulta)
        if not isinstance(lote, dict) or not isinstance(lote.get("vulns", []), list):
            raise ValueError("A OSV devolveu um lote inválido.")
        yield from lote.get("vulns", [])
        token = lote.get("next_page_token")
        if token is None or token == "":
            return
        if not isinstance(token, str) or token in vistos:
            raise ValueError("A OSV devolveu uma paginação inválida.")
        vistos.add(token)
        consulta["page_token"] = token
    raise ValueError("A consulta OSV ultrapassou o limite de paginação.")


def severidade(aviso):
    for campo in ("database_specific", "ecosystem_specific"):
        metadados = aviso.get(campo)
        valor = metadados.get("severity") if isinstance(metadados, dict) else None
        if isinstance(valor, str):
            rotulo = valor.strip().lower()
            if rotulo == "medium":
                return "moderate"
            if rotulo in SEVERIDADES[:-1]:
                return rotulo
    pontuacoes = []
    for registro in aviso.get("severity") or []:
        valor = registro.get("score") if isinstance(registro, dict) else None
        if isinstance(valor, str) and valor.startswith(("CVSS:3.0/", "CVSS:3.1/")):
            valor = cvss3(valor)
        try:
            if 0 < float(valor) <= 10:
                pontuacoes.append(float(valor))
        except (ValueError, TypeError):
            continue
    nota = max(pontuacoes, default=0)
    for limite, nivel in ((9, "critical"), (7, "high"), (4, "moderate"), (0.1, "low")):
        if nota >= limite:
            return nivel
    return "unknown"


def cvss3(vetor):
    try:
        m = dict(par.split(":", 1) for par in vetor.split("/")[1:])
        alterado = {"C": True, "U": False}[m["S"]]
        impactos = {"H": .56, "L": .22, "N": 0}
        iss = 1 - math.prod(1 - impactos[m[chave]] for chave in "CIA")
        impacto = 7.52 * (iss - .029) - 3.25 * (iss - .02) ** 15 if alterado else 6.42 * iss
        if impacto <= 0:
            return 0
        privilegio = {"N": .85, "L": .68 if alterado else .62, "H": .50 if alterado else .27}[m["PR"]]
        exploracao = (8.22 * {"N": .85, "A": .62, "L": .55, "P": .20}[m["AV"]]
                      * {"L": .77, "H": .44}[m["AC"]] * privilegio * {"N": .85, "R": .62}[m["UI"]])
        base = min(10, (impacto + exploracao) * (1.08 if alterado else 1))
        return math.ceil(round(base * 10, 10)) / 10
    except (ValueError, KeyError):
        return None


def correcoes_informadas(pacote, aviso):
    ecossistema, nome = pacote["ecosystem"], pacote["name"]
    correcoes = set()
    for afetado in aviso.get("affected", []):
        identidade = afetado.get("package", {})
        if identidade.get("ecosystem") != ecossistema or not isinstance(identidade.get("name"), str):
            continue
        if identificar(ecossistema, identidade["name"]) != identificar(ecossistema, nome):
            continue
        for faixa in afetado.get("ranges", []):
            if faixa.get("type") in {"SEMVER", "ECOSYSTEM"}:
                correcoes.update(evento["fixed"] for evento in faixa.get("events", [])
                                 if isinstance(evento.get("fixed"), str) and evento["fixed"])
    return sorted(correcoes)


def referencia_web(url):
    if not isinstance(url, str):
        return False
    try:
        partes = urlsplit(url)
        return partes.scheme in {"http", "https"} and bool(partes.hostname) and partes.username is None
    except ValueError:
        return False


def resumir(pacote, avisos, desde, hoje, demonstracao=False):
    resultados = {}
    for aviso in avisos:
        if not isinstance(aviso, dict) or not isinstance(aviso.get("id"), str) or not aviso["id"]:
            raise ValueError("A OSV devolveu um aviso inválido.")
        identificador = aviso["id"]
        if aviso.get("withdrawn") or identificador in resultados:
            continue
        correcoes = correcoes_informadas(pacote, aviso)
        publicado = aviso.get("published") or ""
        atualizado = aviso.get("modified") or ""
        fonte = None if demonstracao else f"https://osv.dev/vulnerability/{quote(identificador, safe='')}"
        referencias = (item.get("url") for item in aviso.get("references", []) if isinstance(item, dict))
        resultados[identificador] = {
            "aviso": identificador,
            "cves": sorted({alias for alias in [identificador, *aviso.get("aliases", [])]
                            if isinstance(alias, str) and re.fullmatch(r"CVE-\d{4}-\d{4,}", alias)}),
            "resumo": aviso.get("summary"),
            "publicado_ou_atualizado_na_semana": any(
                desde.isoformat() <= dia[:10] <= hoje.isoformat() for dia in (publicado, atualizado)
            ),
            "versoes_de_correcao_informadas": correcoes,
            "comando_atualizacao": comando_atualizacao(pacote, correcoes),
            "referencias": list(dict.fromkeys(url for url in referencias if referencia_web(url))),
            "publicado_em": publicado or None,
            "atualizado_em": atualizado or None,
            "severidade": severidade(aviso),
            "acao": "revisar_correcao" if correcoes else "investigar",
            "fonte": fonte,
        }
    return sorted(resultados.values(), key=ordenar_aviso)


def ordenar_aviso(aviso):
    return (SEVERIDADES.index(aviso["severidade"]), not aviso["publicado_ou_atualizado_na_semana"], aviso["aviso"])


def estatisticas(stack):
    # O mesmo aviso pode aparecer em várias versões. O resumo conta IDs OSV distintos.
    grupos = {}
    for registro in stack:
        for aviso in registro["avisos"]:
            grupos.setdefault(aviso["aviso"], []).append(aviso)
    severidades = Counter(min(SEVERIDADES.index(aviso["severidade"]) for aviso in grupo)
                          for grupo in grupos.values())
    return {
        "pacotes": len(stack),
        "pacotes_afetados": sum(bool(registro["avisos"]) for registro in stack),
        "avisos_ativos": len(grupos),
        "avisos_da_semana": sum(any(aviso["publicado_ou_atualizado_na_semana"] for aviso in grupo)
                               for grupo in grupos.values()),
        "avisos_prioritarios": sum(severidades[SEVERIDADES.index(nivel)] for nivel in PRIORITARIAS),
        "avisos_sem_correcao_informada": sum(any(aviso["acao"] == "investigar" for aviso in grupo)
                                            for grupo in grupos.values()),
        "por_severidade": {nivel: severidades[indice] for indice, nivel in enumerate(SEVERIDADES)},
    }


def demo_avisos(hoje):
    return [
        {"id": "DEMO-1", "summary": "Aviso fictício de demonstração",
         "published": hoje.isoformat(), "database_specific": {"severity": "HIGH"},
         "affected": [{"package": EXEMPLO, "ranges": [
             {"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.0.1"}]}
         ]}]},
        {"id": "DEMO-2", "summary": "Exemplo de aviso que ainda requer investigação",
         "published": (hoje - timedelta(days=14)).isoformat()},
    ]


def gerar_relatorio(pacotes, demonstracao, dias, origem, ignorados=0):
    hoje = datetime.now(timezone.utc).date()
    desde = hoje - timedelta(days=dias - 1)
    stack = []
    for pacote in pacotes:
        try:
            avisos = demo_avisos(hoje) if demonstracao else consultar(pacote)
            stack.append({"pacote": pacote, "avisos": resumir(pacote, avisos, desde, hoje, demonstracao)})
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as erro:
            alvo = f"{pacote['ecosystem']}/{pacote['name']}@{pacote['version']}"
            raise ValueError(f"{alvo}: {erro}") from erro
    return {
        "demonstracao": demonstracao, "desde": desde.isoformat(), "ate": hoje.isoformat(),
        "stack": stack, "inventario": {"origem": origem, "entradas_ignoradas": ignorados},
        "resumo": estatisticas(stack),
    }


def escapar(texto):
    plano = " ".join(str(texto).split())
    return re.sub(r"([\\`*_{}\[\]()#+.!|~])", r"\\\1", html.escape(plano, quote=False))


def gerar_markdown(relatorio):
    resumo = relatorio["resumo"]
    linhas = [
        "# Resumo de avisos da stack",
        "",
        f"Janela das publicações e atualizações: {relatorio['desde']} a {relatorio['ate']} (UTC).",
        "",
        f"- Versões de pacotes consultadas ({resumo['pacotes']}) e afetadas ({resumo['pacotes_afetados']}).",
        f"- Avisos ativos ({resumo['avisos_ativos']}), com {resumo['avisos_da_semana']} na janela.",
        f"- Avisos de severidade alta ou crítica ({resumo['avisos_prioritarios']}).",
        f"- Avisos com registros sem versão de correção informada ({resumo['avisos_sem_correcao_informada']}).",
    ]
    if relatorio["demonstracao"]:
        linhas.extend(["", "**Dados fictícios de demonstração.**"])
    ignorados = relatorio["inventario"]["entradas_ignoradas"]
    if ignorados:
        linhas.extend(["", f"Entradas do lockfile sem pacote e versão npm consultáveis: {ignorados}."])
    pares = [(registro["pacote"], aviso) for registro in relatorio["stack"] for aviso in registro["avisos"]]
    if not pares:
        linhas.extend(["", "A OSV não retornou avisos ativos para as versões consultadas."])
    else:
        linhas.extend(["", "## Fila de revisão", "",
                       "As versões de correção publicadas podem pertencer a ramos diferentes. Consulte o aviso antes de atualizar."])
        for pacote, aviso in sorted(pares, key=lambda par: ordenar_aviso(par[1])):
            titulo = escapar(aviso["aviso"])
            if aviso["fonte"]:
                titulo = f"[{titulo}]({aviso['fonte']})"
            nome = escapar(f"{pacote['ecosystem']}/{pacote['name']}@{pacote['version']}")
            descricao = escapar(aviso["resumo"] or "Aviso disponível na fonte")
            recente = " · na janela" if aviso["publicado_ou_atualizado_na_semana"] else ""
            versoes = aviso["versoes_de_correcao_informadas"]
            acao = "Revisar " + escapar(", ".join(versoes)) if versoes else "Investigar no aviso"
            linhas.append(f"- {titulo} · {ROTULOS[aviso['severidade']]}{recente} · **{nome}**. {descricao}. {acao}.")
    return "\n".join(linhas)


def main():
    parser = argparse.ArgumentParser(description="Resumo de avisos da sua stack")
    entrada = parser.add_mutually_exclusive_group(required=True)
    entrada.add_argument("--demo", action="store_true")
    entrada.add_argument("--stack", type=Path, help="inventário JSON com ecossistema, nome e versão")
    entrada.add_argument("--package-lock", type=Path, help="package-lock.json npm no formato 2 ou 3")
    parser.add_argument("--dias", type=int, default=7, help="dias na janela de atualização (padrão: 7)")
    parser.add_argument("--formato", choices=("json", "markdown"), default="json")
    args = parser.parse_args()
    if not 1 <= args.dias <= 365:
        parser.error("--dias deve estar entre 1 e 365.")
    try:
        ignorados = 0
        if args.demo:
            pacotes, origem = [EXEMPLO], "demonstracao"
        elif args.stack:
            pacotes, origem = validar_stack(json.loads(args.stack.read_text(encoding="utf-8"))), "stack"
        else:
            pacotes, ignorados = ler_package_lock(json.loads(args.package_lock.read_text(encoding="utf-8")))
            origem = "package-lock"
        relatorio = gerar_relatorio(pacotes, args.demo, args.dias, origem, ignorados)
        if args.formato == "markdown":
            print(gerar_markdown(relatorio))
        else:
            print(json.dumps(relatorio, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as erro:
        parser.exit(1, f"Falha no monitor de vulnerabilidades: {erro}\n")


if __name__ == "__main__":
    main()
