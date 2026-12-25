# tests/test_estacionalidad.py
# Pruebas del módulo de estacionalidad.
#
# Cómo se ejecutan:   python -m unittest discover tests

import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import estacionalidad as est  # noqa: E402


class TestEstacionalidad(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.precio = est.cargar_ticker("SPY")

    def test_holm_con_un_ejemplo_hecho_a_mano(self):
        # p ordenados: 0,005·4 = 0,02 · 0,01·3 = 0,03 · 0,03·2 = 0,06 · 0,04·1 = 0,04 → 0,06
        p = pd.Series([0.01, 0.04, 0.03, 0.005])
        np.testing.assert_allclose(est.holm(p), [0.03, 0.06, 0.06, 0.02])

    def test_nombres_de_grupos_unicos(self):
        # En el original "Mar" era a la vez marzo y martes.
        self.assertEqual(len(set(est.MESES + est.DIAS)), 17)

    def test_busqueda_no_mira_la_comprobacion(self):
        # Cambiar los precios a partir del corte no puede alterar la tabla de búsqueda.
        corte = est.calcular_corte(self.precio)
        alterado = self.precio.copy()
        futuro = alterado.index >= corte
        alterado[futuro] = alterado[futuro] * np.linspace(0.5, 2.0, futuro.sum())
        d1, m1 = est.retornos(self.precio)
        d2, m2 = est.retornos(alterado)
        b1 = est.ambas(d1[d1.index < corte], m1[m1.index < corte])
        b2 = est.ambas(d2[d2.index < corte], m2[m2.index < corte])
        pd.testing.assert_frame_equal(b1, b2)

    def test_barajado_rapido_igual_que_el_original(self):
        # La versión rápida debe dar los mismos p que la del script original.
        d, m = est.retornos(self.precio)
        corte = est.calcular_corte(self.precio)
        d, m = d[d.index < corte], m[m.index < corte]
        rng = np.random.default_rng(7)
        for _ in range(3):
            pm, pd_ = rng.permutation(m.values), rng.permutation(d.values)
            lento = est.ambas(pd.Series(pd_, d.index), pd.Series(pm, m.index))["p"].values
            rapido = (est._p_valores(pm, m.index.month.values - 1, 12)
                      + est._p_valores(pd_, d.index.dayofweek.values, 5))
            np.testing.assert_allclose(rapido, lento, rtol=0, atol=1e-15)

    def test_mes_incompleto_se_descarta(self):
        # Cortamos los precios a mitad de un mes: ese mes no debe contar.
        recortado = self.precio.loc[:"2024-06-14"]
        _, mensual = est.retornos(recortado)
        self.assertEqual(mensual.index[-1], pd.Timestamp("2024-05-31"))

    def test_estrategia_sin_lunes_gratis_es_el_producto_sin_los_lunes(self):
        diario, _ = est.retornos(self.precio)
        corte = est.calcular_corte(self.precio)
        e = est.estrategia_sin_lunes(diario, corte)
        d = diario[diario.index >= corte]
        anios = (d.index[-1] - d.index[0]).days / 365.25
        esperado = ((1 + d[d.index.dayofweek != 0]).prod() ** (1 / anios) - 1) * 100
        self.assertAlmostEqual(e["sin_lunes"], esperado, places=9)
        self.assertLess(e["sin_lunes_costos"], e["sin_lunes"])


if __name__ == "__main__":
    unittest.main()
