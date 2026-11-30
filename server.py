"""API local do Observatório, sem dependências externas."""
import argparse
import importlib.util
import ipaddress
import json
import logging
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from tempfile import NamedTemporaryFile
from threading import Lock
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent
CACHE_PNCP = ROOT / "cache_pncp.json"
PUBLIC_DATA = ROOT / "interface" / "data"
CACHE_PNCP_LOCK = Lock()


def carregar(caminho):
    spec = importlib.util.spec_from_file_location(caminho.split("/")[0], ROOT / caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


pncp = carregar("licitacoes-ti/monitor.py")
osv = carregar("monitor-cve/monitor.py")
seo = carregar("auditoria-seo/auditar.py")
ARQUIVOS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/osv-browser.js": ("osv-browser.js", "text/javascript"),
    "/app.js": ("app.js", "text/javascript"),
    "/shader.js": ("shader.js", "text/javascript"),
}


class EntradaInvalida(ValueError):
    pass


def ler_cache_pncp():
    try:
        dados = json.loads(CACHE_PNCP.read_text(encoding="utf-8"))
        if (dados.get("demonstracao") is False and isinstance(dados.get("publicacoes"), list)
                and isinstance(dados.get("consulta"), dict) and isinstance(dados.get("gerado_em"), str)):
            return dados
    except (OSError, ValueError, AttributeError):
        pass
    return None


def salvar_cache_pncp(relatorio):
    with CACHE_PNCP_LOCK:
        anterior = ler_cache_pncp()
        if anterior and anterior["gerado_em"] > relatorio["gerado_em"]:
            return
        temporario = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=CACHE_PNCP.parent,
                                    prefix=".cache-pncp-", delete=False) as arquivo:
                temporario = Path(arquivo.name)
                json.dump(relatorio, arquivo, ensure_ascii=False, allow_nan=False)
            temporario.replace(CACHE_PNCP)
        finally:
            if temporario:
                temporario.unlink(missing_ok=True)


def consultar_pncp(uf, inicio, fim, *, tolerar_falhas=False, paginas=10, paralelismo=1):
    return pncp.gerar_relatorio(argparse.Namespace(
        uf=uf, inicio=inicio, fim=fim, modalidade=list(pncp.MODALIDADES_WEB),
        paginas=paginas, tamanho_pagina=50, aceitar_parcial=True, cnpj=None, termo=None,
        demo=False, paralelismo=paralelismo, tolerar_falhas=tolerar_falhas,
    ))


def licitacoes(query):
    params = parse_qs(query, keep_blank_values=True)
    uf = params.get("uf", ["SP"])[0].upper()
    dias = params.get("dias", ["7"])[0]
    if uf not in pncp.UFS or not re.fullmatch(r"[0-9]{1,7}", dias) or int(dias) < 1:
        raise EntradaInvalida("Informe uma UF válida e um período positivo em dias.")
    fim = (datetime.now(timezone.utc) - timedelta(hours=3)).date()
    if int(dias) > fim.toordinal():
        raise EntradaInvalida("O período solicitado ultrapassa o calendário suportado.")
    inicio = fim - timedelta(days=int(dias) - 1)
    try:
        relatorio = consultar_pncp(uf, inicio, fim, tolerar_falhas=True)
    except (OSError, ValueError, HTTPException) as erro:
        cache = ler_cache_pncp()
        if cache is None:
            raise
        logging.exception("Usando a última coleta após falha do PNCP")
        recorte_igual = (cache["consulta"].get("uf"), cache["consulta"].get("inicio"), cache["consulta"].get("fim"))
        aviso = f"{erro} Exibindo a última consulta salva."
        if recorte_igual != (uf, inicio.isoformat(), fim.isoformat()):
            aviso += " A UF ou o período do cache difere da busca solicitada."
        return {**cache, "cache": True, "aviso": aviso}
    falhas = relatorio["consulta"].get("falhas", [])
    if falhas:
        motivos = " · ".join(f'Modalidade {f["modalidade"]}: {f["erro"]}' for f in falhas)
        return {**relatorio, "cache": False, "aviso": f"Resultado parcial do PNCP. {motivos}"}
    try:
        salvar_cache_pncp(relatorio)
    except OSError:
        logging.exception("Falha ao salvar o cache do PNCP")
    return {**relatorio, "cache": False}


def vulnerabilidades(body):
    pacotes = body.get("pacotes")
    ignorados = []
    if "manifesto" in body:
        manifesto = body["manifesto"]
        if not isinstance(manifesto, dict):
            raise EntradaInvalida("Envie um manifesto válido.")
        try:
            pacotes, ignorados = osv.importar_manifesto(manifesto.get("formato"), manifesto.get("conteudo"))
        except ValueError as erro:
            raise EntradaInvalida(str(erro)) from erro
    if not isinstance(pacotes, list) or not pacotes:
        raise EntradaInvalida("Informe ao menos uma tecnologia.")
    inventario = []
    for entrada in pacotes:
        if isinstance(entrada, str):
            entrada = {"name": entrada}
        if not isinstance(entrada, dict):
            raise EntradaInvalida("Informe o nome e o ecossistema de cada pacote.")
        nome, ecossistema, versao = (entrada.get(campo, "") for campo in ("name", "ecosystem", "version"))
        if not all(isinstance(valor, str) and len(valor) <= 200 for valor in (nome, ecossistema, versao)):
            raise EntradaInvalida("Dados de pacote inválidos.")
        nome, ecossistema, versao = nome.strip(), ecossistema.strip(), versao.strip()
        if not ecossistema:
            ecossistema = "npm" if nome.lower() == "next" or nome.startswith("@") else "PyPI"
        nome_valido = (osv.NOME_NPM.fullmatch(nome) if ecossistema == "npm"
                       else re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?", nome))
        if ecossistema not in {"PyPI", "npm"} or not nome_valido:
            raise EntradaInvalida("Informe um nome válido e selecione PyPI ou npm.")
        pacote = {"name": nome, "ecosystem": ecossistema, "version": versao}
        if versao:
            try:
                pacote, = osv.validar_stack([pacote])
            except ValueError as erro:
                raise EntradaInvalida(str(erro)) from erro
        inventario.append(pacote)
    unicos = {}
    for pacote in inventario:
        identidade = (pacote["ecosystem"], osv.identificar(pacote["ecosystem"], pacote["name"]), pacote["version"])
        unicos.setdefault(identidade, pacote)
    if len(unicos) > 150:
        raise EntradaInvalida("O inventário excede 150 dependências únicas. Divida o manifesto.")
    hoje = datetime.now(timezone.utc).date()

    def consultar(pacote):
        avisos = osv.resumir(pacote, osv.consultar(pacote), hoje - timedelta(days=6), hoje)
        return {"pacote": pacote, "avisos": avisos}

    with ThreadPoolExecutor(max_workers=8) as executor:
        stack = list(executor.map(consultar, unicos.values()))
    return {"stack": stack, "ignorados": ignorados}


def destino_publico(url):
    try:
        esquema, host, porta = seo.origem(url)
    except ValueError as erro:
        raise EntradaInvalida("Use uma URL HTTP ou HTTPS válida, sem credenciais.") from erro
    if any(char.isspace() or char in "\\%" for char in host):
        raise EntradaInvalida("Informe um nome de host válido.")
    if urlsplit(url).port not in (None, 443 if esquema == "https" else 80):
        raise EntradaInvalida("Use a porta padrão de HTTP ou HTTPS.")
    enderecos = socket.getaddrinfo(host, porta, type=socket.SOCK_STREAM)
    if not enderecos:
        raise OSError("A resolução do host não retornou endereços.")
    for _, _, _, _, endereco in enderecos:
        ip = ipaddress.ip_address(endereco[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved or getattr(ip, "scope_id", None):
            raise EntradaInvalida("A auditoria aceita apenas endereços públicos.")
    return esquema, host, porta, enderecos


def conectar_publico(enderecos, timeout=5):
    # Usa o endereço já validado para evitar uma segunda resolução DNS.
    for familia, tipo_socket, protocolo, _, endereco in enderecos:
        sock = socket.socket(familia, tipo_socket, protocolo)
        try:
            sock.settimeout(timeout)
            sock.connect(endereco)
            return sock
        except OSError:
            sock.close()
    raise OSError("Não foi possível conectar ao host público.")


def conexao_publica(destino):
    esquema, host, porta, enderecos = destino
    tipo = HTTPSConnection if esquema == "https" else HTTPConnection
    conexao = tipo(host.encode("idna").decode(), porta, timeout=5)
    conexao._create_connection = lambda dns, timeout, source_address: conectar_publico(enderecos, timeout)
    return conexao


def baixar_publico(url, destino=None, capturar=None):
    conexao = None
    try:
        conexao = conexao_publica(destino or destino_publico(url))
        partes = urlsplit(url)
        caminho = quote(partes.path or "/", safe="/%:@!$&'()*+,;=-._~")
        if partes.query:
            caminho += "?" + quote(partes.query, safe="/?%:@!$&'()*+,;=-._~")
        conexao.request("GET", caminho, headers={"User-Agent": "ObservatorioSEO/1.0"})
        with conexao.getresponse() as resposta:
            if capturar is not None:
                capturar.update({nome: bool((resposta.getheader(nome) or "").strip())
                                 for nome in seo.CABECALHOS_PROTECAO})
            if 300 <= resposta.status < 400:
                return resposta.status, None, resposta.getheader("Location")
            if resposta.headers.get_content_type() == "text/html" and resposta.status < 400:
                corpo = resposta.read(1_000_001)
                if len(corpo) > 1_000_000:
                    return resposta.status, None, "HTML acima de 1 MB"
                charset = resposta.headers.get_content_charset() or "utf-8"
                try:
                    html = corpo.decode(charset, errors="replace")
                except LookupError:
                    html = corpo.decode("utf-8", errors="replace")
                return resposta.status, html, None
            return resposta.status, None, None
    except (ValueError, OSError, HTTPException):
        return None, None, "Não foi possível obter a página pública."
    finally:
        if conexao:
            conexao.close()


def consultar_rdap(url):
    for _ in range(5):
        partes = urlsplit(url)
        if partes.scheme != "https":
            raise ValueError("Redirecionamento RDAP sem HTTPS.")
        conexao = conexao_publica(destino_publico(url))
        try:
            caminho = partes.path or "/"
            if partes.query:
                caminho += "?" + partes.query
            conexao.request("GET", caminho, headers={"Accept": "application/rdap+json, application/json",
                                                       "User-Agent": "ObservatorioSEO/2.0"})
            with conexao.getresponse() as resposta:
                if resposta.status == 404:
                    return None
                if resposta.status in (301, 302, 303, 307, 308) and resposta.getheader("Location"):
                    url = urljoin(url, resposta.getheader("Location"))
                    continue
                if resposta.status != 200:
                    raise ValueError(f"RDAP respondeu HTTP {resposta.status}.")
                corpo = resposta.read(512_001)
                if len(corpo) > 512_000:
                    raise ValueError("Resposta RDAP acima do limite.")
                dados = json.loads(corpo)
                if not isinstance(dados, dict) or dados.get("objectClassName") != "domain":
                    raise ValueError("O RDAP não retornou um registro de domínio.")
                return dados
        finally:
            conexao.close()
    raise ValueError("O RDAP excedeu o limite de redirecionamentos.")


def registro_dominio(host):
    dominio = host.rstrip(".").encode("idna").decode().lower()
    try:
        ipaddress.ip_address(dominio)
    except ValueError:
        pass
    else:
        return {"dominio": dominio, "erro": "A URL contém um endereço IP, sem domínio para o RDAP."}
    base = "https://rdap.registro.br/domain/" if dominio.endswith(".br") else "https://rdap.org/domain/"
    partes = dominio.split(".")
    try:
        for removidos in range(min(5, len(partes) - 1)):
            candidato = ".".join(partes[removidos:])
            dados = consultar_rdap(base + quote(candidato, safe=""))
            if dados:
                return {**seo.interpretar_rdap(dados, candidato), "fonte": base + quote(candidato, safe="")}
    except (ValueError, OSError, HTTPException) as erro:
        logging.info("Falha no RDAP para %s: %s", dominio, erro)
        return {"dominio": dominio, "erro": "Consulta RDAP indisponível."}
    return {"dominio": dominio, "erro": "Registro RDAP não encontrado."}


def verificar_tls(url, destino):
    host = destino[1].encode("idna").decode().rstrip(".")
    try:
        if destino[0] != "https":
            url_tls = urlsplit(url)._replace(scheme="https", netloc=urlsplit(url).hostname)
            if ":" in host:
                url_tls = url_tls._replace(netloc=f"[{host}]")
            destino = destino_publico(url_tls.geturl())
        return seo.certificado_tls(host, lambda: conectar_publico(destino[3]))
    except (OSError, ValueError):
        return {"status": "indisponivel", "erro": "Não foi possível verificar o TLS na porta 443."}


def auditoria(body):
    url = body.get("url")
    if not isinstance(url, str) or len(url) > 2048:
        raise EntradaInvalida("Informe uma URL de até 2048 caracteres.")
    url = url.strip()
    destino = destino_publico(url)
    inicio = seo.normalizar(url)
    cabecalhos = {}

    def obter(pagina):
        if pagina == inicio:
            return baixar_publico(pagina, destino, cabecalhos)
        return baixar_publico(pagina)

    with ThreadPoolExecutor(max_workers=2) as executor:
        registro = executor.submit(registro_dominio, destino[1])
        tls = executor.submit(verificar_tls, inicio, destino)
        relatorio = seo.auditar(inicio, 20, obter)
        relatorio["confiabilidade"] = seo.confiabilidade(
            registro.result(), tls.result(), cabecalhos or None, https=destino[0] == "https",
        )
    return relatorio


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def responder(self, status, data, content_type="application/json"):
        if content_type == "application/json":
            data = json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def ler_json(self, limite=16_384):
        if self.headers.get_content_type() != "application/json":
            raise EntradaInvalida("Envie application/json.")
        try:
            tamanho = int(self.headers.get("Content-Length", "0"))
            if not 1 <= tamanho <= limite:
                raise ValueError
            corpo = self.rfile.read(tamanho)
            if len(corpo) != tamanho:
                raise ValueError
            dados = json.loads(corpo)
            if not isinstance(dados, dict):
                raise ValueError
            return dados
        except (ValueError, TimeoutError) as erro:
            raise EntradaInvalida(f"Envie um objeto JSON de até {limite // 1024} KB.") from erro

    def rota(self, metodo):
        host = self.headers.get("Host", "").lower()
        if (not re.fullmatch(r"(?:localhost|127\.0\.0\.1)(?::[0-9]{1,5})?", host)
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            return self.responder(403, {"error": "Acesse o Observatório pelo endereço local."})
        partes = urlsplit(self.path)
        caminho = partes.path
        if caminho == "/observatorio":
            self.send_response(308)
            self.send_header("Location", "/observatorio/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if caminho.startswith("/observatorio/"):
            caminho = caminho.removeprefix("/observatorio")
        if metodo == "GET" and caminho in ARQUIVOS:
            nome, tipo = ARQUIVOS[caminho]
            return self.responder(200, (ROOT / "interface" / nome).read_bytes(), tipo)
        if metodo == "GET" and caminho in {"/data/pncp.json", "/data/seo.json"}:
            try:
                dados = json.loads((PUBLIC_DATA / caminho.rsplit("/", 1)[-1]).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return self.responder(404, {"error": "Relatório público ainda indisponível."})
            return self.responder(200, dados)
        rotas = {
            "/api/health": ("GET", lambda: {"servico": "observatorio"}),
            "/api/licitacoes": ("GET", lambda: licitacoes(partes.query)),
            "/api/cve": ("POST", lambda: vulnerabilidades(self.ler_json(131_072))),
            "/api/seo": ("POST", lambda: auditoria(self.ler_json())),
        }
        if caminho not in rotas:
            return self.responder(404, {"error": "Rota inexistente."})
        esperado, consultar = rotas[caminho]
        if metodo != esperado:
            return self.responder(405, {"error": f"Use {esperado} nesta rota."})
        try:
            relatorio = consultar()
        except EntradaInvalida as erro:
            return self.responder(400, {"error": str(erro)})
        except (OSError, ValueError, KeyError, TypeError, AttributeError, HTTPException) as erro:
            logging.exception("Falha na consulta da rota %s", caminho)
            mensagem = str(erro) if caminho == "/api/licitacoes" else "A fonte não respondeu ou devolveu dados inválidos. Tente novamente."
            return self.responder(502, {"error": mensagem})
        relatorio.setdefault("gerado_em", datetime.now(timezone.utc).isoformat())
        return self.responder(200, relatorio)

    def do_GET(self):
        self.rota("GET")

    def do_POST(self):
        self.rota("POST")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Observatório disponível em http://127.0.0.1:{args.port}/", flush=True)
        server.serve_forever()
