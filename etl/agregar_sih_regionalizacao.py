"""
Agrega o SIH/RD histórico de São Paulo para análise territorial.

Lê os Parquets mensais já baixados em dados/sih_historico_sp e produz
tabelas agregadas, sem alterar os arquivos originais nem o ETL oncológico.

Saídas em dados/sih_historico_sp/analise_territorial/:
- fluxo_mensal_residencia_atendimento.csv
- municipio_mensal_residencia.csv
- municipio_mensal_atendimento.csv
- auditoria_competencias.csv
- auditoria_esquemas.csv
- resumo_execucao.json

Importante:
- Contagem de registros = linhas de AIH/RD no arquivo.
- AIHs distintas = N_AIH não nulo distinto; não assumir equivalência perfeita
  entre linha, AIH e episódio clínico sem auditoria adicional.
- VAL_TOT e componentes são valores registrados na AIH, não transferência
  financeira nem despesa liquidada do ente público.
- MUNIC_RES e MUNIC_MOV são preservados como códigos textuais, sem conversão
  para código IBGE de 7 dígitos.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "dados" / "sih_historico_sp"
OUTPUT = SOURCE / "analise_territorial"

GROUP_FLOW = ["ANO_CMPT", "MES_CMPT", "MUNIC_RES", "MUNIC_MOV"]
GROUP_RES = ["ANO_CMPT", "MES_CMPT", "MUNIC_RES"]
GROUP_MOV = ["ANO_CMPT", "MES_CMPT", "MUNIC_MOV"]

VALUE_COLS = [
    "VAL_TOT", "VAL_SH", "VAL_SP", "VAL_SADT", "VAL_RN",
    "VAL_ACOMP", "VAL_ORTP", "VAL_SANGUE", "VAL_SADTSR",
    "VAL_TRANSP", "VAL_OBSANG", "VAL_PED1AC", "VAL_UTI",
    "VAL_SH_FED", "VAL_SP_FED", "VAL_SH_GES", "VAL_SP_GES",
    "VAL_UCI",
]
COUNT_COLS = ["DIAS_PERM", "QT_DIARIAS", "MORTE"]
REQUIRED = ["ANO_CMPT", "MES_CMPT", "MUNIC_RES", "MUNIC_MOV", "N_AIH"]


def normalize_code(series: pd.Series) -> pd.Series:
    """Preserva códigos como texto e não inventa zeros ou conversões IBGE."""
    result = series.astype("string").str.strip()
    result = result.replace({"": pd.NA, "nan": pd.NA, "None": pd.NA, "<NA>": pd.NA})
    return result


def numeric(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0)


def aggregate(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    work = df.copy()
    for col in VALUE_COLS + COUNT_COLS:
        if col not in work.columns:
            work[col] = 0
        work[col] = numeric(work[col])

    if "N_AIH" not in work.columns:
        work["N_AIH"] = pd.NA

    grouped = work.groupby(keys, dropna=False, observed=True)
    result = grouped.size().rename("REGISTROS_RD").to_frame()
    result["AIH_DISTINTAS"] = grouped["N_AIH"].nunique(dropna=True)

    for col in VALUE_COLS + COUNT_COLS:
        result[col + "_SOMA"] = grouped[col].sum(min_count=1)

    return result.reset_index()


def main() -> int:
    if not SOURCE.exists():
        raise SystemExit(f"Diretório de dados não encontrado: {SOURCE}")

    files = sorted(SOURCE.glob("ano=*/mes=*/sih.parquet"))
    if not files:
        raise SystemExit(f"Nenhum Parquet mensal encontrado em {SOURCE}")

    OUTPUT.mkdir(parents=True, exist_ok=True)

    flow_parts = []
    res_parts = []
    mov_parts = []
    coverage = []
    schemas = []
    total_rows = 0
    all_columns = set()

    for path in files:
        try:
            df = pd.read_parquet(path)
            rows = len(df)
            total_rows += rows
            year = path.parent.parent.name.replace("ano=", "")
            month = path.parent.name.replace("mes=", "")

            for col in df.columns:
                all_columns.add(str(col))

            missing = [c for c in REQUIRED if c not in df.columns]
            schema_signature = "|".join(sorted(map(str, df.columns)))
            schemas.append({
                "arquivo": str(path.relative_to(ROOT)),
                "ano_pasta": year,
                "mes_pasta": month,
                "linhas": rows,
                "colunas": len(df.columns),
                "campos_obrigatorios_ausentes": ";".join(missing),
                "assinatura_esquema": schema_signature,
            })

            if missing:
                coverage.append({
                    "ano": year, "mes": month, "arquivo": str(path),
                    "status": "IGNORADO_CAMPOS_OBRIGATORIOS_AUSENTES",
                    "linhas": rows, "motivo": ";".join(missing),
                })
                print(f"[AVISO] {path}: campos ausentes {missing}; competência não agregada.")
                continue

            for col in ["ANO_CMPT", "MES_CMPT"]:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")
            for col in ["MUNIC_RES", "MUNIC_MOV", "N_AIH"]:
                df[col] = normalize_code(df[col])

            # Usa competência declarada nos dados; mantém pasta para auditoria.
            invalid_period = df["ANO_CMPT"].isna() | df["MES_CMPT"].isna()
            df = df.loc[~invalid_period].copy()

            flow_parts.append(aggregate(df, GROUP_FLOW))
            res_parts.append(aggregate(df, GROUP_RES))
            mov_parts.append(aggregate(df, GROUP_MOV))

            coverage.append({
                "ano": year, "mes": month, "arquivo": str(path),
                "status": "AGREGADO", "linhas": rows,
                "linhas_com_competencia_invalida": int(invalid_period.sum()),
                "campos": len(df.columns),
            })
            print(f"[OK] {year}/{month}: {rows:,} linhas lidas e agregadas.")

        except Exception as exc:
            coverage.append({
                "ano": path.parent.parent.name.replace("ano=", ""),
                "mes": path.parent.name.replace("mes=", ""),
                "arquivo": str(path), "status": "ERRO",
                "linhas": None, "motivo": f"{type(exc).__name__}: {exc}",
            })
            print(f"[ERRO] {path}: {type(exc).__name__}: {exc}")

    if not flow_parts:
        raise SystemExit("Nenhuma competência pôde ser agregada.")

    outputs = {
        "fluxo_mensal_residencia_atendimento.csv": pd.concat(
            flow_parts, ignore_index=True
        ).groupby(GROUP_FLOW, dropna=False, as_index=False).sum(numeric_only=True),
        "municipio_mensal_residencia.csv": pd.concat(
            res_parts, ignore_index=True
        ).groupby(GROUP_RES, dropna=False, as_index=False).sum(numeric_only=True),
        "municipio_mensal_atendimento.csv": pd.concat(
            mov_parts, ignore_index=True
        ).groupby(GROUP_MOV, dropna=False, as_index=False).sum(numeric_only=True),
    }

    for name, table in outputs.items():
        table.to_csv(OUTPUT / name, index=False, encoding="utf-8-sig")

    pd.DataFrame(coverage).to_csv(
        OUTPUT / "auditoria_competencias.csv", index=False, encoding="utf-8-sig"
    )
    pd.DataFrame(schemas).to_csv(
        OUTPUT / "auditoria_esquemas.csv", index=False, encoding="utf-8-sig"
    )

    summary = {
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "diretorio_origem": str(SOURCE),
        "diretorio_saida": str(OUTPUT),
        "arquivos_parquet_encontrados": len(files),
        "linhas_lidas_total": total_rows,
        "competencias_agregadas": sum(x["status"] == "AGREGADO" for x in coverage),
        "competencias_com_erro_ou_ignoradas": sum(x["status"] != "AGREGADO" for x in coverage),
        "colunas_encontradas_na_serie": sorted(all_columns),
        "arquivos_gerados": list(outputs) + [
            "auditoria_competencias.csv", "auditoria_esquemas.csv"
        ],
        "ressalvas": [
            "SIH/RD representa registros de produção hospitalar/AIH.",
            "Valores da AIH não equivalem a transferências financeiras ou despesas liquidadas.",
            "Códigos municipais foram preservados como texto; ainda precisam de tabela oficial de correspondência.",
            "Mudanças históricas de esquema precisam de harmonização substantiva antes de comparações temporais."
        ],
    }
    (OUTPUT / "resumo_execucao.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    print("\n=== RESUMO DA AGREGAÇÃO TERRITORIAL SIH/SP ===")
    print(f"Arquivos Parquet encontrados: {len(files)}")
    print(f"Linhas lidas: {total_rows:,}")
    print(f"Competências agregadas: {summary['competencias_agregadas']}")
    print(f"Competências com erro/ignoradas: {summary['competencias_com_erro_ou_ignoradas']}")
    print(f"Saídas: {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
