"""
Extração histórica do SIH/SUS para São Paulo, sem filtros clínicos.

Finalidade: produzir uma base mensal de internações para análises territoriais
e de regionalização. Não altera os CSVs oncológicos usados pelo MISM2.

Compatibilidade: mesma interface PySUS já usada em etl/baixar_sih_sp.py:
PySUS(), query(dataset="sih", group="RD", state="SP", year=AAAA),
download(arquivo) e leitura do resultado com pandas.read_parquet().

Execução:
    py -3.12 etl\\baixar_sih_historico_sp.py
    py -3.12 etl\\baixar_sih_historico_sp.py --inicio 2010 --fim 2025

Cada competência é salva separadamente. O processo pode ser interrompido e
retomado: arquivos mensais já concluídos são preservados e ignorados.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import traceback
from datetime import datetime
from pathlib import Path

import pandas as pd

ESTADO = "SP"
DATASET = "sih"
GRUPO = "RD"
ANO_INICIAL_PADRAO = 2008
ANO_FINAL_PADRAO = 2025
TENTATIVAS = 4
ESPERA_INICIAL = 10

# etl/.. -> raiz do MISM2/dados/sih_historico_sp
RAIZ_PROJETO = Path(__file__).resolve().parents[1]
PASTA_SAIDA = RAIZ_PROJETO / "dados" / "sih_historico_sp"
PASTA_TEMP = PASTA_SAIDA / "_temporarios"
PADRAO_ARQUIVO = re.compile(r"^RDSP(?P<ano>\\d{2})(?P<mes>\\d{2})", re.I)


def nome_arquivo(arquivo) -> str:
    for atributo in ("name", "filename", "basename", "path"):
        valor = getattr(arquivo, atributo, None)
        if valor:
            return Path(str(valor)).name
    return Path(str(arquivo)).name


def competencia_do_arquivo(nome: str):
    """Retorna (ano, mês) para nomes como RDSP0801.dbc ou RDSP2501.dbc."""
    encontrado = PADRAO_ARQUIVO.match(Path(nome).name)
    if not encontrado:
        return None
    ano = 2000 + int(encontrado.group("ano"))
    mes = int(encontrado.group("mes"))
    if not 1 <= mes <= 12:
        return None
    return ano, mes


def caminho_mes(ano: int, mes: int) -> Path:
    return PASTA_SAIDA / f"ano={ano}" / f"mes={mes:02d}" / "sih.parquet"


def mes_concluido(ano: int, mes: int) -> bool:
    caminho = caminho_mes(ano, mes)
    return caminho.is_file() and caminho.stat().st_size > 0


def caminho_baixado(resultado) -> Path:
    valor = getattr(resultado, "path", resultado)
    caminho = Path(str(valor))
    if not caminho.exists():
        raise FileNotFoundError(f"PySUS informou arquivo inexistente: {caminho}")
    return caminho


def remover_temporario(caminho: Path) -> None:
    try:
        if caminho.is_dir():
            shutil.rmtree(caminho)
        elif caminho.exists():
            caminho.unlink()
    except OSError as erro:
        print(f"  AVISO: não foi possível remover temporário {caminho}: {erro}")


async def tentar_n_vezes(descricao, operacao):
    espera = ESPERA_INICIAL
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            return await operacao(), None
        except Exception as erro:
            detalhe = f"{type(erro).__name__}: {erro}"
            print(f"  Falha em {descricao}, tentativa {tentativa}/{TENTATIVAS}: {detalhe}")
            if tentativa == TENTATIVAS:
                return None, detalhe + "\\n" + traceback.format_exc(limit=3)
            await asyncio.sleep(espera)
            espera *= 2
    return None, "falha sem detalhe"


def salvar_competencia(ano: int, mes: int, partes: list[pd.DataFrame], nomes: list[str]):
    if not partes:
        raise ValueError("Nenhuma parte foi baixada para a competência.")

    # A concatenação fica limitada a um mês, nunca à série histórica inteira.
    df = pd.concat(partes, ignore_index=True)
    if df.empty:
        print(f"  {ano}/{mes:02d}: arquivo válido, mas sem registros.")
    if df.columns.duplicated().any():
        duplicadas = df.columns[df.columns.duplicated()].tolist()
        raise ValueError(f"Colunas duplicadas no resultado: {duplicadas}")

    destino = caminho_mes(ano, mes)
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporario = destino.with_suffix(".parquet.tmp")

    try:
        df.to_parquet(temporario, index=False)
        temporario.replace(destino)
    finally:
        if temporario.exists():
            temporario.unlink()

    metadados = {
        "estado": ESTADO,
        "dataset": DATASET,
        "grupo": GRUPO,
        "ano": ano,
        "mes": mes,
        "linhas": int(len(df)),
        "colunas": [str(c) for c in df.columns],
        "arquivos_origem": nomes,
        "extraido_em": datetime.now().isoformat(timespec="seconds"),
        "filtro_aplicado": None,
        "observacao": "Dados integrais do arquivo SIH/RD de SP; sem filtro por sexo, CID ou município de residência."
    }
    destino.with_suffix(".json").write_text(
        json.dumps(metadados, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    return len(df), list(df.columns)


async def executar(ano_inicial: int, ano_final: int, pysus_cls=None) -> int:
    if ano_inicial < 2000 or ano_final > 2099 or ano_inicial > ano_final:
        raise ValueError("Informe um intervalo válido de anos entre 2000 e 2099.")

    if pysus_cls is None:
        from pysus import PySUS as pysus_cls

    PASTA_SAIDA.mkdir(parents=True, exist_ok=True)
    PASTA_TEMP.mkdir(parents=True, exist_ok=True)

    falhas = []
    ausentes_na_fonte = []
    total_linhas = 0
    total_meses_novos = 0

    async with pysus_cls() as cliente:
        for ano in range(ano_inicial, ano_final + 1):
            pendentes = [m for m in range(1, 13) if not mes_concluido(ano, m)]
            if not pendentes:
                print(f"\\n{ano}: 12 competências já concluídas.")
                continue

            print(f"\\nConsultando SIH/RD de SP: {ano}")
            arquivos, erro = await tentar_n_vezes(
                f"consulta {ano}",
                lambda: cliente.query(
                    dataset=DATASET, group=GRUPO, state=ESTADO, year=ano
                )
            )
            if erro:
                falhas.append((ano, None, erro))
                continue

            por_mes = {}
            nomes_nao_reconhecidos = []
            for arquivo in arquivos or []:
                nome = nome_arquivo(arquivo)
                competencia = competencia_do_arquivo(nome)
                if competencia is None:
                    nomes_nao_reconhecidos.append(nome)
                    continue
                ano_arquivo, mes = competencia
                if ano_arquivo == ano:
                    por_mes.setdefault(mes, []).append(arquivo)

            print(
                f"  DATASUS/PySUS listou {len(arquivos or [])} arquivo(s); "
                f"competências reconhecidas: {len(por_mes)}/12."
            )
            if nomes_nao_reconhecidos:
                print("  Arquivos não reconhecidos pelo padrão RDSPaaMM:")
                for nome in nomes_nao_reconhecidos[:10]:
                    print(f"    - {nome}")

            for mes in pendentes:
                lista = por_mes.get(mes, [])
                if not lista:
                    ausentes_na_fonte.append((ano, mes))
                    print(f"  {ano}/{mes:02d}: não listado pela fonte; não será inventado.")
                    continue

                partes = []
                nomes = []
                erro_mes = None

                for arquivo in lista:
                    nome = nome_arquivo(arquivo)
                    nomes.append(nome)
                    print(f"  {ano}/{mes:02d}: baixando {nome}...")

                    baixado, erro_download = await tentar_n_vezes(
                        nome, lambda arquivo=arquivo: cliente.download(arquivo)
                    )
                    if erro_download:
                        erro_mes = erro_download
                        break

                    local = caminho_baixado(baixado)
                    try:
                        partes.append(pd.read_parquet(local))
                    except Exception as erro_leitura:
                        erro_mes = f"Falha lendo {local}: {type(erro_leitura).__name__}: {erro_leitura}"
                        break
                    finally:
                        remover_temporario(local)

                if erro_mes:
                    falhas.append((ano, mes, erro_mes))
                    print(f"  {ano}/{mes:02d}: FALHOU: {erro_mes.splitlines()[0]}")
                    continue

                try:
                    linhas, colunas = salvar_competencia(ano, mes, partes, nomes)
                    total_linhas += linhas
                    total_meses_novos += 1
                    print(f"  {ano}/{mes:02d}: salvo; {linhas:,} registros; {len(colunas)} colunas.")
                    del partes
                except Exception as erro_gravacao:
                    falhas.append((ano, mes, f"{type(erro_gravacao).__name__}: {erro_gravacao}"))
                    print(f"  {ano}/{mes:02d}: ERRO ao gravar: {erro_gravacao}")

    print("\\n" + "=" * 68)
    print("RESUMO DA EXTRAÇÃO HISTÓRICA SIH/SP")
    print(f"Intervalo solicitado: {ano_inicial}-{ano_final}")
    print(f"Novas competências gravadas: {total_meses_novos}")
    print(f"Registros gravados nesta execução: {total_linhas:,}")
    print(f"Competências não listadas pela fonte: {len(ausentes_na_fonte)}")
    print(f"Falhas de consulta/download/gravação: {len(falhas)}")
    print(f"Destino: {PASTA_SAIDA}")

    if ausentes_na_fonte:
        print("\\nNão listadas pela fonte:")
        print(", ".join(f"{a}/{m:02d}" for a, m in ausentes_na_fonte))
    if falhas:
        print("\\nFalhas que precisam de nova tentativa:")
        for ano, mes, motivo in falhas:
            competencia = f"{ano}/{mes:02d}" if mes else str(ano)
            print(f"  {competencia}: {motivo.splitlines()[0]}")

    # 1 = houve falha real; meses ausentes na listagem são relatados separadamente.
    return 1 if falhas else 0


def main():
    parser = argparse.ArgumentParser(
        description="Baixa SIH/RD de SP por competência, sem filtros, com retomada."
    )
    parser.add_argument("--inicio", type=int, default=ANO_INICIAL_PADRAO)
    parser.add_argument("--fim", type=int, default=ANO_FINAL_PADRAO)
    args = parser.parse_args()
    return asyncio.run(executar(args.inicio, args.fim))


if __name__ == "__main__":
    raise SystemExit(main())
