"""
Actualiza las bases de datos desde el tablero de SINTA (https://tableros.yvera.tur.ar/conectividad/).

Hace lo mismo que hacés a mano: en la sección "Conectividad" elige la clasificación (cabotaje o internacional),
todas las clases de vuelo, todo el período disponible y el desglose por día, aerolínea, ruta, origen y destino,
y descarga el CSV. Antes de reemplazar el zip valida que el archivo nuevo sea consistente.

Hay dos bases:
  - cabotaje       -> conectividad_aerea.zip    (vuelos dentro de Argentina)
  - internacional  -> internacional_america.zip (vuelos entre Argentina y el resto de América)

Uso:
    python actualizar_zip.py                          # cabotaje; solo actualiza si hay datos más nuevos
    python actualizar_zip.py --tipo internacional     # base internacional (América)
    python actualizar_zip.py --forzar                 # descarga y reemplaza aunque no haya datos más nuevos
    python actualizar_zip.py --salida X.zip           # escribe en otro archivo (para pruebas)
    python actualizar_zip.py --archivo X.csv          # usa un CSV bajado a mano del tablero (no abre el navegador)

Desde diciembre de 2026 el tablero tiene un control de Cloudflare que frena al navegador automático. Mientras siga,
el dueño baja los CSV a mano y se cargan con --archivo (mismos controles que la descarga automática).
"""
import argparse
import io
import os
import sys
import tempfile
import zipfile
from datetime import date

import pandas as pd
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

URL = "https://tableros.yvera.tur.ar/conectividad/"
MESES = {"Enero": 1, "Febrero": 2, "Marzo": 3, "Abril": 4, "Mayo": 5, "Junio": 6, "Julio": 7,
         "Agosto": 8, "Septiembre": 9, "Octubre": 10, "Noviembre": 11, "Diciembre": 12}
METRICAS = ["Vuelos", "Pasajeros", "Asientos"]

BASES = {
    "cabotaje": {
        "zip": "conectividad_aerea.zip",
        "csv": "conectividad_aerea.csv",
        "clasificacion": "Cabotaje",
        "desglose": ["Año", "Mes", "Dia", "Empresa agrupada", "Ruta", "Origen aeropuerto", "Destino aeropuerto"],
    },
    "internacional": {
        "zip": "internacional_america.zip",
        "csv": "internacional_america.csv",
        "clasificacion": "Internacional",
        "desglose": ["Año", "Mes", "Dia", "Empresa agrupada", "Ruta",
                     "Origen aeropuerto", "Origen localidad", "Origen país", "Origen continente",
                     "Destino aeropuerto", "Destino localidad", "Destino país", "Destino continente"],
    },
}


def solo_america(df):
    """Vuelos internacionales en los que el otro extremo del viaje está en América."""
    en_america = df["Origen continente"].astype(str).str.startswith("América") & \
        df["Destino continente"].astype(str).str.startswith("América")
    return df[en_america].reset_index(drop=True)


def leer_zip(path):
    with zipfile.ZipFile(path) as z:
        nombre = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(nombre) as f:
            return pd.read_csv(f)


def ultima_fecha(df):
    mes = df["Mes"].map(MESES)
    fechas = pd.to_datetime(dict(year=df["Año"], month=mes, day=df["Dia"]), errors="coerce")
    return fechas.max().date()


def marcar_salida(**kv):
    """Deja valores para los pasos siguientes del workflow de GitHub Actions."""
    ruta = os.environ.get("GITHUB_OUTPUT")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def validar(df_nuevo, df_actual, max_tablero, columnas):
    problemas = []
    if list(df_nuevo.columns) != columnas:
        problemas.append(f"Columnas distintas a las esperadas: {list(df_nuevo.columns)}")
        return problemas
    if df_nuevo.empty:
        problemas.append("El archivo descargado no tiene filas.")
        return problemas
    if df_nuevo[METRICAS].isna().any().any():
        problemas.append("Hay valores vacíos en Vuelos/Pasajeros/Asientos.")
    if (df_nuevo[METRICAS] < 0).any().any():
        problemas.append("Hay valores negativos en Vuelos/Pasajeros/Asientos.")
    if df_actual is not None and len(df_nuevo) < 0.95 * len(df_actual):
        problemas.append(f"El archivo nuevo tiene {len(df_nuevo):,} filas y el actual {len(df_actual):,} (caída > 5%).")
    if df_actual is not None and df_nuevo["Año"].min() > df_actual["Año"].min():
        problemas.append("El archivo nuevo empieza en un año posterior al actual (faltan años).")
    f_max = ultima_fecha(df_nuevo)
    if f_max < max_tablero.replace(day=1):
        problemas.append(f"La última fecha descargada ({f_max}) es anterior a la que informa el tablero ({max_tablero}).")
    return problemas


class TableroBloqueado(Exception):
    """El tablero no arrancó para el navegador automático (desde dic-2026, el control de Cloudflare de SINTA)."""


def descargar(destino, base):
    """Abre el tablero, aplica los filtros y descarga el CSV. Devuelve la fecha máxima disponible."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(accept_downloads=True, locale="es-AR")
        page = ctx.new_page()
        page.set_default_timeout(120_000)
        resp = page.goto(URL, wait_until="domcontentloaded")
        try:
            page.wait_for_function("window.Shiny && Shiny.shinyapp && Shiny.shinyapp.config && Shiny.shinyapp.config.sessionId")
        except PlaywrightTimeout:
            detalle = (f"respuesta {resp.status if resp else '?'}, cf-mitigated: "
                       f"{resp.headers.get('cf-mitigated') if resp else '?'}, título de la página: «{page.title()}»")
            browser.close()
            raise TableroBloqueado(detalle)
        page.evaluate("[...document.querySelectorAll('.nav a')].find(a => /CONECTIVIDAD$/i.test(a.innerText.trim())).click()")
        page.wait_for_function("document.querySelector('#fecha_conec') && jQuery('#agrup3')[0] && jQuery('#agrup3')[0].selectize")

        max_txt = page.evaluate("document.querySelector('#fecha_conec input').dataset.maxDate")
        min_txt = page.evaluate("document.querySelector('#fecha_conec input').dataset.minDate")
        max_tablero = date.fromisoformat(max_txt)
        min_tablero = date.fromisoformat(min_txt)
        print(f"Tablero: datos disponibles de {min_tablero} a {max_tablero}")

        if destino is None:  # solo consulta
            browser.close()
            return max_tablero, None

        page.evaluate("""([clasif, cols]) => {
            jQuery('#clasificacion')[0].selectize.setValue(clasif);
            jQuery('#claseVuelo')[0].selectize.setValue('Todos');
            jQuery('#agrup3')[0].selectize.setValue(cols);
        }""", [base["clasificacion"], base["desglose"]])
        page.evaluate("""([a, b]) => {
            const inp = jQuery('#fecha_conec input');
            inp.eq(0).bsDatepicker('setDate', new Date(a[0], a[1], a[2]));
            inp.eq(1).bsDatepicker('setDate', new Date(b[0], b[1], b[2]));
        }""", [[min_tablero.year, min_tablero.month - 1, min_tablero.day],
               [max_tablero.year, max_tablero.month - 1, max_tablero.day]])
        page.wait_for_timeout(5000)  # el servidor recalcula los filtros

        with page.expect_download(timeout=600_000) as d:
            page.click("#downloadCSVConec")
        d.value.save_as(destino)
        browser.close()
        return max_tablero, destino


def main():
    try:
        return actualizar()
    except TableroBloqueado as e:
        print(f"El tablero de SINTA no arrancó en 2 minutos ({e}). Se toma como bloqueado: no se descarga nada.")
        marcar_salida(changed="false", bloqueado="true")
        return 0


def actualizar():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tipo", choices=sorted(BASES), default="cabotaje")
    ap.add_argument("--forzar", action="store_true")
    ap.add_argument("--salida", default=None)
    ap.add_argument("--archivo", default=None, help="CSV bajado a mano del tablero, en lugar de descargarlo")
    args = ap.parse_args()
    base = BASES[args.tipo]
    salida = args.salida or base["zip"]
    columnas = base["desglose"] + METRICAS

    df_actual, f_actual = None, None
    if os.path.exists(base["zip"]):
        df_actual = leer_zip(base["zip"])
        f_actual = ultima_fecha(df_actual)
        print(f"Zip actual ({args.tipo}): {len(df_actual):,} filas, última fecha {f_actual}")

    if args.archivo:
        df_manual = pd.read_csv(args.archivo)
        if set(df_manual.columns) == set(columnas):
            df_manual = df_manual[columnas]  # el orden de las columnas depende de cómo se eligieron en el tablero
        max_tablero = ultima_fecha(df_manual) if set(df_manual.columns) >= {"Año", "Mes", "Dia"} else date.min
        print(f"Archivo bajado a mano: {args.archivo}, última fecha {max_tablero}")
        if not args.forzar and f_actual is not None and max_tablero <= f_actual:
            print("Sin novedades: el archivo no tiene datos más nuevos que el zip.")
            marcar_salida(changed="false")
            return 0
    else:
        max_tablero, _ = descargar(None, base)
        if not args.forzar and f_actual is not None and max_tablero <= f_actual:
            print("Sin novedades: el tablero no tiene datos más nuevos que el zip.")
            marcar_salida(changed="false")
            return 0

    with tempfile.TemporaryDirectory() as tmp:
        if args.archivo:
            df_nuevo = df_manual
        else:
            csv_tmp = os.path.join(tmp, "descarga.csv")
            max_tablero, _ = descargar(csv_tmp, base)
            df_nuevo = pd.read_csv(csv_tmp)
        if args.tipo == "internacional":
            total = len(df_nuevo)
            df_nuevo = solo_america(df_nuevo)
            print(f"Internacional: {total:,} filas en total, {len(df_nuevo):,} dentro de América")
        print(f"Descargado: {len(df_nuevo):,} filas, última fecha {ultima_fecha(df_nuevo)}")

        problemas = validar(df_nuevo, df_actual, max_tablero, columnas)
        if problemas:
            print("NO se reemplazó el zip. Problemas detectados:")
            for pr in problemas:
                print(" -", pr)
            marcar_salida(changed="false")
            return 1

        buf = io.StringIO()
        df_nuevo.to_csv(buf, index=False)
        with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.writestr(base["csv"], buf.getvalue())

    print(f"Zip actualizado: {salida}")
    marcar_salida(changed="true", ultima_fecha=ultima_fecha(df_nuevo).isoformat(), filas=len(df_nuevo))
    return 0


if __name__ == "__main__":
    sys.exit(main())
