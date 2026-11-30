import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError

import server


class PNCPTest(unittest.TestCase):
    def test_cache_preserva_coleta_e_identifica_recorte_diferente(self):
        report = {
            "demonstracao": False,
            "gerado_em": "2025-05-31T20:00:00+00:00",
            "consulta": {"uf": "SP", "inicio": "2025-04-02", "fim": "2025-05-31"},
            "publicacoes": [{"objeto": "Aquisição de notebooks"}],
        }
        with TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "cache_pncp.json"
            with patch.object(server, "CACHE_PNCP", arquivo), patch.object(
                server.pncp, "gerar_relatorio", return_value=report,
            ) as coletar:
                ao_vivo = server.licitacoes("uf=SP&dias=60")
                self.assertFalse(ao_vivo["cache"])
                self.assertTrue(arquivo.exists())
                args = coletar.call_args.args[0]
                self.assertEqual(args.modalidade, [6, 8, 4])
                self.assertEqual(args.paralelismo, 1)
                self.assertEqual((args.fim - args.inicio).days, 59)

                coletar.side_effect = OSError("PNCP indisponível")
                with self.assertLogs(level="ERROR"):
                    cache = server.licitacoes("uf=RJ&dias=7")
                self.assertTrue(cache["cache"])
                self.assertIn("difere", cache["aviso"])
                for campo in ("gerado_em", "consulta", "publicacoes"):
                    self.assertEqual(cache[campo], report[campo])
                self.assertEqual(server.ler_cache_pncp(), report)
                with self.assertRaises(server.EntradaInvalida):
                    server.licitacoes("uf=ZZ&dias=60")


def requisicao(metodo, rota, payload=None):
    sock = Mock()
    corpo = json.dumps(payload).encode() if payload is not None else b""
    cabecalho = (f"{metodo} {rota} HTTP/1.0\r\nHost: 127.0.0.1:8765\r\n"
                 f"Content-Type: application/json\r\nContent-Length: {len(corpo)}\r\n\r\n")
    sock.makefile.return_value = io.BytesIO(cabecalho.encode() + corpo)
    server.Handler(sock, ("127.0.0.1", 12345), None)
    resposta = b"".join(chamada.args[0] for chamada in sock.sendall.call_args_list)
    cabecalhos, _, conteudo = resposta.partition(b"\r\n\r\n")
    return int(cabecalhos.split()[1]), json.loads(conteudo)


@patch.object(server.pncp.time, "sleep", return_value=None)
class IntegracaoTest(unittest.TestCase):
    def test_pncp_usa_50_e_aceita_nulos(self, _dormir):
        def resposta(pedido, timeout):
            self.assertIn("tamanhoPagina=50", pedido.full_url)
            self.assertIn("pagina=1", pedido.full_url)
            dados = io.BytesIO(b'{"data":null,"totalPaginas":null}')
            dados.status = 200
            return dados

        with TemporaryDirectory() as pasta, patch.object(server, "CACHE_PNCP", Path(pasta) / "cache.json"):
            with patch.object(server.pncp, "urlopen", side_effect=resposta):
                status, dados = requisicao("GET", "/api/licitacoes?uf=SP&dias=15")
                self.assertEqual(status, 200)
                self.assertEqual(dados["publicacoes"], [])
        erro = HTTPError(server.pncp.ENDPOINT, 422, "Unprocessable Entity", {},
                         io.BytesIO(b'{"message":"Intervalo indisponivel"}'))
        with patch.object(server.pncp, "urlopen", side_effect=erro), patch.object(server, "ler_cache_pncp", return_value=None):
            with self.assertLogs(level="ERROR"):
                status, dados = requisicao("GET", "/api/licitacoes?uf=SP&dias=15")
        self.assertEqual(status, 502)
        self.assertIn("422: Intervalo indisponivel", dados["error"])

    def test_pncp_postgresql_preserva_modalidade_que_respondeu(self, _dormir):
        from datetime import date

        urls = []
        item = {
            "objetoCompra": "Subscrição PostgreSQL", "valorTotalEstimado": None,
            "orgaoEntidade": {"razaoSocial": "TRF-3 (cenário de teste)", "cnpj": "12345678000190"},
            "anoCompra": 2026, "sequencialCompra": 12, "modalidadeNome": "Pregão - Eletrônico",
            "unidadeOrgao": {"municipioNome": "São Paulo"},
            "dataPublicacaoPncp": "2026-11-25T10:00:00",
            "dataEncerramentoProposta": "2026-12-05T12:00:00",
        }

        def resposta(pedido, timeout):
            url = pedido.full_url
            urls.append(url)
            self.assertEqual(timeout, 20)
            if "codigoModalidadeContratacao=8" in url:
                raise HTTPError(url, 422, "Unprocessable Entity", {}, io.BytesIO())
            corpo = {"data": [None, item], "paginasRestantes": "0"} if "codigoModalidadeContratacao=6" in url else {"data": []}
            dados = io.BytesIO(json.dumps(corpo).encode())
            dados.status = 200
            return dados

        with patch.object(server.pncp, "urlopen", side_effect=resposta):
            relatorio = server.consultar_pncp("SP", date(2026, 11, 20), date(2026, 11, 29), tolerar_falhas=True)
        self.assertIn(server.pncp.ENDPOINT + "?dataInicial=20261120&dataFinal=20261129"
                      "&codigoModalidadeContratacao=6&uf=SP&pagina=1&tamanhoPagina=50", urls)
        self.assertFalse(relatorio["consulta"]["completa"])
        self.assertEqual(relatorio["consulta"]["falhas"][0]["modalidade"], 8)
        publicacao, = relatorio["publicacoes"]
        self.assertEqual(publicacao["edital"], "https://pncp.gov.br/app/editais/12345678000190/2026/12")
        self.assertEqual(publicacao["municipio"], "São Paulo")
        self.assertEqual(publicacao["uf"], "SP")
        self.assertIsNone(publicacao["valor_estimado_brl"])

    def test_pncp_endpoint_retorna_90_dias(self, _dormir):
        from urllib.parse import parse_qs, urlsplit

        pedidos = []

        def resposta(pedido, timeout):
            pedidos.append(parse_qs(urlsplit(pedido.full_url).query))
            dados = io.BytesIO(b'{"data":[]}')
            dados.status = 200
            return dados

        with TemporaryDirectory() as pasta, patch.object(server, "CACHE_PNCP", Path(pasta) / "cache.json"):
            with patch.object(server.pncp, "urlopen", side_effect=resposta):
                status, resultado = requisicao("GET", "/api/licitacoes?uf=SP&dias=90")
        self.assertEqual(status, 200)
        self.assertTrue(resultado["consulta"]["completa"])
        self.assertEqual(len(pedidos), 9)
        self.assertEqual(len({(p["dataInicial"][0], p["dataFinal"][0]) for p in pedidos}), 3)

    def test_importacao_cve_exata_e_por_faixa(self, _dormir):
        manifesto = {"formato": "requirements.txt",
                     "conteudo": "requests==2.19.0\npandas[performance]>=2\n-r local.txt"}
        with patch.object(server.osv, "consultar", return_value=[]):
            status, dados = requisicao("POST", "/api/cve", {"manifesto": manifesto})
        self.assertEqual(status, 200)
        self.assertEqual([(r["pacote"]["name"], r["pacote"]["version"]) for r in dados["stack"]],
                         [("requests", "2.19.0"), ("pandas", "")])
        self.assertEqual(dados["ignorados"], ["Linha 3"])

        pacotes, _ = server.osv.importar_manifesto("package.json", json.dumps({
            "dependencies": {"next": "^14.0.0"}, "devDependencies": {"@scope/tool": "1.2.3"},
        }))
        self.assertEqual([p["version"] for p in pacotes], ["", "1.2.3"])
        self.assertEqual(server.osv.comando_atualizacao(pacotes[1], ["1.3.0"]), "npm install @scope/tool@latest")
        self.assertEqual(server.osv.severidade({"severity": [{
            "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H",
        }]}), "critical")

    def test_seo_mascara_documento_e_sinaliza_registro_recente(self, _dormir):
        from datetime import datetime, timezone

        rdap = {"events": [{"eventAction": "registration", "eventDate": datetime.now(timezone.utc).isoformat()}],
                "entities": [{"roles": ["registrant"], "vcardArray": ["vcard", [["org", {}, "text", "Empresa teste"]]],
                              "publicIds": [{"identifier": "123.456.789-00"}]}]}
        registro = server.seo.interpretar_rdap(rdap, "example.org")
        self.assertEqual(registro["documento"], "CPF ***.***.***-00")
        self.assertEqual(registro["titular"], "Empresa teste")

        def baixar(url, destino, captura):
            captura.update({"Content-Security-Policy": True})
            return 200, "<html><head><title>Teste</title></head></html>", None

        tls = {"status": "valido", "emissor": "AC de teste", "dias_restantes": 30}
        with patch.object(server, "destino_publico", return_value=("https", "example.org", 443, [])):
            with patch.object(server, "registro_dominio", return_value=registro), patch.object(
                server, "verificar_tls", return_value=tls,
            ), patch.object(server, "baixar_publico", side_effect=baixar):
                status, dados = requisicao("POST", "/api/seo", {"url": "https://example.org/"})
        self.assertEqual(status, 200)
        self.assertEqual(dados["resultados"][0]["status_http"], 200)
        self.assertEqual(dados["confiabilidade"]["indice"], 55)
        self.assertIn("menos de 90 dias", dados["confiabilidade"]["avisos"][0])


if __name__ == "__main__":
    unittest.main()
