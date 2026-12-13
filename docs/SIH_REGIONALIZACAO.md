# SIH/RD histórico para análise da regionalização paulista

Este fluxo é separado do ETL oncológico do MISM2. Ele utiliza arquivos SIH/RD mensais de São Paulo baixados pelo PySUS e mantidos localmente em `dados/sih_historico_sp/`.

## Etapas

1. `etl/baixar_sih_sp_regionalizacao.py`: baixa os arquivos mensais sem filtros clínicos, de sexo ou município de residência. Mantém cada competência em Parquet.
2. `etl/agregar_sih_regionalizacao.py`: percorre os Parquets e produz agregações mensais por residência, por atendimento/movimento e por par residência-atendimento.
3. As saídas ficam em `dados/sih_historico_sp/analise_territorial/`.

## Execução no Windows

Na raiz do repositório e com a branch `sih-historico-regionalizacao` ativa:

```powershell
py -3.12 etl\baixar_sih_sp_regionalizacao.py
py -3.12 etl\agregar_sih_regionalizacao.py
```

O download pode ser retomado: competências com Parquet não vazio são ignoradas. A agregação pode ser executada novamente após novos downloads.

## Produtos

- `fluxo_mensal_residencia_atendimento.csv`: competência, município de residência e município de movimento/atendimento.
- `municipio_mensal_residencia.csv`: agregação pela residência.
- `municipio_mensal_atendimento.csv`: agregação pelo município de movimento/atendimento.
- `auditoria_competencias.csv`: competência processada, ignorada ou com erro.
- `auditoria_esquemas.csv`: quantidade e assinatura dos campos por competência.
- `resumo_execucao.json`: resumo da execução e ressalvas.

## Interpretação e limites

- Uma linha do arquivo RD é um registro de produção hospitalar. O total de linhas não deve ser automaticamente chamado de número de pacientes ou episódios clínicos.
- `AIH_DISTINTAS` conta valores distintos não nulos de `N_AIH` dentro do grupo. A relação entre linhas e AIHs deve ser auditada antes de definir o indicador final.
- `VAL_TOT` e seus componentes são valores registrados nas AIHs. Não representam, por si, transferências fundo a fundo, orçamento transferido, despesa empenhada, liquidada ou paga.
- `MUNIC_RES` e `MUNIC_MOV` são códigos municipais do SIH/DATASUS. Permanecem como texto; não devem ser convertidos por regra improvisada para código IBGE de sete dígitos.
- Os esquemas mudam ao longo da série. A auditoria identifica campos ausentes e assinaturas diferentes, mas ainda não substitui uma harmonização semântica por versão do layout.
- A agregação não atribui Região de Saúde, RRAS ou outra regionalização. Isso será feito em etapa posterior, com tabelas oficiais de correspondência município-região válidas para cada período.
- Municípios sem código de residência ou movimento são mantidos como categoria ausente no agrupamento, não descartados silenciosamente.

## Próxima etapa metodológica

Construir e validar a tabela de correspondência dos códigos municipais SIH para códigos IBGE e, em seguida, a matriz histórica município–Região de Saúde/RRAS por vigência. Só depois disso agregar os fluxos conforme cada configuração territorial e comparar com recortes IBGE e cenários alternativos.

## Privacidade e versionamento

Os Parquets e CSVs derivados são dados de trabalho e não devem ser enviados ao GitHub. Mantê-los localmente e fora do versionamento. Compartilhar apenas tabelas agregadas ou amostras estritamente necessárias à auditoria.
