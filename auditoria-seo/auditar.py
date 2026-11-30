import argparse
import json
import re
import ssl
from datetime import datetime, timezone
from collections import defaultdict, deque
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class SemRedirecionamento(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Pagina(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = set()
        self.titulo = []
        self.em_titulo = False
        self.descricao = ""
        self.h1 = 0
        self.imagens_sem_alt = 0
        self.canonicas = []
        self.noindex = False
        self.base = None
        self.idioma = ""
        self.viewport = False

    def handle_starttag(self, tag, attrs):
        atributos = dict(attrs)
        href = (atributos.get("href") or "").strip()
        if tag == "a" and href:
            self.links.add(href)
        elif tag == "base" and self.base is None and "href" in atributos:
            self.base = href
        elif tag == "link" and "canonical" in (atributos.get("rel") or "").lower().split():
            self.canonicas.append(href)
        elif tag == "html":
            self.idioma = (atributos.get("lang") or "").strip()
        elif tag == "title":
            self.em_titulo = True
        elif tag == "h1":
            self.h1 += 1
        elif tag == "meta":
            nome = (atributos.get("name") or "").strip().lower()
            conteudo = (atributos.get("content") or "").strip()
            if nome == "description" and not self.descricao:
                self.descricao = conteudo
            elif nome == "robots":
                self.noindex |= bool({"noindex", "none"}.intersection(re.split(r"[\s,]+", conteudo.lower())))
            elif nome == "viewport":
                self.viewport |= bool(conteudo)
        elif tag == "img" and "alt" not in atributos:
            self.imagens_sem_alt += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self.em_titulo = False

    def handle_data(self, data):
        if self.em_titulo:
            self.titulo.append(data)


def origem(url):
    partes = urlsplit(url)
    if partes.scheme not in {"http", "https"} or not partes.hostname or partes.username is not None:
        raise ValueError("Use uma URL HTTP ou HTTPS sem credenciais.")
    return partes.scheme, partes.hostname, partes.port or (443 if partes.scheme == "https" else 80)


def normalizar(url):
    esquema, host, porta = origem(url)
    partes = urlsplit(url)
    if ":" in host:
        host = f"[{host}]"
    if porta != (443 if esquema == "https" else 80):
        host = f"{host}:{porta}"
    return partes._replace(netloc=host, path=partes.path or "/", fragment="").geturl()


def resolver(base, destino):
    try:
        return normalizar(urljoin(base, destino))
    except ValueError:
        return None


def baixar(url):
    try:
        pedido = Request(url, headers={"User-Agent": "ObservatorioSEO/0.2"})
        with build_opener(SemRedirecionamento()).open(pedido, timeout=8) as resposta:
            html = None
            if resposta.headers.get_content_type() == "text/html":
                corpo = resposta.read(1_000_001)
                if len(corpo) > 1_000_000:
                    return resposta.status, None, "HTML acima de 1 MB"
                charset = resposta.headers.get_content_charset() or "utf-8"
                html = corpo.decode(charset, errors="replace")
            return resposta.status, html, None
    except HTTPError as erro:
        with erro:
            destino = erro.headers.get("Location")
            return erro.code, None, destino if 300 <= erro.code < 400 else None
    except (URLError, OSError, LookupError, ValueError) as erro:
        return None, None, str(erro)


def ocorrencia(registro, codigo, nivel, mensagem, acao):
    registro["problemas"].append(mensagem)
    registro["ocorrencias"].append({
        "codigo": codigo, "nivel": nivel, "mensagem": mensagem, "acao": acao,
    })


def analisar_html(registro, pagina, base):
    titulo = " ".join("".join(pagina.titulo).split())
    descricao = " ".join(pagina.descricao.split())
    canonicas = list(dict.fromkeys(resolver(base, href) if href else None for href in pagina.canonicas))
    registro["metadados"] = {
        "titulo": titulo, "descricao": descricao, "h1": pagina.h1,
        "idioma": pagina.idioma, "viewport": pagina.viewport,
        "canonicas": canonicas, "noindex": pagina.noindex,
    }
    checks = [
        (not titulo, "titulo_ausente", "Título ausente", "Adicione um título que descreva a página."),
        (not descricao, "descricao_ausente", "Meta description ausente", "Escreva uma descrição específica para a página."),
        (not pagina.h1, "h1_ausente", "H1 ausente", "Inclua um título principal que identifique o conteúdo."),
        (not pagina.idioma, "idioma_ausente", "Idioma HTML ausente", "Declare o idioma da página no atributo lang."),
        (not pagina.viewport, "viewport_ausente", "Meta viewport ausente", "Declare a viewport para a página se adaptar ao celular."),
        (bool(pagina.imagens_sem_alt), "alt_ausente", f"Imagens sem atributo alt: {pagina.imagens_sem_alt}",
         "Descreva as imagens informativas e use alt vazio nas decorativas."),
        (None in canonicas, "canonica_invalida", "Canonical inválida", "Use uma URL HTTP ou HTTPS válida no elemento canonical."),
        (len(canonicas) > 1, "canonicas_conflitantes", "Canonicals conflitantes", "Declare uma única URL canonical para a página."),
    ]
    for falhou, codigo, mensagem, acao in checks:
        if falhou:
            ocorrencia(registro, codigo, "ajuste", mensagem, acao)
    if pagina.noindex:
        ocorrencia(registro, "noindex", "revisao", "Página com noindex",
                   "Confirme se a exclusão dos mecanismos de busca é intencional.")


def marcar_duplicatas(resultados, campo, mensagem, acao):
    grupos = defaultdict(list)
    for registro in resultados:
        meta = registro.get("metadados", {})
        valor = meta.get(campo, "").casefold()
        canonicas = meta.get("canonicas", [])
        if valor and not meta.get("noindex") and canonicas in ([], [registro["url"]]):
            grupos[valor].append(registro)
    for grupo in grupos.values():
        if len(grupo) > 1:
            for registro in grupo:
                ocorrencia(registro, f"{campo}_duplicado", "revisao", mensagem, acao)


def auditar(inicio, limite, obter):
    inicio = normalizar(inicio)
    dominio = origem(inicio)
    fila = deque([inicio])
    descobertos = {inicio}
    referenciadores = defaultdict(set)
    resultados = []

    def adicionar(destino, referencia):
        if destino is None or origem(destino) != dominio:
            return
        if destino != referencia:
            referenciadores[destino].add(referencia)
        if destino not in descobertos:
            descobertos.add(destino)
            fila.append(destino)

    while fila and len(resultados) < limite:
        url = fila.popleft()
        status, html, detalhe = obter(url)
        registro = {"url": url, "status_http": status, "problemas": [],
                    "detalhe": detalhe, "ocorrencias": []}
        if status is None:
            ocorrencia(registro, "sem_resposta", "critico", "Falha na requisição",
                       "Confirme se o endereço está acessível e responde à auditoria.")
        elif status in {404, 410}:
            ocorrencia(registro, "link_quebrado", "critico", "Link quebrado",
                       "Corrija os links das páginas de origem ou restaure o conteúdo.")
        elif status >= 400:
            ocorrencia(registro, "erro_http", "critico", "Erro HTTP",
                       "Verifique o código HTTP e a disponibilidade da página.")
        elif 300 <= status < 400:
            ocorrencia(registro, "redirecionamento", "revisao", "Redirecionamento",
                       "Atualize os links de origem para apontar para o destino final.")
            registro["redireciona_para"] = resolver(url, detalhe) if detalhe else None
        elif html is not None:
            pagina = Pagina()
            pagina.feed(html)
            pagina.close()
            base = resolver(url, pagina.base) if pagina.base is not None else url
            base = base or url
            analisar_html(registro, pagina, base)
            for link in sorted(pagina.links):
                adicionar(resolver(base, link), url)
        elif detalhe:
            ocorrencia(registro, "html_nao_analisado", "revisao", detalhe,
                       "Audite o HTML por outro meio para verificar seus metadados.")
        resultados.append(registro)
    marcar_duplicatas(resultados, "titulo", "Título duplicado", "Use um título distinto em cada página indexável.")
    marcar_duplicatas(resultados, "descricao", "Meta description duplicada", "Descreva o conteúdo específico da página.")
    niveis = dict.fromkeys(("critico", "ajuste", "revisao"), 0)
    for registro in resultados:
        registro["referenciado_por"] = sorted(referenciadores[registro["url"]])
        for item in registro["ocorrencias"]:
            niveis[item["nivel"]] += 1
    return {
        "url_inicial": inicio, "urls_verificadas": len(resultados), "limite_atingido": bool(fila),
        "ocorrencias_por_nivel": niveis, "resultados": resultados,
    }


CABECALHOS_PROTECAO = ("Strict-Transport-Security", "X-Frame-Options",
                       "X-Content-Type-Options", "Content-Security-Policy")


def lista_rdap(objeto, campo):
    valor = objeto.get(campo)
    return valor if isinstance(valor, list) else []


def documento_mascarado(entidade):
    for item in lista_rdap(entidade, "publicIds"):
        if not isinstance(item, dict):
            continue
        numero = item.get("identifier")
        if not isinstance(numero, str) or not re.fullmatch(r"[0-9./-]+", numero):
            continue
        digitos = re.sub(r"\D", "", numero)
        if len(digitos) == 14:
            return f"CNPJ **.***.***/****-{digitos[-2:]}"
        if len(digitos) == 11:
            return f"CPF ***.***.***-{digitos[-2:]}"
    return None


def interpretar_rdap(dados, dominio):
    titular = documento = None
    for entidade in lista_rdap(dados, "entities"):
        if not isinstance(entidade, dict) or "registrant" not in lista_rdap(entidade, "roles"):
            continue
        cartao = lista_rdap(entidade, "vcardArray")
        campos = {}
        if len(cartao) == 2 and isinstance(cartao[1], list):
            for campo in cartao[1]:
                if isinstance(campo, list) and len(campo) == 4 and campo[0] in ("fn", "org"):
                    valor = campo[3]
                    if isinstance(valor, list):
                        valor = " · ".join(v for v in valor if isinstance(v, str) and v.strip())
                    if isinstance(valor, str) and valor.strip():
                        campos[campo[0]] = valor.strip()
        titular = campos.get("org") or campos.get("fn")
        documento = documento_mascarado(entidade)
        if titular or documento:
            break
    eventos = {}
    for evento in lista_rdap(dados, "events"):
        if not isinstance(evento, dict) or evento.get("eventAction") not in ("registration", "expiration"):
            continue
        try:
            data = datetime.fromisoformat(evento["eventDate"].replace("Z", "+00:00"))
        except (AttributeError, KeyError, ValueError):
            continue
        eventos[evento["eventAction"]] = data.replace(tzinfo=data.tzinfo or timezone.utc).isoformat()
    criacao = eventos.get("registration")
    idade = (datetime.now(timezone.utc) - datetime.fromisoformat(criacao)).days if criacao else None
    return {"dominio": dominio, "titular": titular, "documento": documento, "criacao": criacao,
            "expiracao": eventos.get("expiration"), "idade_dias": idade,
            "status": [v for v in lista_rdap(dados, "status") if isinstance(v, str)]}


def certificado_tls(host, conectar):
    try:
        with conectar() as conexao, ssl.create_default_context().wrap_socket(
            conexao, server_hostname=host,
        ) as tls:
            cert = tls.getpeercert()
        emissor = {campo: valor for atributos in cert["issuer"] for campo, valor in atributos}
        inicio = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notBefore"]), timezone.utc)
        fim = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), timezone.utc)
        return {"status": "valido", "emissor": emissor.get("organizationName") or emissor.get("commonName"),
                "valido_de": inicio.isoformat(), "valido_ate": fim.isoformat(),
                "dias_restantes": (fim - datetime.now(timezone.utc)).days}
    except ssl.SSLCertVerificationError as erro:
        return {"status": "invalido", "erro": erro.verify_message}
    except (OSError, ValueError, KeyError):
        return {"status": "indisponivel", "erro": "Não foi possível verificar o TLS na porta 443."}


def confiabilidade(rdap, tls, cabecalhos, https=True):
    avisos = []
    idade = rdap.get("idade_dias")
    pontos = 0
    observacoes = 0
    if idade is not None:
        observacoes += 1
        if idade < 90:
            avisos.append("Domínio registrado há menos de 90 dias.")
        else:
            pontos += 20
    expiracao = rdap.get("expiracao")
    status_rdap = {status.casefold() for status in rdap.get("status", [])}
    if expiracao or status_rdap:
        observacoes += 1
        if (expiracao and datetime.fromisoformat(expiracao) <= datetime.now(timezone.utc)) or (
            status_rdap & {"inactive", "pending delete", "client hold", "server hold", "redemption period"}
        ):
            avisos.append("O registro do domínio informa expiração ou status restritivo.")
        else:
            pontos += 10
    if tls["status"] == "valido":
        observacoes += 1
        pontos += 45
        if tls["dias_restantes"] < 14:
            avisos.append("O certificado TLS vence em menos de 14 dias.")
        else:
            pontos += 5
    else:
        if tls["status"] == "invalido":
            observacoes += 1
        avisos.append("Certificado TLS válido não confirmado.")
    if cabecalhos is not None:
        observacoes += 1
        pontos += 5 * sum(presente for nome, presente in cabecalhos.items()
                          if https or nome != "Strict-Transport-Security")
    nivel = "Confiável" if pontos >= 80 and not avisos else "Atenção"
    if observacoes >= 2 and tls["status"] == "invalido" and pontos < 40:
        nivel = "Suspeito"
    return {"indice": pontos if observacoes else None, "selo": nivel, "avisos": avisos,
            "registro": rdap, "tls": tls, "cabecalhos": cabecalhos}


def main():
    parser = argparse.ArgumentParser(description="Auditoria de links internos e metadados HTML")
    entrada = parser.add_mutually_exclusive_group(required=True)
    entrada.add_argument("--url")
    entrada.add_argument("--demo", action="store_true")
    parser.add_argument("--limite", type=int, default=20)
    args = parser.parse_args()
    if not 1 <= args.limite <= 100:
        parser.error("Escolha um limite entre 1 e 100 URLs.")
    inicio = "https://exemplo.invalid/"
    if args.demo:
        paginas = {
            inicio: (200, '<html lang="pt-BR"><title>Estúdio</title><h1>Portfólio</h1>'
                           '<a href="/contato">Contato</a><a href="/servicos">Serviços</a>'
                           '<img src="foto.jpg">', None),
            inicio + "contato": (404, None, None),
            inicio + "servicos": (200, '<html lang="pt-BR"><title>Estúdio</title><h1>Serviços</h1>'
                                       '<meta name="description" content="Serviços do estúdio.">', None),
        }
        obter = paginas.__getitem__
    else:
        obter = baixar
        inicio = args.url
    try:
        relatorio = auditar(urldefrag(inicio).url, args.limite, obter)
    except ValueError as erro:
        parser.error(str(erro))
    print(json.dumps({"demonstracao": args.demo, **relatorio}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
