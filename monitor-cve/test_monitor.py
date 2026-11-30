import io
import json
import unittest
from datetime import date
from unittest.mock import patch
from urllib.error import HTTPError

import monitor


class MonitorTest(unittest.TestCase):
    def test_normaliza_inventario_e_recusa_faixa(self):
        primeiro = {"ecosystem": "PyPI", "name": "Meu_Pacote", "version": "1.0"}
        repetido = {**primeiro, "name": "meu-pacote"}
        outro = {**primeiro, "version": "2.0"}
        self.assertEqual(monitor.validar_stack([primeiro, repetido, outro]), [primeiro, outro])
        with self.assertRaisesRegex(ValueError, "versão instalada"):
            monitor.validar_stack([primeiro, {**primeiro, "version": ">=1.0"}])

    def test_lockfile_usa_nome_original_do_alias_e_inclui_transitivas(self):
        lock = {"lockfileVersion": 3, "packages": {
            "": {"name": "raiz", "version": "1.0.0"},
            "node_modules/alias": {"name": "pacote-real", "version": "1.0.0"},
            "node_modules/@org/lib": {"version": "2.0.0"},
            "node_modules/@org/lib/node_modules/pacote-real": {"version": "1.0.0"},
            "node_modules/local": {"link": True, "resolved": "packages/local"},
            "packages/nao_instalado": {"version": "2.0.0"},
        }}
        pacotes, ignorados = monitor.ler_package_lock(lock)
        self.assertEqual([pacote["name"] for pacote in pacotes], ["pacote-real", "@org/lib"])
        self.assertEqual(ignorados, 1)

    @patch.object(monitor, "solicitar")
    def test_paginacao_continua_com_lote_vazio(self, solicitar):
        solicitar.side_effect = [{"next_page_token": "pagina"}, {"vulns": [{"id": "EXEMPLO"}]}]
        self.assertEqual(list(monitor.consultar(monitor.EXEMPLO)), [{"id": "EXEMPLO"}])
        self.assertEqual(solicitar.call_args.args[0]["page_token"], "pagina")

    @patch.object(monitor, "solicitar", return_value={"next_page_token": "repetida"})
    def test_token_repetido_falha_sem_loop(self, solicitar):
        with self.assertRaisesRegex(ValueError, "paginação inválida"):
            list(monitor.consultar(monitor.EXEMPLO))
        self.assertEqual(solicitar.call_count, 2)

    @patch.object(monitor, "sleep")
    @patch.object(monitor, "urlopen")
    def test_reconsulta_apos_limite_temporario(self, urlopen, sleep):
        urlopen.side_effect = [HTTPError(monitor.OSV_QUERY, 429, "limite", {"Retry-After": "2"}, None),
                               io.BytesIO(json.dumps({"vulns": []}).encode())]
        self.assertEqual(monitor.solicitar({}), {"vulns": []})
        sleep.assert_called_once_with(2)

    def test_resumo_preserva_correcao_por_pacote_e_prioriza_severidade(self):
        pacote = {"ecosystem": "PyPI", "name": "Meu_Pacote", "version": "1.0"}
        data = date(2026, 11, 29)
        avisos = [
            {"id": "DEMO-OLD", "published": "2020-01-01"},
            {"id": "DEMO-WITHDRAWN", "withdrawn": "2026-11-29"},
            {"id": "CVE-2026-1234", "published": data.isoformat(),
             "database_specific": {"severity": "critical"},
             "affected": [
                 {"package": {"ecosystem": "PyPI", "name": "meu-pacote"},
                  "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": "1.1"}]}]},
                 {"package": {"ecosystem": "PyPI", "name": "outro"},
                  "ranges": [{"type": "ECOSYSTEM", "events": [{"fixed": "9.9"}]}]},
             ]},
        ]
        resultados = monitor.resumir(pacote, avisos, data, data)
        principal = resultados[0]
        self.assertEqual(principal["cves"], ["CVE-2026-1234"])
        self.assertEqual(principal["versoes_de_correcao_informadas"], ["1.1"])
        self.assertTrue(principal["publicado_ou_atualizado_na_semana"])
        self.assertEqual(principal["acao"], "revisar_correcao")
        self.assertEqual(len(resultados), 2)
        stats = monitor.estatisticas([{"avisos": resultados}, {"avisos": resultados}])
        self.assertEqual(stats["avisos_ativos"], 2)
        self.assertEqual(stats["avisos_prioritarios"], 1)
        self.assertEqual(stats["avisos_sem_correcao_informada"], 1)


if __name__ == "__main__":
    unittest.main()
