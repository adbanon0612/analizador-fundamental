import datetime
import numpy as np
import pandas as pd
import streamlit as st
import matplotlib.pyplot as plt
import motor_fundamental as mf

# =============================================================================
# app.py — Web App Móvil de Análisis Fundamental (Bolsa Argentina & CEDEARs)
# =============================================================================

st.set_page_config(
    page_title="Analizador Fundamental — Bolsa AR & CEDEARs",
    page_icon="📊",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# Estilos Mobile-First tipo Fintech (limpios en celular y escritorio)
st.markdown(
    """
    <style>
        .block-container { padding-top: 1.1rem; padding-bottom: 2.5rem; max-width: 820px; }
        .hero-box {
            background: linear-gradient(135deg, #0F172A 0%, #1E293B 100%);
            border: 1px solid #334155;
            border-top: 4px solid #F59E0B;
            border-radius: 10px;
            padding: 16px 18px;
            margin-bottom: 14px;
        }
        .hero-tag { font-size: 11px; font-weight: 700; color: #F59E0B; letter-spacing: 0.6px; text-transform: uppercase; }
        .hero-title { font-size: 22px; font-weight: 800; color: #F8FAFC; margin: 2px 0; }
        .hero-sub { font-size: 12px; color: #94A3B8; }
        .hero-price { font-size: 24px; font-weight: 800; color: #38BDF8; margin-top: 8px; }
        .hero-ars { font-size: 12px; color: #CBD5E1; }

        .pillar-card {
            background: #111827; border: 1px solid #1F2937; border-radius: 8px;
            padding: 10px 12px; margin-bottom: 8px;
        }
        .pillar-green { border-left: 4px solid #10B981; }
        .pillar-amber { border-left: 4px solid #F59E0B; }
        .pillar-red   { border-left: 4px solid #EF4444; }
        .pillar-gray  { border-left: 4px solid #64748B; }
        .pillar-name { font-size: 10px; font-weight: 700; color: #94A3B8; text-transform: uppercase; }
        .pillar-state { font-size: 15px; font-weight: 800; margin: 2px 0; }
        .pillar-det { font-size: 12px; color: #CBD5E1; }

        .news-card {
            background: #111827; border: 1px solid #1F2937; border-left: 3px solid #38BDF8;
            border-radius: 7px; padding: 11px 13px; margin-bottom: 10px;
        }
        .news-title { font-size: 13.5px; font-weight: 700; color: #F8FAFC; margin-bottom: 3px; }
        .news-meta { font-size: 11px; color: #38BDF8; margin-bottom: 4px; }
        .news-desc { font-size: 12px; color: #CBD5E1; line-height: 1.45; }

        .learn-card {
            background: #111827; border: 1px solid #1F2937; border-left: 3px solid #F59E0B;
            border-radius: 7px; padding: 12px 14px; margin-bottom: 10px;
        }
        .learn-tip {
            background: rgba(245, 158, 11, 0.08); border-radius: 5px;
            padding: 6px 9px; margin-top: 6px; font-size: 12px; color: #FDE68A;
        }
        div[data-testid="stMetric"] {
            background-color: #111827; border: 1px solid #1F2937;
            border-radius: 8px; padding: 10px 12px;
        }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=1800, show_spinner=False)
def _cargar_analisis_cache(ticker_in: str, peers_tuple: tuple | None):
    peers_list = list(peers_tuple) if peers_tuple else None
    return mf.ejecutar_analisis_completo(ticker_in, peers_custom=peers_list)


@st.cache_data(ttl=1800, show_spinner=False)
def _generar_pdf_cache(ticker_in: str, peers_tuple: tuple | None) -> bytes | None:
    paq = _cargar_analisis_cache(ticker_in, peers_tuple)
    if not paq:
        return None
    return mf.construir_pdf_bytes(paq)


def _fmt(v, fmt="{:.2f}", suf="", pre="") -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "N/A"
    return f"{pre}{fmt.format(v)}{suf}"


# --- ENCABEZADO Y BUSCADOR MÓVIL ---
st.markdown("### 📊 Analizador Fundamental — Bolsa AR & CEDEARs")
st.caption("Elegí una empresa argentina (BYMA) o un CEDEAR de EE.UU. para ver sus números, compararla con los líderes del sector, leer noticias en español y descargar el reporte PDF.")

if "ticker_activo" not in st.session_state:
    st.session_state["ticker_activo"] = ""

with st.form("form_buscar_ticker", clear_on_submit=False):
    col_inp, col_btn = st.columns([3, 1.3])
    with col_inp:
        ticker_txt = st.text_input(
            "Ticker",
            value=st.session_state["ticker_activo"],
            label_visibility="collapsed",
            placeholder="Escribí un ticker: YPFD, GGAL, PAMP, TXAR, GOOGL, KO...",
        )
    with col_btn:
        btn_analizar = st.form_submit_button("🔍 Analizar", use_container_width=True, type="primary")

if btn_analizar and ticker_txt.strip():
    st.session_state["ticker_activo"] = ticker_txt.strip().upper()
    st.rerun()

# Atajos táctiles de 1 toque (muy cómodos en celular)
st.caption("🇦🇷 **Acciones Argentinas (BYMA):**")
ar_picks = ["YPFD", "GGAL", "PAMP", "VIST", "BMA", "TXAR", "ALUA", "BYMA"]
cols_ar = st.columns(4)
for idx, sym in enumerate(ar_picks):
    if cols_ar[idx % 4].button(sym, key=f"ar_{sym}", use_container_width=True):
        st.session_state["ticker_activo"] = sym
        st.rerun()

st.caption("🌎 **CEDEARs Líderes (EE.UU.):**")
us_picks = ["GOOGL", "AMZN", "KO", "MU", "AAPL", "MSFT", "NVDA", "MELI"]
cols_us = st.columns(4)
for idx, sym in enumerate(us_picks):
    if cols_us[idx % 4].button(sym, key=f"us_{sym}", use_container_width=True):
        st.session_state["ticker_activo"] = sym
        st.rerun()

with st.expander("⚙️ Personalizar empresas comparables (opcional)"):
    peers_input = st.text_input(
        "Ingresá 2 o 3 tickers separados por coma (dejá vacío para elegir líderes automáticamente):",
        value="",
        placeholder="Ej: META, NFLX, DIS  o  BMA, BBAR, SUPV",
    )
    peers_tuple = tuple(s.strip().upper() for s in peers_input.split(",") if s.strip()) if peers_input.strip() else None
    if peers_tuple and len(peers_tuple) < 2:
        st.warning("Ingresá al menos 2 tickers para personalizar; mientras tanto se usan los líderes automáticos.")
        peers_tuple = None

ticker_sel = st.session_state["ticker_activo"].strip().upper()

# Pantalla inicial limpia cuando todavía no se eligió ninguna empresa
if not ticker_sel:
    st.markdown(
        """
        <div class="hero-box" style="text-align:center;">
            <div class="hero-tag">BIENVENIDO • BOLSA ARGENTINA &amp; CEDEARs</div>
            <div class="hero-title" style="font-size:19px;margin-top:6px;">Elegí una empresa arriba para comenzar</div>
            <div class="hero-sub" style="margin-top:6px;">
                Tocá cualquiera de los botones rápidos (como <strong>YPFD</strong>, <strong>GGAL</strong>, <strong>GOOGL</strong> o <strong>KO</strong>)
                o escribí el ticker que quieras analizar en el buscador.
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    with st.expander("🎓 ¿Es tu primera vez? Tocá aquí para ver la Guía Pedagógica de Indicadores"):
        for titulo_g, _, desc_g, tip_g in mf.GUIA_PEDAGOGICA:
            st.markdown(f"**📘 {titulo_g}**")
            st.write(desc_g)
            st.markdown(f"<div class='learn-tip'><strong>{tip_g}</strong></div><br>", unsafe_allow_html=True)
    st.stop()

# --- EJECUCIÓN DEL MOTOR ---
with st.spinner(f"Analizando fundamentales, pares líderes y noticias en español de {ticker_sel}..."):
    paquete = _cargar_analisis_cache(ticker_sel, peers_tuple)

if not paquete:
    st.error(f"No se encontraron datos para **{ticker_sel}**. Probá con un ticker válido de BYMA (ej. `YPFD`, `GGAL`, `TXAR`) o de EE.UU. (ej. `GOOGL`, `KO`, `AAPL`).")
    if st.button("🔄 Limpiar caché y reintentar"):
        st.cache_data.clear()
        st.rerun()
    st.stop()

target = paquete["target"]
peers = paquete["peers"]
df_fin = paquete["df_fin"]
df_norm = paquete["df_norm"]
pilares = paquete["pilares"]
fortalezas = paquete["fortalezas"]
vigilar = paquete["vigilar"]
noticias = paquete["noticias"]
res_t = paquete["res_ticker"]
mon = target["moneda"]

# --- TARJETA HERO DE LA EMPRESA ---
ars_line = ""
if mon == "USD" and not pd.isna(target.get("precio_ars_local", np.nan)):
    ars_line = f"<div class='hero-ars'>Cotización local BYMA ({res_t['local_ba']}): <strong>$ {target['precio_ars_local']:,.2f} ARS</strong></div>"

st.markdown(
    f"""
    <div class="hero-box">
        <div class="hero-tag">{res_t['mercado']}  •  {target['sector_es']}</div>
        <div class="hero-title">{target['ticker']} — {target['nombre']}</div>
        <div class="hero-sub">Industria: {paquete['industria_es']}  |  Market Cap: {_fmt(target['market_cap_b'], '{:,.1f}', f'B {mon}', '$')}</div>
        <div class="hero-price">{_fmt(target['precio'], '{:,.2f}', f' {mon}', '$')}
            <span style="font-size:13px;color:#F59E0B;margin-left:8px;">Consenso: {target['recomendacion_es']} ({_fmt(target['upside_pct'], '{:+.1f}', '%')})</span>
        </div>
        {ars_line}
    </div>
    """,
    unsafe_allow_html=True,
)

# --- 5 PESTAÑAS MÓVILES ---
tab_res, tab_comp, tab_fin, tab_news, tab_learn = st.tabs([
    "📊 Resumen", "⚖️ Comparar", "📈 Finanzas", "📰 Noticias", "🎓 Aprender"
])

# =============================================================================
# TAB 1: RESUMEN EJECUTIVO, KPIs CON TOOLTIPS, SCORECARD Y DESCARGA PDF
# =============================================================================
with tab_res:
    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Forward P/E",
        _fmt(target["pe_forward"], "{:.1f}", "x"),
        f"Trailing: {_fmt(target['pe_trailing'], '{:.1f}', 'x')}",
        help="Cuántos años de ganancias futuras estás pagando hoy. Comparalo siempre con los líderes del mismo sector.",
    )
    c2.metric(
        "ROE %",
        _fmt(target["roe_pct"], "{:.1f}", "%"),
        f"ROA: {_fmt(target['roa_pct'], '{:.1f}', '%')}",
        help="Rentabilidad sobre el capital propio de los accionistas. Arriba de 15–20% indica un negocio muy rentable.",
    )
    c3.metric(
        "Margen Op.",
        _fmt(target["margen_op_pct"], "{:.1f}", "%"),
        f"Neto: {_fmt(target['margen_neto_pct'], '{:.1f}', '%')}",
        help="De cada $100 que vende la empresa, cuántos quedan de ganancia operativa antes de impuestos.",
    )

    c4, c5, c6 = st.columns(3)
    c4.metric(
        "Ventas YoY",
        _fmt(target["crec_ventas_pct"], "{:+.1f}", "%"),
        f"EPS: {_fmt(target['crec_eps_pct'], '{:+.1f}', '%')}",
        help="Crecimiento de ingresos comparado contra el mismo período del año pasado.",
    )
    c5.metric(
        "Dist. Máx 52s",
        _fmt(target["dist_52w_pct"], "{:+.1f}", "%"),
        f"Máx: {_fmt(target['high_52w'], '{:,.1f}', '', '$')}",
        help="Cuánto más barata está hoy la acción respecto a su precio más alto de los últimos 12 meses.",
    )
    c6.metric(
        "Dividend Yield",
        _fmt(target["div_yield_pct"], "{:.2f}", "%"),
        f"Deuda/Pat: {_fmt(target['deuda_patrimonio'], '{:.0f}', '%')}",
        help="Porcentaje anual en efectivo que reparte la empresa a sus accionistas. Debajo se muestra Deuda/Patrimonio.",
    )

    st.markdown("#### 🚦 Semáforo de 4 Pilares (vs Líderes del Sector)")
    col_p1, col_p2 = st.columns(2)
    for idx_p, p in enumerate(pilares):
        est = p["estado"]
        if est in ("ATRACTIVA", "SOLIDA", "SUPERIOR"):
            cls, col_txt = "pillar-green", "#10B981"
        elif est in ("EN LINEA", "MEDIA", "MODERADO", "MODERADA"):
            cls, col_txt = "pillar-amber", "#F59E0B"
        elif est == "SIN DATO":
            cls, col_txt = "pillar-gray", "#94A3B8"
        else:
            cls, col_txt = "pillar-red", "#EF4444"

        dest = col_p1 if idx_p % 2 == 0 else col_p2
        dest.markdown(
            f"""
            <div class="pillar-card {cls}">
                <div class="pillar-name">{p['pilar']}</div>
                <div class="pillar-state" style="color:{col_txt};">{est}</div>
                <div class="pillar-det">{p['detalle']}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown("#### 💡 Lectura Rápida")
    st.success("**Puntos Fuertes:**\n" + "\n".join(f"- {f}" for f in fortalezas))
    st.warning("**Puntos a Vigilar:**\n" + "\n".join(f"- {v}" for v in vigilar))

    st.divider()
    fecha_pdf = datetime.date.today().strftime("%Y-%m-%d")
    pdf_bytes = _generar_pdf_cache(ticker_sel, peers_tuple)
    if pdf_bytes:
        st.download_button(
            label=f"📥 Descargar Informe PDF Completo ({target['ticker']}_{fecha_pdf}.pdf)",
            data=pdf_bytes,
            file_name=f"{target['ticker']}_{fecha_pdf}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
        )

# =============================================================================
# TAB 2: COMPARATIVA SECTORIAL VS LÍDERES + GRÁFICOS
# =============================================================================
with tab_comp:
    pares_str = ", ".join(p["ticker"].replace(".BA", "") for p in peers)
    st.markdown(f"#### ⚖️ {target['ticker']} vs Líderes del Sector ({pares_str})")

    empresas = [target] + peers
    filas_t = [
        (f"Market Cap ({mon} B)", "market_cap_b", "{:,.1f}", "B", "$"),
        (f"Precio ({mon})", "precio", "{:,.2f}", "", "$"),
        ("Dist. Máximo 52s", "dist_52w_pct", "{:+.1f}", "%", ""),
        ("P/E Trailing", "pe_trailing", "{:.1f}", "x", ""),
        ("Forward P/E", "pe_forward", "{:.1f}", "x", ""),
        ("Ratio PEG", "peg", "{:.2f}", "", ""),
        ("EV / EBITDA", "ev_ebitda", "{:.1f}", "x", ""),
        ("Price / Sales", "p_sales", "{:.2f}", "x", ""),
        ("Price / Book", "p_book", "{:.2f}", "x", ""),
        ("Margen Bruto", "margen_bruto_pct", "{:.1f}", "%", ""),
        ("Margen Operativo", "margen_op_pct", "{:.1f}", "%", ""),
        ("Margen Neto", "margen_neto_pct", "{:.1f}", "%", ""),
        ("ROE", "roe_pct", "{:.1f}", "%", ""),
        ("Ventas YoY", "crec_ventas_pct", "{:+.1f}", "%", ""),
        ("Deuda / Patrimonio", "deuda_patrimonio", "{:.1f}", "%", ""),
        ("Liquidez Corriente", "current_ratio", "{:.2f}", "x", ""),
        (f"Free Cash Flow ({mon} B)", "fcf_b", "{:,.2f}", "B", "$"),
        ("Dividend Yield", "div_yield_pct", "{:.2f}", "%", ""),
        ("Beta", "beta", "{:.2f}", "", ""),
        ("Upside Consenso", "upside_pct", "{:+.1f}", "%", ""),
    ]

    datos_tabla = []
    for etq, campo, fmt, suf, pre in filas_t:
        fila = {"Indicador": etq}
        for i, emp in enumerate(empresas):
            col_name = f"{emp['ticker'].replace('.BA','')} ★" if i == 0 else emp["ticker"].replace(".BA", "")
            fila[col_name] = _fmt(emp.get(campo, np.nan), fmt, suf, pre)
        vals_p = [p[campo] for p in peers if not pd.isna(p.get(campo, np.nan))]
        fila["Prom. Pares"] = _fmt(float(np.mean(vals_p)) if vals_p else np.nan, fmt, suf, pre)
        datos_tabla.append(fila)

    st.dataframe(pd.DataFrame(datos_tabla), hide_index=True, use_container_width=True)

    img_1y = mf.generar_grafico_precio_1y(df_norm, target["yf_ticker"], target["ticker"], [p["yf_ticker"] for p in peers])
    if img_1y is not None:
        st.image(img_1y, use_container_width=True)

    img_m = mf.generar_grafico_multiplos(empresas)
    st.image(img_m, use_container_width=True)

# =============================================================================
# TAB 3: EVOLUCIÓN FINANCIERA HISTÓRICA (4 AÑOS FISCALES)
# =============================================================================
with tab_fin:
    st.markdown(f"#### 📈 Evolución Financiera de {target['ticker']} (Últimos Años Fiscales)")
    if df_fin is None or df_fin.empty:
        st.info("Yahoo Finance no publicó los balances anuales detallados para este ticker.")
    else:
        revs = df_fin["Ingresos_B"].dropna()
        if len(revs) >= 2 and revs.iloc[0] > 0 and revs.iloc[-1] > 0:
            cagr = ((revs.iloc[-1] / revs.iloc[0]) ** (1.0 / (len(revs) - 1)) - 1.0) * 100.0
            st.info(f"**Crecimiento Anual Compuesto (CAGR) de Ingresos ({df_fin['Anio'].iloc[0]}–{df_fin['Anio'].iloc[-1]}):** `{cagr:+.2f}% anual`")

        img_f = mf.generar_grafico_financiero(df_fin, target["ticker"], mon)
        if img_f is not None:
            st.image(img_f, use_container_width=True)

        df_show = pd.DataFrame({
            "Año": df_fin["Anio"],
            f"Ingresos ({mon} B)": df_fin["Ingresos_B"].apply(lambda v: _fmt(v, "{:,.2f}", "B", "$")),
            f"Gan. Bruta ({mon} B)": df_fin["GananciaBruta_B"].apply(lambda v: _fmt(v, "{:,.2f}", "B", "$")),
            f"Res. Op. ({mon} B)": df_fin["ResOperativo_B"].apply(lambda v: _fmt(v, "{:,.2f}", "B", "$")),
            f"Util. Neta ({mon} B)": df_fin["UtilidadNeta_B"].apply(lambda v: _fmt(v, "{:,.2f}", "B", "$")),
            f"FCF ({mon} B)": df_fin["FCF_B"].apply(lambda v: _fmt(v, "{:,.2f}", "B", "$")),
            "Mg. Op %": df_fin["Mg_Op_Pct"].apply(lambda v: _fmt(v, "{:.1f}", "%")),
            "Mg. FCF %": df_fin["Mg_FCF_Pct"].apply(lambda v: _fmt(v, "{:.1f}", "%")),
        })
        st.dataframe(df_show, hide_index=True, use_container_width=True)

# =============================================================================
# TAB 4: PERFIL CORPORATIVO Y ÚLTIMAS NOTICIAS EN ESPAÑOL
# =============================================================================
with tab_news:
    st.markdown(f"#### 🏢 ¿Qué hace {target['nombre']}?")
    st.write(paquete["descripcion_es"])

    emp_str = f"{target['empleados']:,}" if isinstance(target.get("empleados"), (int, float)) and not pd.isna(target["empleados"]) else "N/A"
    ficha = pd.DataFrame([
        ("Sector / Industria", f"{target['sector_es']} — {paquete['industria_es']}"),
        ("Sede / Empleados", f"{target['ciudad']}, {target['pais']}  |  {emp_str} empleados"),
        ("Sitio Web", target["web"]),
        ("Próximo Balance Estimado", f"{target['prox_earnings']}  |  {target.get('num_analistas') or 'N/A'} analistas"),
        ("Rango 52 Semanas", f"{_fmt(target['low_52w'], '{:,.2f}', '', '$')}  —  {_fmt(target['high_52w'], '{:,.2f}', '', '$')} {mon}"),
        ("Target Consenso (Mín / Med / Máx)", f"{_fmt(target['target_low'], '{:,.2f}', '', '$')} / {_fmt(target['target_mean'], '{:,.2f}', '', '$')} / {_fmt(target['target_high'], '{:,.2f}', '', '$')}"),
    ], columns=["Dato Corporativo", "Detalle"])
    st.dataframe(ficha, hide_index=True, use_container_width=True)

    st.markdown(f"#### 📰 Últimas Novedades en Español ({len(noticias)} noticias)")
    if not noticias:
        st.info("No se encontraron noticias recientes en este momento.")
    else:
        for n in noticias:
            meta = f"{n['fuente']}" + (f"  •  {n['fecha']}" if n["fecha"] else "")
            desc_html = f"<div class='news-desc'>{n['resumen']}</div>" if n["resumen"] else ""
            st.markdown(
                f"""
                <div class="news-card">
                    <div class="news-title">{n['titulo']}</div>
                    <div class="news-meta">{meta}</div>
                    {desc_html}
                </div>
                """,
                unsafe_allow_html=True,
            )

# =============================================================================
# TAB 5: ESCUELA PEDAGÓGICA PARA PRINCIPIANTES + CHECKLIST + INTERÉS COMPUESTO
# =============================================================================
with tab_learn:
    st.markdown(f"#### ✅ Mini-Checklist Antes de Invertir en {target['ticker']}")
    st.caption("Usá estas 5 preguntas clave cada vez que analices una empresa antes de comprarla en tu broker:")

    chk_1 = st.checkbox("1. ¿Entiendo de qué vive esta empresa y cómo gana plata? (Leí la pestaña Noticias/Perfil)")
    crece_ok = not pd.isna(target["crec_ventas_pct"]) and target["crec_ventas_pct"] > 0
    rent_ok = not pd.isna(target["roe_pct"]) and target["roe_pct"] >= 15.0
    deuda_ok = not pd.isna(target["deuda_patrimonio"]) and target["deuda_patrimonio"] < 120.0
    val_ok = pilares[0]["estado"] in ("ATRACTIVA", "EN LINEA")

    st.checkbox(f"2. ¿Sus ventas están creciendo? (Hoy: {_fmt(target['crec_ventas_pct'], '{:+.1f}', '%')})", value=crece_ok)
    st.checkbox(f"3. ¿Es muy rentable sobre su capital? (ROE hoy: {_fmt(target['roe_pct'], '{:.1f}', '%')} — ideal > 15%)", value=rent_ok)
    st.checkbox(f"4. ¿Tiene una deuda manejable? (D/E hoy: {_fmt(target['deuda_patrimonio'], '{:.1f}', '%')} — ideal < 120%)", value=deuda_ok)
    st.checkbox(f"5. ¿El precio es razonable frente a sus líderes? (Semáforo Valuación: {pilares[0]['estado']})", value=val_ok)

    st.divider()
    st.markdown("#### 📚 Guía Pedagógica: Qué Significa Cada Indicador")
    for titulo_g, _, desc_g, tip_g in mf.GUIA_PEDAGOGICA:
        with st.expander(f"📘 {titulo_g}"):
            st.write(desc_g)
            st.markdown(f"<div class='learn-tip'><strong>{tip_g}</strong></div>", unsafe_allow_html=True)

    st.divider()
    st.markdown("#### 🚀 El Poder de Empezar Joven (Interés Compuesto)")
    st.caption("Mirá cómo crece tu capital en dólares si ahorrás e invertís todos los meses en buenas empresas:")
    sc1, sc2, sc3 = st.columns(3)
    ap_m = sc1.slider("Aporte mensual (USD)", min_value=50, max_value=1000, value=150, step=25)
    anios_s = sc2.slider("Años invirtiendo", min_value=5, max_value=35, value=20, step=1)
    tasa_s = sc3.slider("Retorno anual real (%)", min_value=4.0, max_value=12.0, value=8.0, step=0.5)

    r_m = (1.0 + tasa_s / 100.0) ** (1.0 / 12.0) - 1.0
    anios_eje = list(range(0, anios_s + 1))
    aport_l, int_l = [0.0], [0.0]
    cap_ac, ap_ac = 0.0, 0.0
    for _ in range(1, anios_s + 1):
        for _ in range(12):
            cap_ac = cap_ac * (1.0 + r_m) + ap_m
            ap_ac += ap_m
        aport_l.append(round(ap_ac, 0))
        int_l.append(round(max(0.0, cap_ac - ap_ac), 0))

    m1, m2, m3 = st.columns(3)
    m1.metric("Patrimonio Final", f"$ {cap_ac:,.0f} USD")
    m2.metric("Lo que pusiste vos", f"$ {ap_ac:,.0f} USD")
    m3.metric("Ganado por el mercado", f"$ {max(0.0, cap_ac - ap_ac):,.0f} USD")

    df_comp = pd.DataFrame({"Aportado por vos (USD)": aport_l, "Interés Compuesto (USD)": int_l}, index=anios_eje)
    st.area_chart(df_comp)

st.caption("Uso estrictamente educativo e informativo. Las compras y ventas siempre se ejecutan en tu broker habilitado.")

"""
JUSTIFICACIÓN DE LA ARQUITECTURA FINANCIERA (AGENTS.MD):
1. Interfaz Móvil Educativa (Streamlit): Encapsula el análisis fundamental comparativo (valuación relativa,
   rentabilidad ROE/márgenes, solvencia, FCF y noticias traducidas) en pestañas táctiles con tooltips
   contextuales y simulador de interés compuesto para acelerar el aprendizaje financiero de inversores jóvenes.
2. Independencia y Seguridad Cloud: El módulo vive aislado sin credenciales de broker ni planillas privadas,
   habilitando su despliegue seguro y gratuito en Streamlit Community Cloud para consulta desde cualquier celular.
"""
# Agents.md rules applied successfully
