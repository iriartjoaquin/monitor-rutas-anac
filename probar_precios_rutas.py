"""
PRUEBA (no se publica): precios futuros por ruta, tomados de Google Flights a través de SerpApi (https://serpapi.com).

Todas las semanas hace la misma pregunta para 10 rutas desde Buenos Aires: cuánto sale volar, solo ida, un adulto, el
miércoles que cae 4 semanas y el que cae 8 semanas después del miércoles de esta semana. Siempre es el mismo día de la semana y
la misma anticipación, así los precios de una semana y otra se pueden comparar.

Son 20 búsquedas por semana (unas 90 por mes; el plan gratis tiene 250). Si se corre dos veces en la misma semana, no
repite las que ya tiene.

Ojo: es el precio más bajo de la vista "Recomendado" de Google Flights. La pestaña "Más económicos" a veces muestra uno menor
que SerpApi no devuelve (21/12/2026, San Pablo del 17/2: 236 dólares acá y 203 ahí; se probaron sort_by=2 y deep_search y dan igual).
Sirve para seguir cómo se mueve el precio, no como "el pasaje más barato que existe".

La clave va en clave_serpapi.txt (o en la variable SERPAPI_KEY). Los resultados quedan en prueba_precios/. Git ignora las dos cosas.

Uso:
    python probar_precios_rutas.py --una      # una sola búsqueda, para ver si la clave anda
    python probar_precios_rutas.py            # las que falten de esta semana
    python probar_precios_rutas.py --resumen  # muestra lo guardado, sin buscar nada
    pythonw probar_precios_rutas.py --registro  # sin ventana, anota todo en prueba_precios/registro.txt

La tarea de Windows "Monitor de rutas - precios" lo corre con --registro todos los lunes a las 10; si la computadora estaba
apagada, cuando se prende.
"""
import argparse
import contextlib
import csv
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

CLAVE = "clave_serpapi.txt"
CARPETA = "prueba_precios"
PRECIOS = os.path.join(CARPETA, "precios.csv")
HISTORIA = os.path.join(CARPETA, "historia_google.csv")
REGISTRO = os.path.join(CARPETA, "registro.txt")
API = "https://serpapi.com/search.json"
ORIGEN = "AEP,EZE"
# Las 5 rutas de cada grupo con más pasajeros en 2026, según la base de la página
RUTAS = [
    ("Cabotaje", "Córdoba", "COR"), ("Cabotaje", "Bariloche", "BRC"), ("Cabotaje", "Mendoza", "MDZ"),
    ("Cabotaje", "Iguazú", "IGR"), ("Cabotaje", "Neuquén", "NQN"),
    ("Internacional", "San Pablo", "GRU"), ("Internacional", "Río de Janeiro", "GIG"), ("Internacional", "Santiago", "SCL"),
    ("Internacional", "Miami", "MIA"), ("Internacional", "Lima", "LIM"),
]
MONEDA = {"Cabotaje": "ARS", "Internacional": "USD"}
SEMANAS = (4, 8)
ESPERA = 300  # segundos antes del segundo intento, cuando corre sola
COLUMNAS = ["fecha_busqueda", "semana", "grupo", "destino", "sigla", "semanas_antes", "fecha_vuelo", "moneda",
            "precio_directo", "aerolinea_directo", "precio_minimo", "aerolinea_minimo", "vuelos", "tipico_desde", "tipico_hasta"]
COLUMNAS_HISTORIA = ["fecha", "grupo", "destino", "sigla", "fecha_vuelo", "moneda", "precio"]


class Cortar(Exception):
    """Problema con la clave o con el cupo: no tiene sentido seguir buscando."""


def leer_clave():
    clave = os.environ.get("SERPAPI_KEY", "")
    if not clave and os.path.exists(CLAVE):
        with open(CLAVE, encoding="utf-8-sig") as f:
            clave = f.read()
    if not clave.strip():
        raise Cortar(f"Falta la clave: creá el archivo {CLAVE} en esta carpeta y pegá adentro la clave de SerpApi.")
    return clave.strip()


def leer(ruta):
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def guardar(ruta, columnas, filas):
    os.makedirs(CARPETA, exist_ok=True)
    temporal = ruta + ".tmp"
    with open(temporal, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, columnas)
        w.writeheader()
        w.writerows(filas)
    os.replace(temporal, ruta)


def buscar(clave, sigla, fecha_vuelo, moneda):
    """Una búsqueda de solo ida. Nunca muestra la dirección completa, porque lleva la clave."""
    parametros = {"engine": "google_flights", "departure_id": ORIGEN, "arrival_id": sigla, "type": 2, "adults": 1,
                  "outbound_date": fecha_vuelo.isoformat(), "currency": moneda, "gl": "ar", "hl": "es-419", "api_key": clave}
    try:
        with urllib.request.urlopen(f"{API}?{urllib.parse.urlencode(parametros)}", timeout=90) as r:
            datos = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise Cortar("SerpApi no aceptó la clave. Revisá que esté copiada completa.") from None
        if e.code in (403, 429):
            raise Cortar("SerpApi frenó las búsquedas: se terminó el cupo del mes o de la hora.") from None
        raise RuntimeError(f"SerpApi respondió con el error {e.code}") from None
    except (OSError, ValueError) as e:
        raise RuntimeError(f"no se pudo leer la respuesta ({type(e).__name__})") from None
    error = datos.get("error")
    if error and "any results" not in error:
        raise RuntimeError(error.replace(clave, "***"))
    return datos


def resumir(datos):
    """Precio más bajo directo, precio más bajo de todos y rango típico que informa Google."""
    vuelos = [v for v in datos.get("best_flights", []) + datos.get("other_flights", []) if isinstance(v.get("price"), (int, float))]

    def mas_barato(lista):
        if not lista:
            return "", ""
        v = min(lista, key=lambda x: x["price"])
        return v["price"], " + ".join(dict.fromkeys(t.get("airline", "?") for t in v.get("flights", [])))

    info = datos.get("price_insights") or {}
    rango = info.get("typical_price_range") or []
    directo, aerolinea_directo = mas_barato([v for v in vuelos if len(v.get("flights", [])) == 1])
    minimo, aerolinea_minimo = mas_barato(vuelos)
    fila = {"precio_directo": directo, "aerolinea_directo": aerolinea_directo, "precio_minimo": minimo,
            "aerolinea_minimo": aerolinea_minimo, "vuelos": len(vuelos),
            "tipico_desde": rango[0] if len(rango) == 2 else "", "tipico_hasta": rango[1] if len(rango) == 2 else ""}
    return fila, info.get("price_history") or []


def pendientes(hoy, hechas):
    miercoles = hoy - timedelta(days=hoy.weekday()) + timedelta(days=2)
    semana = "{}-{:02d}".format(*hoy.isocalendar()[:2])
    ya = {(f["semana"], f["sigla"], f["semanas_antes"]) for f in hechas}
    return [dict(fecha_busqueda=hoy.isoformat(), semana=semana, grupo=g, destino=d, sigla=s, semanas_antes=n,
                 fecha_vuelo=miercoles + timedelta(weeks=n), moneda=MONEDA[g])
            for g, d, s in RUTAS for n in SEMANAS if (semana, s, str(n)) not in ya]


def mostrar_resumen():
    filas = leer(PRECIOS)
    if not filas:
        print("Todavía no hay precios guardados.")
        return
    print(f"{'Semana':8} {'Destino':15} {'Vuelo':10} {'Directo':>12} {'Más barato':>12}  Aerolínea (vuelos)")
    for f in filas:
        numero = lambda x: f"{float(x):,.0f}".replace(",", ".") if x else "s/d"
        print(f"{f['semana']:8} {f['destino']:15} {f['fecha_vuelo']:10} {numero(f['precio_directo']):>12} "
              f"{numero(f['precio_minimo']):>12}  {f['moneda']} {f['aerolinea_minimo'] or '—'} ({f['vuelos']})")
    con = sum(bool(f["precio_minimo"]) for f in filas)
    print(f"\n{con} de {len(filas)} búsquedas con precio. Días de historia de Google guardados: {len(leer(HISTORIA))}.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--una", action="store_true")
    ap.add_argument("--resumen", action="store_true")
    ap.add_argument("--registro", action="store_true")
    args = ap.parse_args()
    if args.resumen:
        mostrar_resumen()
        return 0
    if args.registro:
        os.chdir(os.path.dirname(os.path.abspath(__file__)))
        os.makedirs(CARPETA, exist_ok=True)
        with open(REGISTRO, "a", encoding="utf-8") as f, contextlib.redirect_stdout(f):
            print(f"\n===== {datetime.now():%d/%m/%Y %H:%M} =====")
            try:
                salida = juntar(args.una)
                if salida:  # si falló alguna (internet recién conectada, un corte), prueba una vez más las que faltan
                    f.flush()
                    time.sleep(ESPERA)
                    salida = juntar(args.una)
            except Exception:
                traceback.print_exc(file=f)
                salida = 1
            print("Terminó bien." if salida == 0 else "Terminó con problemas.")
            return salida
    return juntar(args.una)


def juntar(una=False):
    """Hace las búsquedas que faltan de esta semana y las guarda. Devuelve 0 si no falló ninguna."""
    filas, fallas = leer(PRECIOS), 0
    try:
        clave = leer_clave()
        faltan = pendientes(date.today(), filas)
        if una:
            faltan = faltan[:1]
        if not faltan:
            print("Esta semana ya está completa.")
        for p in faltan:
            try:
                resumen, historia = resumir(buscar(clave, p["sigla"], p["fecha_vuelo"], p["moneda"]))
            except RuntimeError as e:
                print(f"{p['destino']} {p['fecha_vuelo']}: {e}")
                fallas += 1
                continue
            filas.append({**p, **resumen})
            guardar(PRECIOS, COLUMNAS, filas)
            base = {k: str(p[k]) for k in ("grupo", "destino", "sigla", "fecha_vuelo", "moneda")}
            previas = {(h["sigla"], h["fecha_vuelo"], h["fecha"]): h for h in leer(HISTORIA)}
            for segundos, precio in historia:
                dia = datetime.fromtimestamp(segundos, timezone.utc).date().isoformat()
                previas[(p["sigla"], base["fecha_vuelo"], dia)] = {**base, "fecha": dia, "precio": precio}
            guardar(HISTORIA, COLUMNAS_HISTORIA, [previas[k] for k in sorted(previas)])
            print(f"{p['destino']} {p['fecha_vuelo']}: {resumen['precio_minimo'] or 'sin precio'} {p['moneda']}")
    except Cortar as e:
        print(e)
        return 1
    print()
    mostrar_resumen()
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
