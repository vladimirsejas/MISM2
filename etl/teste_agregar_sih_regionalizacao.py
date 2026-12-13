"""Testes unitários do agregador SIH/RD; não acessam a base completa."""
import unittest

import pandas as pd

from etl.agregar_sih_regionalizacao import aggregate, normalize_code


class TestAgregacaoSIH(unittest.TestCase):
    def test_codigo_municipal_preservado_como_texto(self):
        valores = pd.Series([355030, None, "035503"])
        resultado = normalize_code(valores)
        self.assertEqual(resultado.iloc[0], "355030")
        self.assertTrue(pd.isna(resultado.iloc[1]))
        self.assertEqual(resultado.iloc[2], "035503")

    def test_agregacao_por_residencia_e_competencia(self):
        df = pd.DataFrame({
            "ANO_CMPT": [2023, 2023, 2023],
            "MES_CMPT": [1, 1, 1],
            "MUNIC_RES": ["355030", "355030", "350950"],
            "MUNIC_MOV": ["355030", "355030", "355030"],
            "N_AIH": ["A1", "A2", "A3"],
            "VAL_TOT": [100.0, 200.0, 50.0],
            "DIAS_PERM": [2, 3, 1],
            "MORTE": [0, 1, 0],
        })
        resultado = aggregate(
            df, ["ANO_CMPT", "MES_CMPT", "MUNIC_RES"]
        )
        sp = resultado.loc[resultado["MUNIC_RES"] == "355030"].iloc[0]
        self.assertEqual(sp["REGISTROS_RD"], 2)
        self.assertEqual(sp["AIH_DISTINTAS"], 2)
        self.assertAlmostEqual(sp["VAL_TOT_SOMA"], 300.0)
        self.assertEqual(sp["DIAS_PERM_SOMA"], 5)
        self.assertEqual(sp["MORTE_SOMA"], 1)

    def test_aihs_nulas_nao_contam_como_distintas(self):
        df = pd.DataFrame({
            "ANO_CMPT": [2023, 2023],
            "MES_CMPT": [1, 1],
            "MUNIC_RES": ["355030", "355030"],
            "N_AIH": [None, None],
            "VAL_TOT": [10, 20],
        })
        resultado = aggregate(
            df, ["ANO_CMPT", "MES_CMPT", "MUNIC_RES"]
        )
        self.assertEqual(resultado.iloc[0]["REGISTROS_RD"], 2)
        self.assertEqual(resultado.iloc[0]["AIH_DISTINTAS"], 0)


if __name__ == "__main__":
    unittest.main()
