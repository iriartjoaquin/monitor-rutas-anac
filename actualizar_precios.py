"""
Actualiza precios_aereos.csv: el índice de precios de los pasajes aéreos y el nivel general de precios.

Los dos salen del Índice de Precios al Consumidor de la Ciudad de Buenos Aires (IPCBA), que publica todos los meses el
Instituto de Estadística y Censos de la Ciudad: filas "Transporte de pasajeros por aire" y "Nivel General" de la planilla
"según principales aperturas". Son índices (2021 = 100), no precios en pesos, y no se abren por ruta ni por aerolínea.

Uso:
    python actualizar_precios.py                 # descarga y actualiza si hay algo nuevo
    python actualizar_precios.py --si-falta      # no baja nada si ya está el mes pasado (así lo corre el robot mensual)
    python actualizar_precios.py --salida X.csv  # escribe en otro archivo (para pruebas)
"""
import argparse
import io
import os
import re
import sys
import time
import urllib.request
from datetime import date

import openpyxl
import pandas as pd

SALIDA = "precios_aereos.csv"
BANCO = "https://www.estadisticaciudad.gob.ar/eyc/banco-datos/"
# Los nombres de las páginas quedaron con la fecha en que se crearon, pero la planilla de adentro se renueva cada mes
PAGINA_ACTUAL = BANCO + ("ipcba-base-2021-100-segun-principales-aperturas-indice-mensual-ciudad-de-buenos-aires-"
                         "febrero-de-2022-agosto-de-2025/")
PAGINA_ANTERIOR = BANCO + ("ipcba-base-2021-100-segun-principales-aperturas-indice-mensual-empalmado-con-la-serie-anterior-"
                           "base-julio-2011-junio-2012-100-ciudad-de-buenos-aires-julio-de-2012-febrero-de-2022/")
EMPALME = "2022-02"       # último mes de la serie anterior y primero de la actual: tiene que valer lo mismo en las dos
PRIMER_MES = "2016-01"    # la página muestra desde 2017; 2016 hace falta para las variaciones interanuales
FILAS = {"aereo": "transporte de pasajeros por aire", "general": "nivel general"}


def marcar_salida(**kv):
    """Deja valores para los pasos siguientes del workflow de GitHub Actions."""
    ruta = os.environ.get("GITHUB_OUTPUT")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def bajar(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for intento in (1, 2, 3):
        try:
            with urllib.request.urlopen(pedido, timeout=60) as r:
                return r.read()
        except OSError as e:  # incluye los cortes y los errores que devuelve la página
            print(f"Intento {intento} de 3, no se pudo bajar {url}: {e}")
            if intento == 3:
                raise
            time.sleep(20)


def mes_pasado(hoy):
    """El último mes que puede estar publicado, como "2026-11"."""
    return f"{hoy.year - 1}-12" if hoy.month == 1 else f"{hoy.year}-{hoy.month - 1:02d}"


def bajar_planilla(pagina):
    """Busca el link al .xlsx en la página del banco de datos y lee las dos filas que se usan."""
    links = sorted(set(re.findall(r'https?://[^"\']+\.xlsx', bajar(pagina).decode("utf-8", "replace"))))
    if len(links) != 1:
        raise ValueError(f"Se esperaba un solo .xlsx en {pagina} y hay {len(links)}: {links}")
    print(f"Planilla: {links[0]}")
    filas = list(openpyxl.load_workbook(io.BytesIO(bajar(links[0])), data_only=True).worksheets[0].iter_rows(values_only=True))
    meses = next(f for f in filas if sum(hasattr(c, "year") for c in f) > 12)
    serie = {}
    for col, nombre in FILAS.items():
        iguales = [f for f in filas if any(isinstance(c, str) and c.strip().lower() == nombre for c in f)]
        if len(iguales) != 1:
            raise ValueError(f'La fila "{nombre}" aparece {len(iguales)} veces en la planilla.')
        serie[col] = {m.strftime("%Y-%m"): v for m, v in zip(meses, iguales[0]) if hasattr(m, "year")}
    return pd.DataFrame(serie).rename_axis("mes").sort_index()


def validar(nuevo, previo):
    problemas = []
    esperados = pd.period_range(nuevo.index[0], nuevo.index[-1], freq="M").strftime("%Y-%m")
    if list(nuevo.index) != list(esperados):
        problemas.append("Faltan meses o hay meses repetidos.")
    numeros = nuevo.apply(pd.to_numeric, errors="coerce")
    if numeros.isna().any().any() or (numeros <= 0).any().any():
        problemas.append("Hay valores vacíos, de texto o menores o iguales a cero.")
    if previo is not None:
        if nuevo.index[-1] < previo.index[-1]:
            problemas.append(f"La planilla llega a {nuevo.index[-1]} y ya teníamos {previo.index[-1]}.")
        comunes = nuevo.index.intersection(previo.index)
        cambio = (numeros.loc[comunes] / previo.loc[comunes] - 1).abs().max().max()
        if cambio > 0.05:
            problemas.append(f"Los meses que ya teníamos cambiaron hasta {cambio:.1%}: puede haber un cambio de base.")
    return problemas


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", default=SALIDA)
    ap.add_argument("--si-falta", action="store_true")
    args = ap.parse_args()

    previo = pd.read_csv(SALIDA, index_col="mes") if os.path.exists(SALIDA) else None
    if args.si_falta and previo is not None and previo.index[-1] >= mes_pasado(date.today()):
        print(f"Los precios ya están hasta {previo.index[-1]}: no hay nada para bajar.")
        marcar_salida(changed="false")
        return 0
    actual = bajar_planilla(PAGINA_ACTUAL)
    anterior = previo if previo is not None else bajar_planilla(PAGINA_ANTERIOR)
    if actual.index[0] != EMPALME or (actual.loc[EMPALME] - anterior.loc[EMPALME]).abs().max() > 0.01:
        print(f"NO se actualizó: las dos series no coinciden en {EMPALME}, así que no se pueden unir.")
        marcar_salida(changed="false")
        return 1
    nuevo = pd.concat([anterior[anterior.index < EMPALME], actual]).loc[PRIMER_MES:].round(4)

    problemas = validar(nuevo, previo)
    if problemas:
        print("NO se actualizó. Problemas detectados:")
        for p in problemas:
            print(" -", p)
        marcar_salida(changed="false")
        return 1
    cambio = previo is None or not nuevo.equals(previo)
    if cambio or args.salida != SALIDA:
        nuevo.to_csv(args.salida, lineterminator="\n")
    print(f"{args.salida}: {len(nuevo)} meses, de {nuevo.index[0]} a {nuevo.index[-1]}. Cambios: {cambio}")
    marcar_salida(changed="true" if cambio else "false", ultimo_mes=nuevo.index[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
