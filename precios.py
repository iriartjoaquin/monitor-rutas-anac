"""
Sección Precios: cómo cambió el precio de los pasajes aéreos frente a la inflación.

Usa precios_aereos.csv (lo arma actualizar_precios.py) con dos índices oficiales de la Ciudad de Buenos Aires: el de
"Transporte de pasajeros por aire" y el nivel general. No hay precios en pesos, ni por ruta, ni por aerolínea.
"""
import os
from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ARCHIVO = "precios_aereos.csv"
URL_IPCBA = "https://www.estadisticaciudad.gob.ar/eyc/categoria-banco-datos/indice-mensual-base-2021/"
URL_METODOLOGIA = ("https://www.estadisticaciudad.gob.ar/eyc/wp-content/uploads/2023/09/"
                   "IPCBA-Aspectos-metodolo%CC%81gicos-2021100.pdf")
PRIMER_MES = "2017-01"
# En la pandemia casi no hubo vuelos y el índice repite exactamente el mismo valor: no es un precio relevado
SIN_PRECIO = ("2020-04", "2020-10")
PERIODOS = {"Desde 2017": None, "Últimos 5 años": 60, "Últimos 2 años": 24}
COLOR_PASAJES, COLOR_INFLACION = "#1d4ed8", "#f59e0b"
MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
                "noviembre", "diciembre"]


@st.cache_data(show_spinner=False)
def cargar_precios(modificado):
    """Índices mensuales y variaciones. 'modificado' (fecha del archivo) lo vuelve a leer sólo cuando cambia."""
    d = pd.read_csv(ARCHIVO, index_col="mes")
    d["repetido"] = (d.index >= SIN_PRECIO[0]) & (d.index <= SIN_PRECIO[1])
    d["aereo_valido"] = d["aereo"].mask(d["repetido"])
    real = d["aereo_valido"] / d["general"]
    d["real"] = real / real.loc["2017-01":"2017-12"].mean() * 100  # 100 = promedio de 2017
    d["var_mes"] = (d["aereo_valido"] / d["aereo_valido"].shift(1) - 1) * 100
    d["var_aereo"] = (d["aereo_valido"] / d["aereo_valido"].shift(12) - 1) * 100
    d["var_general"] = (d["general"] / d["general"].shift(12) - 1) * 100
    d["var_real"] = (d["real"] / d["real"].shift(12) - 1) * 100
    return d


def por_ano(d):
    """Cada año contra el anterior, usando solo los meses que tienen precio en los dos."""
    filas = []
    for ano in range(int(d.index[-1][:4]), 2016, -1):
        act = d[d.index.str.startswith(str(ano))]
        ant = d.reindex([f"{ano - 1}{m[4:]}" for m in act.index])
        ok = act["aereo_valido"].notna().to_numpy() & ant["aereo_valido"].notna().to_numpy()
        if not ok.any():
            continue
        var = {c: (act[c][ok].mean() / ant[c][ok].mean() - 1) * 100 for c in ("aereo_valido", "general", "real")}
        filas.append({"Año": str(ano), "Meses comparados": int(ok.sum()), "Pasajes aéreos": var["aereo_valido"],
                      "Inflación": var["general"], "Pasajes sin inflación": var["real"]})
    return pd.DataFrame(filas)


def _pct(h, x):
    return "s/d" if pd.isna(x) else f"{'+' if x > 0 else '−' if x < 0 else ''}{h.fmt_decimal(abs(x))}%"


def _contra_2017(real):
    """Nivel frente a 2017 en palabras y redondeado: en 2022 cambió la canasta del índice y más precisión sería engañosa."""
    if 45 <= real <= 55:
        return "costó cerca de la mitad que en 2017"
    cambio = round((real - 100) / 10) * 10
    if cambio == 0:
        return "costó parecido a 2017"
    return f"costó cerca de {abs(cambio)}% {'menos' if cambio < 0 else 'más'} que en 2017"


def _linea(x, y, nombre, color, formato, **linea):
    return go.Scatter(x=x, y=y, name=nombre, mode="lines", connectgaps=False, line=dict(color=color, width=2, **linea),
                      hovertemplate=formato + f"<extra>{nombre}</extra>")


def _marcar_pandemia(fig, d, h):
    """Franja gris en los meses sin precio relevado, si caen dentro del período."""
    v = d[d["repetido"]]
    if v.empty:
        return
    fig.add_vrect(x0=_etiqueta(v.index[0], h), x1=_etiqueta(v.index[-1], h), fillcolor="#94a3b8", opacity=.18, line_width=0)


def _etiqueta(mes, h):
    return f"{h.meses_es[int(mes[5:])]}-{mes[2:4]}"


def mostrar(h):
    if not os.path.exists(ARCHIVO):
        st.error("No está la base de precios (precios_aereos.csv). Esta página no muestra datos estimados.")
        return
    d = cargar_precios(os.path.getmtime(ARCHIVO))
    ult = d.iloc[-1]
    ano, mes = int(d.index[-1][:4]), int(d.index[-1][5:])
    mes_txt, ly_txt = f"{MESES_LARGOS[mes - 1]} de {ano}", f"{MESES_LARGOS[mes - 1]} de {ano - 1}"
    estilo = "background:#e0f2fe;color:#0c4a6e;border-color:#bae6fd;"
    st.markdown(
        '<div class="chips" style="margin:-.4rem 0 1.2rem 0;">'
        f'<a class="chip" href="{URL_IPCBA}" target="_blank" style="{estilo}text-decoration:none;">📡 Fuente: Instituto de Estadística de la Ciudad de Buenos Aires ↗</a>'
        f'<span class="chip" style="{estilo}">📅 Datos hasta {mes_txt}</span>'
        f'<span class="chip" style="{estilo}">💲 Índice general: sin pesos, rutas ni aerolíneas</span>'
        '</div>', unsafe_allow_html=True)

    st.subheader(f"💲 Precio de los pasajes aéreos en {mes_txt}")
    k = st.columns(4)
    k[0].metric("Pasajes en el mes", _pct(h, ult["var_mes"]),
                help="Precio de los pasajes contra el mes anterior, sin descontar la inflación. Se mueve mucho por la temporada.")
    k[1].metric("Pasajes en un año", _pct(h, ult["var_aereo"]),
                help=f"Precio de los pasajes contra {ly_txt}, sin descontar la inflación.")
    k[2].metric("Inflación en un año", _pct(h, ult["var_general"]),
                help=f"Nivel general de precios de la Ciudad de Buenos Aires contra {ly_txt}.")
    k[3].metric("Pasajes, descontando inflación", _pct(h, ult["var_real"]),
                help=f"Cambio de los pasajes contra {ly_txt} después de descontar la inflación. Negativo = volar está más "
                     "barato en relación con el resto de los precios.")
    if pd.notna(ult["var_real"]):
        st.markdown(
            f'<div class="insight">Según los precios de la <b>Ciudad de Buenos Aires</b>, en {mes_txt} volar estaba '
            f'<b>{h.fmt_decimal(abs(ult["var_real"]))}% más {"barato" if ult["var_real"] < 0 else "caro"}</b> que un año antes, '
            f'descontando la inflación. En el promedio de los últimos 12 meses, <b>{_contra_2017(d["real"].iloc[-12:].mean())}</b>.</div>',
            unsafe_allow_html=True)

    periodo = st.segmented_control("Período de los gráficos", list(PERIODOS), default="Desde 2017", key="pre_periodo") or "Desde 2017"
    v = d.loc[PRIMER_MES:]
    if PERIODOS[periodo]:
        v = v.iloc[-PERIODOS[periodo]:]
    x = [_etiqueta(m, h) for m in v.index]
    hay_pandemia = bool(v["repetido"].any())
    eje = dict(categoryorder="array", categoryarray=x, tickangle=-45)

    st.markdown("#### ¿Volar está más caro o más barato?")
    st.caption("Precio de los pasajes descontando la inflación. 100 = promedio de 2017: 50 quiere decir que volar cuesta la mitad que "
               "entonces, en relación con el resto de los precios. Enero suele ser un pico, porque coincide con las vacaciones: "
               "no quiere decir que los pasajes hayan aumentado para todo el año.")
    fig = go.Figure(_linea(x, v["real"], "Pasajes, sin inflación", COLOR_PASAJES, "%{y:.1f}"))
    fig.add_hline(y=100, line=dict(color="#94a3b8", width=1, dash="dot"))
    _marcar_pandemia(fig, v, h)
    fig.update_layout(height=360, showlegend=False, hovermode="x unified", xaxis=eje, margin=dict(l=20, r=35, b=40),
                      yaxis=dict(rangemode="tozero"))
    h.graficar(fig)
    if hay_pandemia:
        st.caption("Franja gris: de abril a octubre de 2020 casi no hubo vuelos y la fuente repite el mismo valor todos los meses. "
                   "Esos meses no se muestran, y tampoco los que se comparan contra ellos un año después.")

    st.markdown("#### Pasajes contra inflación (variación interanual)")
    st.caption("**Todos los porcentajes son interanuales:** cada mes se compara con el mismo mes del año anterior (por ejemplo, enero de "
               "2023 contra enero de 2022). Si la línea de los pasajes va por debajo de la de la inflación, volar se está abaratando "
               "frente al resto.")
    fig = go.Figure([_linea(x, v["var_aereo"], "Pasajes aéreos", COLOR_PASAJES, "%{y:+.1f}%"),
                     _linea(x, v["var_general"], "Inflación", COLOR_INFLACION, "%{y:+.1f}%", dash="dash")])
    fig.add_hline(y=0, line=dict(color="#94a3b8", width=1))
    _marcar_pandemia(fig, v, h)
    fig.update_layout(height=360, hovermode="x unified", xaxis=eje, margin=dict(l=20, r=35, b=40),
                      yaxis=dict(ticksuffix="%"), legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
    h.graficar(fig)

    st.markdown("#### Año por año")
    t = por_ano(d)
    cols = ["Pasajes aéreos", "Inflación", "Pasajes sin inflación"]
    cfg = {c: st.column_config.NumberColumn(c, format="%+.1f%%") for c in cols}
    cfg["Meses comparados"] = st.column_config.NumberColumn("Meses comparados", format="%d")
    h.tabla(t, column_config=cfg, hide_index=True, width="stretch")
    st.caption("Promedio de cada año contra el promedio de los mismos meses del año anterior. En 2020 y 2021 se comparan menos "
               "meses por la pandemia" + (f"; {ano} va hasta {MESES_LARGOS[mes - 1]}." if mes < 12 else "."))

    def _csv():
        s = d.loc[PRIMER_MES:, ["aereo", "general", "real", "var_aereo", "var_general", "var_real"]].round(2)
        s.columns = ["indice_pasajes_aereos", "indice_general", "pasajes_sin_inflacion_2017_100", "var_anual_pasajes_pct",
                     "inflacion_anual_pct", "var_anual_pasajes_sin_inflacion_pct"]
        return s.to_csv(sep=";", decimal=",").encode("utf-8-sig")

    st.download_button("📥 Descargar la serie (CSV)", data=_csv, mime="text/csv",
                       file_name=f"precios_pasajes_aereos_{date.today().strftime('%Y%m%d')}.csv")
    with st.expander("ℹ️ Metodología de esta sección"):
        st.markdown(f"""
**Fuente.** Índice de Precios al Consumidor de la Ciudad de Buenos Aires (IPCBA, base 2021 = 100), que publica todos los meses el
Instituto de Estadística y Censos de la Ciudad. Se usan dos filas: **"Transporte de pasajeros por aire"** y **"Nivel General"**. Hasta
febrero de 2022 es la serie anterior, empalmada por el propio Instituto.

**Qué es un índice.** Muestra cuánto cambió el precio, no cuánto sale un pasaje. Por eso acá no hay valores en pesos.

**Sin inflación.** Es el índice de los pasajes dividido por el nivel general, llevado a 100 = promedio de 2017. La cuenta la hace el monitor
con los dos índices oficiales.

**Para tener en cuenta**
- Mide lo que pagan los hogares de la **Ciudad de Buenos Aires**, no los de todo el país.
- La fuente **no abre** el dato por ruta, por aerolínea ni entre cabotaje e internacional, y su metodología no aclara cuánto pesa cada uno.
- En 2022 cambió la canasta con la que se arma el índice: las comparaciones contra años anteriores son aproximadas.
- Es historia, no pronóstico: **no hay precios futuros**.
""")


def mostrar_fuentes(url_repo):
    st.markdown("---")
    st.markdown(f"""
#### 📚 Fuentes de datos
- **[Índice de precios de la Ciudad de Buenos Aires (IPCBA)]({URL_IPCBA})** (Instituto de Estadística y Censos de la Ciudad): de acá sale
  todo lo que muestra esta sección. También está su [metodología]({URL_METODOLOGIA}).
- **[Archivos de datos y código del monitor]({url_repo})** (GitHub).
""")
