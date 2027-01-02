# test_otros_activos.py
# Comprueba que los "otros activos" del panel (config.OTROS) no estropean nada.

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

import config
import dashboard
import descargar_datos


def precios(fechas, cierres):
    return pd.DataFrame({"cierre": cierres}, index=pd.to_datetime(fechas))


class TestOtrosActivos(unittest.TestCase):
    def test_van_en_una_lista_aparte(self):
        # Si entraran en TODOS, mezclarían fines de semana en la exploración.
        self.assertFalse(set(config.OTROS) & set(config.TODOS))

    def test_ignora_dias_sin_terminar(self):
        # A las 23:00 UTC del 22/12 la bolsa ya cerró, pero el día de Bitcoin no.
        tabla = precios(["2026-12-20", "2026-12-21", "2026-12-22"], [100.0, 110.0, 500.0])
        with patch("almacen.leer_diario", return_value=tabla):
            filas = dashboard.resumen_otros(pd.Timestamp("2026-12-22"), pd.Timestamp("2026-12-22"))
        por_nombre = {f["nombre"]: f for f in filas}
        self.assertEqual(por_nombre["Nvidia"]["precio"], 500.0)
        self.assertEqual(por_nombre["Bitcoin"]["precio"], 110.0)
        self.assertAlmostEqual(por_nombre["Bitcoin"]["dia"], 0.10)
        self.assertIsNone(por_nombre["Bitcoin"]["ano"])  # no hay un año de datos

    def test_no_pasa_del_ultimo_cierre_de_bolsa(self):
        # Con la bolsa abierta el 22/12, el último día cerrado es el 21/12.
        tabla = precios(["2026-12-18", "2026-12-21", "2026-12-22"], [100.0, 110.0, 500.0])
        with patch("almacen.leer_diario", return_value=tabla):
            filas = dashboard.resumen_otros(pd.Timestamp("2026-12-21"), pd.Timestamp("2026-12-22"))
        self.assertTrue(all(f["precio"] == 110.0 for f in filas))

    def test_sin_datos_no_aparece(self):
        with patch("almacen.leer_diario", return_value=precios([], [])):
            filas = dashboard.resumen_otros(pd.Timestamp("2026-12-21"), pd.Timestamp("2026-12-22"))
        self.assertEqual(dashboard.bloque_otros(filas, pd.Timestamp("2026-12-21")), "")

    def test_un_fallo_no_detiene_la_descarga(self):
        with patch("descargar_datos.descargar_con_reintentos", return_value=None):
            self.assertEqual(descargar_datos.descargar_otros(), list(config.OTROS))


if __name__ == "__main__":
    unittest.main()
