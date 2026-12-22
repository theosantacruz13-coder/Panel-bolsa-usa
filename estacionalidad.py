"""Prueba de estacionalidad: ¿hay meses o días de la semana realmente distintos?

Módulo del panel (basado en el script estacionalidad.py de Théo). Usos:
    python estacionalidad.py SPY            # un ticker de la base de datos del panel
    python estacionalidad.py precios.csv    # un CSV con las columnas Date y Adj Close
    python estacionalidad.py --pagina       # crea docs/estacionalidad.html (todos los tickers)

La lógica es la del script original: 70 % inicial de los datos para BUSCAR
patrones, 30 % final para COMPROBARLOS, corrección de Holm, prueba con datos
barajados y la estrategia "fuera del mercado los lunes" en el 30 % final.
"""
import html
import sys

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy import stats

import almacen
import config
from explorar import ESTILO, figura_a_html, navegacion

COSTO = 0.0005          # 0,05% por cada compra o venta (supuesto, cámbialo)
MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
# Días con su nombre completo: en el original "Mar" era a la vez marzo y martes.
DIAS = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes"]
PERMUTACIONES = 1000
SEMILLA = 42

# Tickers que se pueden elegir en la página. El VIX no está: no es un precio
# en el que se invierta, y "estar fuera los lunes" no tiene sentido con él.
TICKERS = ["SPY", "QQQ", "DIA", "^GSPC", "^IXIC", "^DJI"]


# ---------------------------------------------------------------------------
# 1. CARGAR PRECIOS Y CALCULAR RETORNOS
# ---------------------------------------------------------------------------

def cargar_csv(ruta):
    # El formato del script original: columnas Date y Adj Close.
    df = pd.read_csv(ruta, parse_dates=["Date"]).set_index("Date").sort_index()
    assert not df.index.duplicated().any(), "Hay fechas repetidas"
    return df["Adj Close"].dropna()


def cargar_ticker(ticker):
    # Precios de cierre diarios de la base de datos del panel. Se descargan de
    # Yahoo con auto_adjust=True: ya vienen AJUSTADOS por dividendos y splits
    # (lo mismo que la columna "Adj Close"). Se actualizan cada noche.
    df = almacen.leer_diario(ticker)
    if df.empty:
        raise SystemExit(f"No hay datos de {ticker}. Tickers disponibles: {', '.join(config.TODOS)}")
    assert not df.index.duplicated().any(), "Hay fechas repetidas"
    return df["cierre"].dropna()


def retornos(precio):
    diario = precio.pct_change().dropna()
    fin_mes = precio.resample("ME").last()
    mensual = fin_mes.pct_change().dropna()
    # El último mes se descarta si no está completo
    ultimo_habil = pd.bdate_range(end=fin_mes.index[-1], periods=1)[0]
    if precio.index[-1] < ultimo_habil:
        mensual = mensual.iloc[:-1]
    return diario, mensual


# ---------------------------------------------------------------------------
# 2. SEPARAR: 70 % PARA BUSCAR PATRONES, 30 % FINAL PARA COMPROBARLOS
# ---------------------------------------------------------------------------

def calcular_corte(precio):
    corte = precio.index[int(len(precio) * 0.70)]
    return pd.Timestamp(corte.year, 1, 1)      # cortar en un cambio de año


def tabla(r, grupo, nombres):
    """Compara cada grupo (un mes o un día) contra todos los demás."""
    filas = []
    for i, nombre in enumerate(nombres):
        a, b = r[grupo == i], r[grupo != i]
        t = stats.ttest_ind(a, b, equal_var=False)
        ic = stats.t.interval(0.95, len(a)-1, a.mean(), a.sem())
        filas.append([nombre, len(a), a.mean()*100, a.median()*100, (a > 0).mean()*100,
                      ic[0]*100, ic[1]*100, (a.mean()-b.mean())*100, t.pvalue])
    return pd.DataFrame(filas, columns=["grupo", "n", "prom%", "mediana%", "%positivo",
                                        "IC_inf", "IC_sup", "dif_vs_resto", "p"]).set_index("grupo")


def holm(p):
    """Corrección de Holm: exige más evidencia cuantas más pruebas haces."""
    orden = np.argsort(p.values); m = len(p); out = np.empty(m); mayor = 0
    for k, i in enumerate(orden):
        mayor = max(mayor, (m-k) * p.values[i]); out[i] = min(1, mayor)
    return out


def ambas(d, m):
    d = d[d.index.dayofweek < 5]
    return pd.concat([tabla(m, m.index.month-1, MESES), tabla(d, d.index.dayofweek, DIAS)])


# ---------------------------------------------------------------------------
# 3. CUÁNTOS "PATRONES" SALEN POR PURO AZAR: BARAJAR LOS RETORNOS
# ---------------------------------------------------------------------------

def _p_valores(valores, grupos, n_grupos):
    # Solo los p de la prueba t (lo único que usa el barajado). Da exactamente
    # los mismos p que tabla(), pero mucho más rápido: sin medianas, intervalos
    # ni tablas de pandas en cada una de las 1.000 vueltas.
    return [stats.ttest_ind(valores[grupos == i], valores[grupos != i], equal_var=False).pvalue
            for i in range(n_grupos)]


def falsos_positivos(d, m, n=PERMUTACIONES, semilla=SEMILLA):
    # Mismo procedimiento y misma semilla que el script original: baraja los
    # retornos del período de búsqueda y cuenta cuántos "patrones" con p < 0,05
    # aparecen. Devuelve el % de barajados con al menos uno.
    rng = np.random.default_rng(semilla)
    d = d[d.index.dayofweek < 5]
    meses, dias = m.index.month.values - 1, d.index.dayofweek.values
    cuenta = []
    for _ in range(n):
        pm = _p_valores(rng.permutation(m.values), meses, 12)
        pd_ = _p_valores(rng.permutation(d.values), dias, 5)
        cuenta.append((np.array(pm + pd_) < 0.05).sum())
    return float(np.mean(np.array(cuenta) > 0))


# ---------------------------------------------------------------------------
# 4. ESTRATEGIA: ESTAR FUERA DEL MERCADO LOS LUNES, EN EL 30 % FINAL
# ---------------------------------------------------------------------------

def estrategia_sin_lunes(diario, corte):
    d = diario[diario.index >= corte]
    dentro = pd.Series((d.index.dayofweek != 0).astype(float), d.index)
    cambios = dentro.diff().abs().fillna(0)
    anios = (d.index[-1] - d.index[0]).days / 365.25
    cagr = lambda r: ((1+r).prod() ** (1/anios) - 1) * 100
    return {"mantener": cagr(d), "sin_lunes": cagr(d*dentro),
            "sin_lunes_costos": cagr((1+d*dentro)*(1-COSTO*cambios)-1),
            "operaciones_anio": cambios.sum()/anios}


# ---------------------------------------------------------------------------
# TODO JUNTO
# ---------------------------------------------------------------------------

def analizar(precio, permutaciones=PERMUTACIONES):
    diario, mensual = retornos(precio)
    corte = calcular_corte(precio)
    busca = ambas(diario[diario.index < corte], mensual[mensual.index < corte])
    prueba = ambas(diario[diario.index >= corte], mensual[mensual.index >= corte])
    busca["p_corregido"] = holm(busca["p"])
    return {
        "desde": precio.index[0], "hasta": precio.index[-1], "corte": corte,
        "busca": busca, "prueba": prueba,
        "pasan": list(busca.index[busca.p_corregido < 0.05]),
        "falsos": falsos_positivos(diario[diario.index < corte], mensual[mensual.index < corte], permutaciones),
        "estrategia": estrategia_sin_lunes(diario, corte),
    }


def imprimir(r):
    # Misma salida que el script original.
    pd.set_option("display.width", 200, "display.max_columns", None)
    print(f"Datos: {r['desde'].date()} a {r['hasta'].date()} | corte: {r['corte'].date()}")
    print("\n== 70% INICIAL (búsqueda) ==\n", r["busca"].round(3))
    print("\n== 30% FINAL (comprobación) ==\n", r["prueba"].round(3))
    print("\nPasan la corrección:", r["pasan"])
    print(f"\nCon datos barajados, al menos un 'patrón' falso en {r['falsos']:.0%} de los casos")
    e = r["estrategia"]
    print(f"\n30% final, anual: mantener {e['mantener']:.2f}% | sin lunes, gratis {e['sin_lunes']:.2f}% "
          f"| sin lunes, con costos {e['sin_lunes_costos']:.2f}% | operaciones/año {e['operaciones_anio']:.0f}")


# ---------------------------------------------------------------------------
# PÁGINA docs/estacionalidad.html: un desplegable para elegir el ticker
# ---------------------------------------------------------------------------

COLOR_BUSCA, COLOR_PRUEBA = "#2a78d6", "#eb6834"


def grafico(r, ticker):
    # Promedio de cada mes y de cada día: búsqueda y comprobación, una barra
    # al lado de la otra, para compararlos de un vistazo.
    figura, ejes = plt.subplots(2, 1, figsize=(5, 5.2))
    for eje, nombres, titulo in [(ejes[0], MESES, "Retorno medio de cada mes (%)"),
                                 (ejes[1], DIAS, "Retorno medio de cada día (%)")]:
        x = np.arange(len(nombres))
        eje.bar(x - 0.2, r["busca"].loc[nombres, "prom%"], 0.4, color=COLOR_BUSCA,
                label=f"Búsqueda {r['desde']:%Y}-{r['corte'].year - 1}")
        eje.bar(x + 0.2, r["prueba"].loc[nombres, "prom%"], 0.4, color=COLOR_PRUEBA,
                label=f"Comprobación {r['corte']:%Y}-{r['hasta']:%Y}")
        eje.axhline(0, color="#8a8984", linewidth=0.8)
        eje.set_xticks(x, [n[:3] for n in nombres], fontsize=7)
        eje.set_title(titulo, loc="left", fontsize=10)
    ejes[0].legend(frameon=False, fontsize=7, ncol=2, loc="upper left")
    figura.tight_layout()
    return figura_a_html(figura, f"Retorno medio por mes y por día de {ticker}, búsqueda frente a comprobación")


def pct(v, dec=2):
    return f"{v:+.{dec}f}%"


def filas_juntas(r):
    # Una fila por mes o día con los DOS períodos lado a lado.
    b, c = r["busca"], r["prueba"]
    filas = []
    for grupo in MESES + DIAS:
        if grupo == DIAS[0]:
            filas.append("<tr><th colspan='6' style='text-align:left'>Días de la semana</th></tr>")
        fb, fc = b.loc[grupo], c.loc[grupo]
        # ¿Se repite? Misma dirección (por encima o por debajo del resto) en los dos períodos.
        mismo = np.sign(fb["dif_vs_resto"]) == np.sign(fc["dif_vs_resto"])
        pasa = fb["p_corregido"] < 0.05
        estilo = " style='font-weight:700'" if pasa else ""
        filas.append(
            f"<tr{estilo}><td>{grupo}{' ✔' if pasa else ''}</td>"
            f"<td>{pct(fb['prom%'])}</td><td>{fb['p_corregido']:.2f}</td>"
            f"<td>{pct(fc['prom%'])}</td><td>{fc['p']:.2f}</td>"
            f"<td>{'sí' if mismo else 'no'}</td></tr>")
    return "\n".join(filas)


def detalle(df):
    # La tabla completa del script original, para quien quiera todos los datos.
    return df.round(3).to_html(classes="detalle", border=0)


def seccion(ticker, r):
    e = r["estrategia"]
    nb_m, nc_m = int(r["busca"].loc["Ene", "n"]), int(r["prueba"].loc["Ene", "n"])
    nb_d, nc_d = int(r["busca"].loc[DIAS, "n"].sum()), int(r["prueba"].loc[DIAS, "n"].sum())
    pasan = ", ".join(r["pasan"]) if r["pasan"] else "ninguno"
    gana = e["sin_lunes_costos"] > e["mantener"]
    return f"""<section class="ticker" data-ticker="{html.escape(ticker)}">
<div class="tarjeta periodos">
  <div><span class="clave b"></span><b>Búsqueda (70 %)</b><br>{r['desde']:%d/%m/%Y} → {r['corte'] - pd.Timedelta(days=1):%d/%m/%Y}
    <div class="sub">{nb_m} meses · {nb_d} días</div></div>
  <div><span class="clave c"></span><b>Comprobación (30 %)</b><br>{r['corte']:%d/%m/%Y} → {r['hasta']:%d/%m/%Y}
    <div class="sub">{nc_m} meses · {nc_d} días</div></div>
</div>

<div class="tarjeta">
  <h2>Resultado</h2>
  <p>Grupos que pasan la corrección de Holm en la búsqueda: <b>{html.escape(pasan)}</b>.</p>
  <p>Con los retornos <b>barajados al azar</b>, aparece al menos un "patrón" con p &lt; 0,05 en
  el <b>{r['falsos']:.0%}</b> de los casos: encontrar alguno sin corregir no demuestra nada.</p>
</div>

<div class="tarjeta">{grafico(r, ticker)}</div>

<div class="tarjeta">
  <h2>Búsqueda y comprobación, juntas</h2>
  <div class="scroll"><table class="juntas">
    <tr><th rowspan="2">Grupo</th><th colspan="2" class="b">Búsqueda<br>{r['desde']:%Y}-{r['corte'].year - 1}</th>
        <th colspan="2" class="c">Comprobación<br>{r['corte']:%Y}-{r['hasta']:%Y}</th><th rowspan="2">¿Se<br>repite?</th></tr>
    <tr><th class="b">Medio</th><th class="b">p corr.</th><th class="c">Medio</th><th class="c">p</th></tr>
    {filas_juntas(r)}
  </table></div>
  <p class="sub"><b>Medio</b>: retorno medio de ese mes o día. <b>p</b>: probabilidad de ver una
  diferencia así con el resto solo por azar (menor = más raro). <b>p corr.</b>: la misma, corregida
  por Holm porque en la búsqueda se hacen 17 pruebas a la vez; solo cuenta si es &lt; 0,05 (✔).
  <b>¿Se repite?</b>: si en la comprobación va en la misma dirección (por encima o por debajo del
  resto) que en la búsqueda. Medianas, % de positivos e intervalos: en las tablas completas.</p>
  <details><summary>Tablas completas (como el script original)</summary>
    <p><b>Búsqueda</b></p><div class="scroll">{detalle(r['busca'])}</div>
    <p><b>Comprobación</b></p><div class="scroll">{detalle(r['prueba'])}</div>
  </details>
</div>

<div class="tarjeta">
  <h2>Estrategia: fuera del mercado los lunes (comprobación)</h2>
  <table>
    <tr><td>Comprar y mantener</td><td>{pct(e['mantener'])} al año</td></tr>
    <tr><td>Sin lunes, sin costes</td><td>{pct(e['sin_lunes'])} al año</td></tr>
    <tr><td>Sin lunes, con costes ({COSTO:.2%} por operación)</td><td><b>{pct(e['sin_lunes_costos'])}</b> al año</td></tr>
    <tr><td>Operaciones al año</td><td>{e['operaciones_anio']:.0f}</td></tr>
  </table>
  <p>{'✅ Con costes, supera a comprar y mantener.' if gana else '❌ Con costes, <b>no</b> supera a comprar y mantener.'}
  En la búsqueda el lunes tuvo un retorno medio de {pct(r['busca'].loc['Lunes', 'prom%'], 3)}
  (p corregido {r['busca'].loc['Lunes', 'p_corregido']:.2f}).</p>
</div>
</section>"""


SCRIPT = """<script>
// Muestra solo el ticker elegido. La elección queda en la dirección (#SPY),
// así se puede guardar o compartir el enlace.
(function () {
  var selector = document.getElementById("ticker");
  var secciones = document.querySelectorAll("section.ticker");
  function mostrar(t) {
    secciones.forEach(function (s) { s.hidden = s.dataset.ticker !== t; });
    selector.value = t;
  }
  var inicial = decodeURIComponent(location.hash.slice(1));
  var valido = Array.prototype.some.call(secciones, function (s) { return s.dataset.ticker === inicial; });
  mostrar(valido ? inicial : selector.value);
  selector.addEventListener("change", function () {
    mostrar(selector.value);
    history.replaceState(null, "", "#" + encodeURIComponent(selector.value));
  });
})();
</script>"""


def crear_pagina(tickers=TICKERS, permutaciones=PERMUTACIONES):
    resultados = {t: analizar(cargar_ticker(t), permutaciones) for t in tickers}
    def etiqueta(t):
        nombre = config.NOMBRE_CORTO.get(t, t)
        return t if nombre == t else f"{nombre} ({t})"
    opciones = "".join(f'<option value="{html.escape(t)}">{html.escape(etiqueta(t))}</option>' for t in tickers)
    secciones = "\n".join(seccion(t, r) for t, r in resultados.items())
    hasta = max(r["hasta"] for r in resultados.values())
    origen = almacen.leer_metadato("origen", "desconocido")
    aviso = ("" if origen == "yahoo" else
             '<div class="aviso">⚠️ <b>DATOS SIMULADOS</b>: no saques conclusiones.</div>')
    pagina = f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mercado EE.UU. – Estacionalidad</title>
{ESTILO}
<style>
  .scroll {{ overflow-x:auto; }}
  table.juntas {{ font-size:.85rem; }}
  table.juntas td, table.juntas th {{ padding:5px 3px; }}
  table.detalle {{ min-width:640px; font-size:.8rem; }}
  .periodos {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
  .clave {{ display:inline-block; width:12px; height:12px; border-radius:3px; margin-right:6px; vertical-align:-1px; }}
  .clave.b {{ background:{COLOR_BUSCA}; }} .clave.c {{ background:{COLOR_PRUEBA}; }}
  th.b {{ border-bottom:3px solid {COLOR_BUSCA}; }} th.c {{ border-bottom:3px solid {COLOR_PRUEBA}; }}
  select {{ font-size:1rem; padding:6px 8px; border-radius:8px; }}
</style>
</head>
<body>
<main>
{navegacion("estacionalidad.html")}
<h1>Estacionalidad</h1>
<div class="sub">¿Hay meses o días de la semana realmente distintos? · Precios diarios ajustados
hasta el {hasta:%d/%m/%Y} · Datos: {html.escape(origen)}</div>
{aviso}
<p><label for="ticker"><b>Ticker:</b></label>
<select id="ticker">{opciones}</select></p>
<p class="sub">Se buscan patrones en el 70 % inicial de los datos y se comprueban en el 30 % final,
que la búsqueda no ha visto. Un patrón real debería repetirse en la comprobación.</p>
{secciones}
<p class="sub">Los ETF (SPY, QQQ, DIA) usan precios ajustados por dividendos y splits; los índices
(^GSPC, ^IXIC, ^DJI) no incluyen dividendos. Estudio educativo, no es asesoramiento financiero.</p>
</main>
{SCRIPT}
</body>
</html>
"""
    destino = config.CARPETA_WEB / "estacionalidad.html"
    destino.write_text(pagina, encoding="utf-8")
    return destino, resultados


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    argumento = sys.argv[1]
    if argumento == "--pagina":
        destino, _ = crear_pagina()
        print(f"✅ Página creada: {destino}")
    elif argumento.lower().endswith(".csv"):
        imprimir(analizar(cargar_csv(argumento)))
    else:
        imprimir(analizar(cargar_ticker(argumento)))
