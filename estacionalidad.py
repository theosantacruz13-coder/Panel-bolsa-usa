# estacionalidad.py
# ANÁLISIS EXTRA: ¿hay meses o días de la semana que rinden distinto?
#
# Idea: muchos dicen "septiembre es malo" o "los lunes bajan". Aquí lo
# comprobamos con cuidado para no engañarnos:
#   1. Buscamos patrones en el 70 % inicial de los datos.
#   2. Corregimos por haber hecho muchas comparaciones a la vez (Holm).
#   3. Comprobamos si el patrón se repite en el 30 % final, que no miramos antes.
#   4. Barajamos los retornos al azar para ver cuántos "patrones" salen por suerte.
#   5. Probamos una estrategia simple (no invertir los lunes) con costos reales.
#
# Uso:  python estacionalidad.py          (usa SPY)
#       python estacionalidad.py ^GSPC    (cualquier ticker de config.py)
#
# Solo imprime resultados en la consola. Todavía no crea página en el panel.

import sys

import numpy as np
import pandas as pd
from scipy import stats

import almacen
import config


# ---------------------------------------------------------------------------
# CONSTANTES (lo único que hay que tocar para cambiar el experimento)
# ---------------------------------------------------------------------------

TICKER = sys.argv[1] if len(sys.argv) > 1 else "SPY"   # SPY incluye dividendos
PARTE_BUSQUEDA = 0.70      # 70 % para buscar patrones, 30 % para comprobarlos
COSTO = 0.0010             # 0,05 % comisión + 0,05 % deslizamiento (igual que el backtest)
VECES_BARAJAR = 500        # cuántas veces barajamos los datos al azar
NIVEL = 0.05               # p < 0,05 = "parece un patrón"

MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun",
         "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie"]


# ---------------------------------------------------------------------------
# 1. CARGAR PRECIOS Y CALCULAR RETORNOS
# ---------------------------------------------------------------------------

def cargar_retornos(ticker):
    precio = almacen.leer_diario(ticker)["cierre"].dropna()
    diario = precio.pct_change().dropna()

    # Retorno mensual: del último cierre de un mes al último cierre del siguiente.
    fin_mes = precio.resample("ME").last()
    mensual = fin_mes.pct_change().dropna()

    # Si el mes actual no ha terminado, lo quitamos (sería un mes "a medias").
    ultimo_habil = pd.bdate_range(end=fin_mes.index[-1], periods=1)[0]
    if precio.index[-1] < ultimo_habil:
        mensual = mensual.iloc[:-1]
    return precio, diario, mensual


# ---------------------------------------------------------------------------
# 2. COMPARAR CADA MES (O DÍA) CONTRA TODOS LOS DEMÁS
# ---------------------------------------------------------------------------

def tabla(retornos, grupo, nombres):
    filas = []
    for i, nombre in enumerate(nombres):
        a = retornos[grupo == i]      # ese mes o día
        b = retornos[grupo != i]      # todos los demás
        if len(a) < 3:
            continue
        # Prueba t de Welch: ¿la diferencia de promedios es mayor que el ruido?
        prueba = stats.ttest_ind(a, b, equal_var=False)
        # Intervalo de confianza del 95 % para el promedio de ese grupo.
        ic = stats.t.interval(0.95, len(a) - 1, a.mean(), a.sem())
        filas.append([nombre, len(a), a.mean() * 100, a.median() * 100,
                      (a > 0).mean() * 100, ic[0] * 100, ic[1] * 100,
                      (a.mean() - b.mean()) * 100, prueba.pvalue])
    columnas = ["grupo", "n", "prom%", "mediana%", "%positivo",
                "IC_inf", "IC_sup", "dif_vs_resto", "p"]
    return pd.DataFrame(filas, columns=columnas).set_index("grupo")


def meses_y_dias(diario, mensual):
    diario = diario[diario.index.dayofweek < 5]
    return pd.concat([
        tabla(mensual, mensual.index.month - 1, MESES),
        tabla(diario, diario.index.dayofweek, DIAS),
    ])


def holm(p):
    # Corrección de Holm: cuantas más pruebas haces, más evidencia exige.
    # Ordena los p de menor a mayor y multiplica cada uno por las pruebas restantes.
    orden = np.argsort(p.values)
    m = len(p)
    corregido = np.empty(m)
    mayor = 0
    for k, i in enumerate(orden):
        mayor = max(mayor, (m - k) * p.values[i])
        corregido[i] = min(1, mayor)
    return corregido


# ---------------------------------------------------------------------------
# PROGRAMA PRINCIPAL
# ---------------------------------------------------------------------------

def main():
    precio, diario, mensual = cargar_retornos(TICKER)

    # Fecha de corte: el 1 de enero más cercano al 70 % de los datos.
    fecha_70 = precio.index[int(len(precio) * PARTE_BUSQUEDA)]
    corte = pd.Timestamp(fecha_70.year, 1, 1)

    busqueda = meses_y_dias(diario[diario.index < corte], mensual[mensual.index < corte])
    prueba = meses_y_dias(diario[diario.index >= corte], mensual[mensual.index >= corte])
    busqueda["p_corregido"] = holm(busqueda["p"])

    pd.set_option("display.width", 200, "display.max_columns", None)
    nombre = config.NOMBRE_CORTO.get(TICKER, TICKER)
    print(f"{nombre}: {precio.index[0].date()} a {precio.index[-1].date()}")
    print(f"Búsqueda antes de {corte.date()} | comprobación desde {corte.date()}")
    print("\n== BÚSQUEDA (70 % inicial) ==\n", busqueda.round(3))
    print("\n== COMPROBACIÓN (30 % final) ==\n", prueba.round(3))

    # ¿Qué pasa la corrección y además se repite (mismo signo, p < 0,05) al final?
    pasan = busqueda.index[busqueda["p_corregido"] < NIVEL]
    print("\nPasan la corrección en la búsqueda:", list(pasan) or "ninguno")
    for g in pasan:
        mismo_signo = np.sign(busqueda.loc[g, "dif_vs_resto"]) == np.sign(prueba.loc[g, "dif_vs_resto"])
        se_repite = mismo_signo and prueba.loc[g, "p"] < NIVEL
        print(f"  {g}: {'SE REPITE' if se_repite else 'no se repite'} en la comprobación")

    # Barajar: si los retornos fueran puro azar, ¿cuántas veces saldría algún "patrón"?
    rng = np.random.default_rng(42)
    d = diario[diario.index < corte]
    m = mensual[mensual.index < corte]
    con_patron_falso = 0
    for _ in range(VECES_BARAJAR):
        x = meses_y_dias(pd.Series(rng.permutation(d.values), d.index),
                         pd.Series(rng.permutation(m.values), m.index))
        con_patron_falso += (x["p"] < NIVEL).any()
    print(f"\nCon datos barajados al azar, al menos un 'patrón' falso "
          f"(sin corregir) en {con_patron_falso / VECES_BARAJAR:.0%} de los casos")

    # Estrategia de ejemplo en la comprobación: no estar invertido los lunes.
    d = diario[diario.index >= corte]
    invertido = pd.Series((d.index.dayofweek != 0).astype(float), d.index)
    cambios = invertido.diff().abs().fillna(0)        # 1 = compra o venta ese día
    anios = (d.index[-1] - d.index[0]).days / 365.25

    def anual(r):
        return ((1 + r).prod() ** (1 / anios) - 1) * 100

    print(f"\nComprobación, retorno anual:"
          f"\n  mantener siempre:      {anual(d):6.2f} %"
          f"\n  sin lunes, sin costos: {anual(d * invertido):6.2f} %"
          f"\n  sin lunes, con costos: {anual((1 + d * invertido) * (1 - COSTO * cambios) - 1):6.2f} %"
          f"\n  operaciones por año:   {cambios.sum() / anios:6.0f}")
    print("\n⚠️ Proyecto de aprendizaje. Nada de esto es asesoramiento financiero.")


if __name__ == "__main__":
    main()
