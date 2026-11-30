import io
import unittest
from argparse import Namespace
from datetime import date
from threading import Barrier
from unittest.mock import patch
from urllib.error import HTTPError

from monitor import demonstracao, gerar_relatorio, carregar_pagina


class MonitorTest(unittest.TestCase):
    def args(self, **mudancas):
        campos = dict(demo=False, inicio=date(2025, 5, 1), fim=date(2025, 5, 2),
                      modalidade=[6, 8], paginas=2, tamanho_pagina=100,
                      aceitar_parcial=False, uf="SP", cnpj=None, termo=None)
        return Namespace(**(campos | mudancas))

    @patch("monitor.carregar_pagina")
    def test_paginacao_deduplicacao_e_204(self, carregar):
        feriado, software, nuvem = demonstracao()
        carregar.side_effect = [
            {"data": [feriado], "totalPaginas": 2},
            {"data": [software, feriado], "totalPaginas": 2},
            None,
        ]
        relatorio = gerar_relatorio(self.args())
        self.assertEqual(len(relatorio["publicacoes"]), 2)
        consulta = relatorio["consulta"]
        self.assertTrue(consulta["completa"])
        self.assertEqual(consulta["paginas_lidas"], 3)
        self.assertEqual(consulta["registros_lidos"], 3)
        pedidos = [chamada.args[0] for chamada in carregar.call_args_list]
        self.assertEqual([(p["codigoModalidadeContratacao"], p["pagina"]) for p in pedidos],
                         [(6, 1), (6, 2), (8, 1)])
        self.assertEqual(pedidos[0]["uf"], "SP")

    @patch("monitor.carregar_pagina")
    def test_divide_periodo_e_consulta_modalidades_em_paralelo(self, carregar):
        barreira = Barrier(3)

        def pagina(pedido):
            if pedido["dataFinal"] == "20250531":
                barreira.wait(timeout=3)
            return None

        carregar.side_effect = pagina
        args = self.args(inicio=date(2025, 3, 31), fim=date(2025, 5, 31),
                         modalidade=[6, 8, 4], paralelismo=3)
        resultado = gerar_relatorio(args)
        pedidos = [chamada.args[0] for chamada in carregar.call_args_list]
        for modalidade in args.modalidade:
            self.assertEqual([
                (p["dataInicial"], p["dataFinal"], p["pagina"], p["uf"])
                for p in pedidos if p["codigoModalidadeContratacao"] == modalidade
            ], [("20250502", "20250531", 1, "SP"), ("20250402", "20250501", 1, "SP"),
                ("20250331", "20250401", 1, "SP")])
        self.assertTrue(resultado["consulta"]["completa"])

    @patch("monitor.carregar_pagina")
    def test_link_oficial_e_cnpj_a_partir_do_numero_de_controle(self, carregar):
        item = demonstracao()[0]
        item["numeroControlePNCP"] = "12345678000190-1-000012/2025"
        carregar.return_value = {"data": [item], "totalPaginas": 1}
        publicacao, = gerar_relatorio(self.args(modalidade=[6]))["publicacoes"]
        self.assertEqual(publicacao["cnpj"], "12345678000190")
        self.assertEqual(publicacao["edital"], "https://pncp.gov.br/app/editais/12345678000190/2025/12")
        self.assertEqual(publicacao["modalidade_id"], 6)

    @patch("monitor.carregar_pagina")
    def test_cobertura_parcial_explicita(self, carregar):
        carregar.return_value = {"data": demonstracao(), "totalPaginas": 3}
        args = self.args(modalidade=[6], paginas=1)
        with self.assertRaisesRegex(ValueError, "excedeu"):
            gerar_relatorio(args)
        args.aceitar_parcial = True
        relatorio = gerar_relatorio(args)
        self.assertFalse(relatorio["consulta"]["completa"])
        self.assertEqual(relatorio["consulta"]["cobertura_por_modalidade"][0]["paginas_informadas"], 3)
        self.assertEqual(len(relatorio["publicacoes"]), 3)

    def test_classificacao_literal_sem_acentos(self):
        relatorio = gerar_relatorio(self.args(demo=True, termo=["LICENCAS DE USO", "notebook"]))
        self.assertTrue(relatorio["demonstracao"])
        self.assertEqual([p["id"] for p in relatorio["publicacoes"]], ["DEMO-2"])
        self.assertEqual(relatorio["publicacoes"][0]["termos_encontrados"], ["LICENCAS DE USO"])

    @patch("monitor.time.sleep")
    @patch("monitor.urlopen")
    def test_http_429_retenta_e_respeita_retry_after(self, abrir, dormir):
        erro = HTTPError("https://pncp.gov.br", 429, "Limite", {"Retry-After": "3"}, io.BytesIO())
        resposta = io.BytesIO(b'{"data":[],"totalPaginas":0}')
        resposta.status = 200
        abrir.side_effect = [erro, resposta]
        self.assertEqual(carregar_pagina({"pagina": 1})["data"], [])
        self.assertEqual([c.args[0] for c in dormir.call_args_list], [1.2, 5, 1.2])


if __name__ == "__main__":
    unittest.main()
