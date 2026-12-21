"""
Chequeo para cuando el tablero de SINTA no deja entrar al robot (solo librería estándar).

Desde el 11/12/2026 el tablero tiene un control de seguridad de Cloudflare que frena a los programas. Este script:
  1. Se fija si el tablero bloquea (responde 403 con el encabezado "cf-mitigated: challenge"). Si no bloquea, el
     robot sigue con la descarga automática de siempre: si Turismo saca el control, todo vuelve a ser automático solo.
  2. Si bloquea, se fija si ANAC ya publicó el mes que falta. SINTA se arma con registros de ANAC y suele salir
     casi al mismo tiempo, así que es la señal para avisar que hay que bajar SINTA a mano (un aviso por mes).

Escribe en GITHUB_OUTPUT: bloqueado, anac_listo y mes_txt, y deja el texto del aviso en aviso_sinta.md.
Uso: python aviso_sinta.py [--hoy AAAA-MM-DD]   (--hoy es solo para pruebas)
"""
import argparse
import csv
import io
import json
import os
import time
import urllib.error
import urllib.request
from datetime import date, datetime

from actualizar_jetsmart import API, API_TRANSPORTE
from verificar_zip import fin_mes_anterior, ultima_fecha_zip

TABLERO = "https://tableros.yvera.tur.ar/conectividad/"
ZIPS = ("conectividad_aerea.zip", "internacional_america.zip")
CABECERA = {"User-Agent": "monitor-rutas-anac"}
MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre',
         'noviembre', 'diciembre']


def marcar_salida(**kv):
    ruta = os.environ.get("GITHUB_OUTPUT")
    if ruta:
        with open(ruta, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def tablero_bloqueado():
    """True si el tablero frena a los programas con el control de Cloudflare. Ante cualquier otro problema devuelve
    False, así el paso de descarga corre y, si falla, el error real queda a la vista."""
    try:
        with urllib.request.urlopen(urllib.request.Request(TABLERO, headers=CABECERA), timeout=60):
            return False
    except urllib.error.HTTPError as e:
        return e.code == 403 and e.headers.get("cf-mitigated", "").lower() == "challenge"
    except Exception as e:  # noqa: BLE001
        print(f"No se pudo consultar el tablero ({e}); se intenta la descarga igual.")
        return False


def recurso_anac(anio):
    """El archivo de ANAC del año: (url, fecha de última actualización). Primero el portal de Transporte, que es
    donde ANAC publica (datos.gob.ar lo copia con días de atraso)."""
    for api in (API_TRANSPORTE, API):
        for intento in range(3):
            try:
                with urllib.request.urlopen(urllib.request.Request(api, headers=CABECERA), timeout=60) as r:
                    datos = json.load(r)
                for rec in datos["result"]["resources"]:
                    if str(anio) in rec.get("name", ""):
                        mod = rec.get("last_modified") or rec.get("created") or ""
                        return rec["url"], datetime.fromisoformat(mod[:19]) if mod else None
                return None, None
            except Exception as e:  # noqa: BLE001
                print(f"Falló {api} (intento {intento + 1}): {e}")
                time.sleep(10)
    return None, None


def anac_tiene_mes(anio, mes):
    url, modificado = recurso_anac(anio)
    if not url:
        print(f"ANAC todavía no tiene archivo de {anio}.")
        return False
    print(f"ANAC {anio}: actualizado {modificado} ({url.rsplit('/', 1)[-1]})")
    fin = date(anio + (mes == 12), mes % 12 + 1, 1)
    if modificado and modificado.date() < fin:
        print("No se actualizó desde que terminó el mes: todavía no puede tenerlo.")
        return False
    # El nombre del archivo no es confiable (en datos.gob.ar seguía diciendo "202610" con noviembre adentro): se mira el contenido.
    fin_fecha = f"/{mes:02d}/{anio}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=CABECERA), timeout=600) as r:
        lector = csv.reader(io.TextIOWrapper(r, encoding="utf-8-sig", errors="replace"), delimiter=";")
        cab = [c.strip() for c in next(lector)]
        i = cab.index("Fecha UTC")
        for fila in lector:
            if len(fila) > i and fila[i].strip().endswith(fin_fecha):
                return True
    print(f"El archivo de ANAC todavía no trae {MESES[mes - 1]} {anio}.")
    return False


def texto_aviso(mes_txt):
    return (f"ANAC ya publicó los vuelos de **{mes_txt}**, así que SINTA seguramente también los tiene "
            "(a veces tarda unos días más).\n\n"
            "El tablero de SINTA sigue con el control de seguridad que frena al robot, así que esta vez hay que bajarlo "
            "con tu ayuda:\n\n"
            f"1. Abrí Claude Code en el proyecto y decile: **\"salió {mes_txt}, bajalo\"**.\n"
            "2. Cuando te abra el tablero en tu Chrome, pasá la verificación y escribile \"listo\".\n"
            "3. Claude baja los dos archivos, los controla y te pide el ok para publicar. Después el robot calcula "
            "\"Qué cambió\" y te llega el mail de siempre.\n\n"
            f"Si el tablero todavía no tiene {mes_txt}, probá de nuevo en un par de días.\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hoy", default=None)
    args = ap.parse_args()
    hoy = date.fromisoformat(args.hoy) if args.hoy else date.today()

    if not tablero_bloqueado():
        print("El tablero deja entrar al robot: sigue la descarga automática.")
        marcar_salida(bloqueado="false")
        return 0

    print("El tablero de SINTA frena al robot (control de Cloudflare). No se intenta la descarga.")
    esperada = fin_mes_anterior(hoy)
    mes_txt = f"{MESES[esperada.month - 1]} {esperada.year}"
    if all((ultima_fecha_zip(z) or date.min) >= esperada for z in ZIPS):
        print(f"Las dos bases ya llegan al {esperada}: no hace falta avisar.")
        marcar_salida(bloqueado="true", anac_listo="false", mes_txt=mes_txt)
        return 0

    listo = anac_tiene_mes(esperada.year, esperada.month)
    print(f"ANAC ya publicó {mes_txt}: {'sí, se avisa para bajarlo a mano' if listo else 'todavía no'}")
    if listo:
        with open("aviso_sinta.md", "w", encoding="utf-8") as f:
            f.write(texto_aviso(mes_txt))
    marcar_salida(bloqueado="true", anac_listo="true" if listo else "false", mes_txt=mes_txt)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
