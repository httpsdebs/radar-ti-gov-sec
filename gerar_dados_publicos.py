"""Coleta dados públicos para a interface estática, sem usar o cache local do servidor."""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile

from server import PUBLIC_DATA, auditoria, consultar_pncp

SITES = {
    "bcb": "https://www.bcb.gov.br/",
    "ibge": "https://www.ibge.gov.br/",
    "govbr": "https://www.gov.br/pt-br",
    "python": "https://www.python.org/",
    "wikipedia": "https://pt.wikipedia.org/",
}


def coletar_seo(url):
    relatorio = auditoria({"url": url})
    if relatorio["resultados"][0]["status_http"] is None:
        raise OSError("O site não respondeu por HTTP.")
    return {**relatorio, "gerado_em": datetime.now(timezone.utc).isoformat()}


def ler_anterior(arquivo):
    try:
        dados = json.loads(arquivo.read_text(encoding="utf-8"))
        if isinstance(dados, dict) and isinstance(dados.get("relatorios"), dict):
            return dados["relatorios"]
    except (OSError, ValueError):
        pass
    return {}


def salvar(arquivo, relatorios):
    temporario = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=arquivo.parent, delete=False) as saida:
            temporario = Path(saida.name)
            json.dump({"relatorios": relatorios}, saida, ensure_ascii=False, allow_nan=False)
            saida.write("\n")
        temporario.replace(arquivo)
    finally:
        if temporario:
            temporario.unlink(missing_ok=True)


def atualizar(nome, alvos, coletar, *, workers=3):
    arquivo = PUBLIC_DATA / f"{nome}.json"
    anteriores = ler_anterior(arquivo)
    relatorios = {chave: anteriores[chave] for chave in alvos if chave in anteriores}
    falhas = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        consultas = {chave: executor.submit(coletar, alvo) for chave, alvo in alvos.items()}
        for chave, consulta in consultas.items():
            try:
                relatorios[chave] = consulta.result()
            except (OSError, ValueError, HTTPException) as erro:
                falhas += 1
                print(f"{nome}/{chave}: {erro}", file=sys.stderr)
            else:
                print(f"{nome}/{chave}: coleta concluída.")
    if falhas < len(alvos):
        salvar(arquivo, relatorios)
    return falhas


def main():
    PUBLIC_DATA.mkdir(parents=True, exist_ok=True)
    fim = (datetime.now(timezone.utc) - timedelta(hours=3)).date()
    inicio = fim - timedelta(days=14)
    falhas = atualizar(
        "pncp", {"SP": "SP", "RJ": "RJ"},
        lambda uf: consultar_pncp(uf, inicio, fim, paginas=2),
        workers=1,
    )
    falhas += atualizar("seo", SITES, coletar_seo)
    return int(bool(falhas))


if __name__ == "__main__":
    sys.exit(main())
