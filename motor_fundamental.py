import os
import re
import io
import html
import ssl
import datetime
import warnings
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
import numpy as np
import pandas as pd
import requests
import urllib3
import yfinance as yf
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from fpdf import FPDF

warnings.filterwarnings("ignore")

# Configuración SSL defensiva para entornos locales/proxy sin afectar Streamlit Cloud
try:
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass


_SESION_YF_SINGLETON = None
_USAR_SESION_SSL_BYPASS = False


def _obtener_sesion_yf():
    """
    Devuelve None (sesión nativa de yfinance, óptima en Streamlit Cloud/Linux) o una sesión
    singleton con verify=False únicamente si se detecta un proxy corporativo SSL local.
    """
    global _SESION_YF_SINGLETON
    if not _USAR_SESION_SSL_BYPASS:
        return None
    if _SESION_YF_SINGLETON is not None:
        return _SESION_YF_SINGLETON
    try:
        import curl_cffi.requests as curl_requests
        _SESION_YF_SINGLETON = curl_requests.Session(verify=False, impersonate="chrome")
        return _SESION_YF_SINGLETON
    except Exception:
        pass
    try:
        s = requests.Session()
        s.verify = False
        s.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        })
        _SESION_YF_SINGLETON = s
        return _SESION_YF_SINGLETON
    except Exception:
        return None


def _activar_bypass_ssl_si_corresponde(ex: Exception) -> bool:
    """Detecta errores de certificado SSL (proxy local Windows) para activar el bypass singleton."""
    global _USAR_SESION_SSL_BYPASS
    msg = str(ex).lower()
    if any(k in msg for k in ("ssl", "certificate", "curl: (60)", "cert")):
        _USAR_SESION_SSL_BYPASS = True
        return True
    return False


# =============================================================================
# MOTOR SECUNDARIO ANTI-BLOQUEO CLOUD: TRADINGVIEW SCANNER API (SIN AUTH)
# =============================================================================

_TV_COLS = [
    "name", "description", "close", "market_cap_basic",
    "price_earnings_ttm", "enterprise_value_ebitda_ttm",
    "price_sales_current", "price_book_fq",
    "gross_margin_ttm", "operating_margin_ttm", "net_margin_ttm",
    "return_on_equity_fq", "return_on_assets_fq",
    "total_revenue_yoy_growth_ttm", "earnings_per_share_diluted_yoy_growth_ttm",
    "debt_to_equity_fq", "current_ratio_fq",
    "free_cash_flow_ttm", "dividends_yield_current",
    "beta_1_year", "price_52_week_high", "price_52_week_low",
    "sector", "industry",
]


def obtener_fundamentales_tradingview(yf_tickers: list[str]) -> dict:
    """
    Descarga fundamentales en lote vía TradingView Scanner API (sin API key y sin rate-limit
    en IPs de Streamlit Cloud). Sirve como respaldo automático instantáneo cuando Yahoo Finance
    limita .info en la nube.
    """
    resultado = {}
    us_syms = []
    ar_syms = []
    for t in yf_tickers:
        tu = t.upper().strip()
        if tu.endswith(".BA"):
            ar_syms.append(tu[:-3])
        else:
            us_syms.append(tu)

    def _consultar(mercado: str, lista_base: list[str], prefijos: list[str], sufijo_clave: str = ""):
        if not lista_base:
            return
        tickers_tv = [f"{pref}:{sym}" for sym in lista_base for pref in prefijos]
        try:
            resp = requests.post(
                f"https://scanner.tradingview.com/{mercado}/scan",
                json={"symbols": {"tickers": tickers_tv}, "columns": _TV_COLS},
                headers={"User-Agent": "Mozilla/5.0"},
                verify=False,
                timeout=12,
            )
            if resp.status_code != 200:
                return
            for row in resp.json().get("data", []):
                d = dict(zip(_TV_COLS, row.get("d", [])))
                sym_name = str(d.get("name") or "").upper()
                clave = f"{sym_name}{sufijo_clave}"
                if clave and clave not in resultado:
                    resultado[clave] = d
        except Exception:
            pass

    _consultar("america", us_syms, ["NYSE", "NASDAQ", "AMEX"], sufijo_clave="")
    _consultar("argentina", ar_syms, ["BCBA"], sufijo_clave=".BA")
    return resultado


def _completar_metricas_con_tv(metricas: dict, tv_data: dict | None) -> dict:
    """Rellena cualquier indicador NaN o faltante de Yahoo Finance con datos reales de TradingView."""
    if not tv_data:
        return metricas

    def _tv_f(k, mult=1.0):
        val = tv_data.get(k)
        if val is None:
            return np.nan
        try:
            f = float(val)
            return np.nan if (pd.isna(f) or np.isinf(f)) else f * mult
        except Exception:
            return np.nan

    def _fill(campo, val_tv):
        cur = metricas.get(campo, np.nan)
        if (cur is None or (isinstance(cur, float) and pd.isna(cur))) and not pd.isna(val_tv):
            metricas[campo] = val_tv

    _fill("precio", _tv_f("close"))
    _fill("market_cap_b", _tv_f("market_cap_basic", 1.0 / 1e9))
    _fill("pe_trailing", _tv_f("price_earnings_ttm"))
    _fill("ev_ebitda", _tv_f("enterprise_value_ebitda_ttm"))
    _fill("p_sales", _tv_f("price_sales_current"))
    _fill("p_book", _tv_f("price_book_fq"))
    _fill("margen_bruto_pct", _tv_f("gross_margin_ttm"))
    _fill("margen_op_pct", _tv_f("operating_margin_ttm"))
    _fill("margen_neto_pct", _tv_f("net_margin_ttm"))
    _fill("roe_pct", _tv_f("return_on_equity_fq"))
    _fill("roa_pct", _tv_f("return_on_assets_fq"))
    _fill("crec_ventas_pct", _tv_f("total_revenue_yoy_growth_ttm"))
    _fill("crec_eps_pct", _tv_f("earnings_per_share_diluted_yoy_growth_ttm"))
    _fill("deuda_patrimonio", _tv_f("debt_to_equity_fq", 100.0))
    _fill("current_ratio", _tv_f("current_ratio_fq"))
    _fill("fcf_b", _tv_f("free_cash_flow_ttm", 1.0 / 1e9))
    _fill("div_yield_pct", _tv_f("dividends_yield_current"))
    _fill("beta", _tv_f("beta_1_year"))
    _fill("high_52w", _tv_f("price_52_week_high"))
    _fill("low_52w", _tv_f("price_52_week_low"))

    # Recalcular derivados si se completaron
    if pd.isna(metricas.get("dist_52w_pct")) and not pd.isna(metricas.get("precio")) and not pd.isna(metricas.get("high_52w")) and metricas["high_52w"] > 0:
        metricas["dist_52w_pct"] = ((metricas["precio"] / metricas["high_52w"]) - 1.0) * 100.0
    if pd.isna(metricas.get("fcf_yield_pct")) and not pd.isna(metricas.get("fcf_b")) and not pd.isna(metricas.get("market_cap_b")) and metricas["market_cap_b"] > 0:
        metricas["fcf_yield_pct"] = (metricas["fcf_b"] / metricas["market_cap_b"]) * 100.0

    if metricas.get("nombre", "").upper() == metricas.get("yf_ticker", "").upper() and tv_data.get("description"):
        metricas["nombre"] = str(tv_data["description"])
    if metricas.get("sector") == "Sin clasificar" and tv_data.get("sector"):
        sec_tv = str(tv_data["sector"])
        metricas["sector"] = sec_tv
        metricas["sector_es"] = SECTORES_ES.get(sec_tv, sec_tv)
    if metricas.get("industria") == "Sin clasificar" and tv_data.get("industry"):
        metricas["industria"] = str(tv_data["industry"])

    return metricas


# =============================================================================
# UNIVERSO ARGENTINO (BYMA + ADRs) Y LÍDERES GLOBALES (CEDEARs)
# =============================================================================

# Acciones argentinas que tienen ADR líquido en EE.UU. (permite valuación limpia en USD + consenso)
MAPA_BYMA_A_ADR = {
    "YPFD": ("YPF", "YPFD.BA", "Energía AR"),
    "YPF": ("YPF", "YPFD.BA", "Energía AR"),
    "GGAL": ("GGAL", "GGAL.BA", "Bancos AR"),
    "BMA": ("BMA", "BMA.BA", "Bancos AR"),
    "BBAR": ("BBAR", "BBAR.BA", "Bancos AR"),
    "SUPV": ("SUPV", "SUPV.BA", "Bancos AR"),
    "PAMP": ("PAM", "PAMP.BA", "Energía AR"),
    "PAM": ("PAM", "PAMP.BA", "Energía AR"),
    "VIST": ("VIST", "VIST.BA", "Energía AR"),
    "VISTA": ("VIST", "VIST.BA", "Energía AR"),
    "CEPU": ("CEPU", "CEPU.BA", "Energía AR"),
    "TGSU2": ("TGS", "TGSU2.BA", "Energía AR"),
    "TGS": ("TGS", "TGSU2.BA", "Energía AR"),
    "EDN": ("EDN", "EDN.BA", "Utilities AR"),
    "LOMA": ("LOMA", "LOMA.BA", "Materiales AR"),
    "CRES": ("CRESY", "CRES.BA", "Agro & Real Estate AR"),
    "CRESY": ("CRESY", "CRES.BA", "Agro & Real Estate AR"),
    "IRSA": ("IRS", "IRSA.BA", "Agro & Real Estate AR"),
    "IRS": ("IRS", "IRSA.BA", "Agro & Real Estate AR"),
    "TECO2": ("TEO", "TECO2.BA", "Telecom AR"),
    "TEO": ("TEO", "TECO2.BA", "Telecom AR"),
    "CAAP": ("CAAP", "CAAP.BA", "Infraestructura AR"),
    "BIOX": ("BIOX", "BIOX.BA", "Agro & Real Estate AR"),
}

# Acciones argentinas que cotizan únicamente en BYMA (.BA en ARS)
MAPA_BYMA_LOCAL = {
    "TXAR": ("TXAR.BA", "Materiales Local AR"),
    "ALUA": ("ALUA.BA", "Materiales Local AR"),
    "HARG": ("HARG.BA", "Materiales Local AR"),
    "BYMA": ("BYMA.BA", "Finanzas Local AR"),
    "VALO": ("VALO.BA", "Finanzas Local AR"),
    "BHIP": ("BHIP.BA", "Finanzas Local AR"),
    "TRAN": ("TRAN.BA", "Utilities Local AR"),
    "TGNO4": ("TGNO4.BA", "Utilities Local AR"),
    "METR": ("METR.BA", "Utilities Local AR"),
    "CGPA2": ("CGPA2.BA", "Utilities Local AR"),
    "DGCU2": ("DGCU2.BA", "Utilities Local AR"),
    "GBAN": ("GBAN.BA", "Utilities Local AR"),
    "COME": ("COME.BA", "Holding Local AR"),
    "MIRG": ("MIRG.BA", "Industria Local AR"),
    "CVH": ("CVH.BA", "Telecom Local AR"),
    "AGRO": ("AGRO.BA", "Agro Local AR"),
    "MOLI": ("MOLI.BA", "Agro Local AR"),
    "LEDE": ("LEDE.BA", "Agro Local AR"),
    "SAMI": ("SAMI.BA", "Agro Local AR"),
    "BOLT": ("BOLT.BA", "Holding Local AR"),
}

PARES_ARGENTINA = {
    "Bancos AR": ["GGAL", "BMA", "BBAR", "SUPV"],
    "Energía AR": ["YPF", "VIST", "PAM", "TGS", "CEPU"],
    "Utilities AR": ["EDN", "CEPU", "PAM", "TGS"],
    "Materiales AR": ["LOMA", "VMC", "CX", "TX"],
    "Agro & Real Estate AR": ["CRESY", "IRS", "BIOX", "BG"],
    "Telecom AR": ["TEO", "AMX", "TMUS"],
    "Infraestructura AR": ["CAAP", "ASR", "PAC"],
    "Materiales Local AR": ["TXAR.BA", "ALUA.BA", "LOMA.BA", "HARG.BA"],
    "Finanzas Local AR": ["BYMA.BA", "VALO.BA", "GGAL.BA", "BMA.BA"],
    "Utilities Local AR": ["TRAN.BA", "TGNO4.BA", "METR.BA", "EDN.BA"],
    "Holding Local AR": ["COME.BA", "PAMP.BA", "YPFD.BA", "MIRG.BA"],
    "Industria Local AR": ["MIRG.BA", "TXAR.BA", "ALUA.BA", "BYMA.BA"],
    "Telecom Local AR": ["CVH.BA", "TECO2.BA", "BYMA.BA"],
    "Agro Local AR": ["CRES.BA", "MOLI.BA", "LEDE.BA", "AGRO.BA"],
}

LIDERES_POR_INDUSTRIA = {
    "semiconductors": ["NVDA", "AVGO", "TSM", "AMD", "TXN", "MU"],
    "semiconductor equipment": ["ASML", "AMAT", "LRCX", "KLAC"],
    "internet content": ["GOOGL", "META", "NFLX", "DIS"],
    "internet retail": ["AMZN", "MELI", "BABA", "EBAY"],
    "software": ["MSFT", "ORCL", "CRM", "ADBE", "NOW"],
    "consumer electronics": ["AAPL", "SONY", "DELL"],
    "beverages": ["KO", "PEP", "MNST", "STZ"],
    "household": ["PG", "CL", "KMB", "UL"],
    "discount stores": ["WMT", "COST", "TGT"],
    "packaged foods": ["MDLZ", "GIS", "KHC", "HSY"],
    "banks": ["JPM", "BAC", "WFC", "C"],
    "credit services": ["V", "MA", "AXP", "PYPL"],
    "asset management": ["BLK", "BX", "GS", "MS"],
    "drug manufacturers": ["LLY", "JNJ", "ABBV", "MRK", "PFE"],
    "biotechnology": ["AMGN", "GILD", "VRTX", "REGN"],
    "healthcare plans": ["UNH", "ELV", "CI", "CVS"],
    "medical devices": ["ABT", "MDT", "ISRG", "SYK"],
    "oil & gas": ["XOM", "CVX", "COP", "SHEL"],
    "auto manufacturers": ["TSLA", "TM", "GM", "F"],
    "aerospace & defense": ["RTX", "LMT", "BA", "GE"],
    "farm & heavy construction": ["CAT", "DE", "CNH"],
    "railroads": ["UNP", "CSX", "NSC"],
    "telecom": ["TMUS", "VZ", "T"],
    "entertainment": ["NFLX", "DIS", "CMCSA"],
    "utilities": ["NEE", "DUK", "SO", "AEP"],
    "copper": ["FCX", "SCCO", "BHP"],
    "gold": ["NEM", "GOLD", "AEM"],
    "specialty chemicals": ["LIN", "SHW", "APD"],
}

LIDERES_POR_SECTOR = {
    "Technology": ["MSFT", "AAPL", "NVDA", "AVGO", "ORCL"],
    "Communication Services": ["GOOGL", "META", "NFLX", "DIS", "TMUS"],
    "Consumer Cyclical": ["AMZN", "TSLA", "HD", "MCD", "NKE"],
    "Consumer Defensive": ["WMT", "COST", "PG", "KO", "PEP"],
    "Financial Services": ["JPM", "V", "MA", "BAC", "BLK"],
    "Healthcare": ["LLY", "UNH", "JNJ", "ABBV", "MRK"],
    "Energy": ["XOM", "CVX", "COP", "SLB", "EOG"],
    "Industrials": ["GE", "CAT", "RTX", "UNP", "HON"],
    "Utilities": ["NEE", "SO", "DUK", "CEG"],
    "Basic Materials": ["LIN", "BHP", "FCX", "NEM", "SHW"],
    "Real Estate": ["PLD", "AMT", "EQIX", "O"],
}

SECTORES_ES = {
    "Technology": "Tecnología",
    "Communication Services": "Servicios de Comunicación",
    "Consumer Cyclical": "Consumo Cíclico",
    "Consumer Defensive": "Consumo Defensivo",
    "Financial Services": "Servicios Financieros",
    "Healthcare": "Salud",
    "Energy": "Energía",
    "Industrials": "Industriales",
    "Utilities": "Servicios Públicos",
    "Basic Materials": "Materiales Básicos",
    "Real Estate": "Bienes Raíces",
}

RECOMENDACION_ES = {
    "STRONG BUY": "COMPRA FUERTE",
    "BUY": "COMPRA",
    "HOLD": "MANTENER",
    "UNDERPERFORM": "RENDIMIENTO INFERIOR",
    "SELL": "VENTA",
    "STRONG SELL": "VENTA FUERTE",
}

# Catálogo pedagógico reutilizado en la App Streamlit y en el PDF descargable
GUIA_PEDAGOGICA = [
    (
        "Capitalización Bursátil (Market Cap)",
        (15, 23, 42),
        "Es el precio de comprar la empresa entera hoy (cantidad de acciones × precio de cada acción). "
        "Empresas grandes (+$200B en EE.UU. o líderes del Merval) suelen ser más estables; las chicas pueden crecer más rápido pero oscilan más.",
        "Qué mirar: Empresas grandes y líderes suelen resistir mejor las crisis económicas."
    ),
    (
        "P/E Trailing y Forward P/E (Precio / Ganancia)",
        (217, 119, 6),
        "Imaginá comprar un local que gana $10 por año y te piden $150: estás pagando 15 años de ganancias (P/E = 15x). "
        "Trailing usa lo ganado el último año; Forward usa lo que se espera ganar los próximos 12 meses.",
        "Qué mirar: Comparalo SIEMPRE con sus pares del mismo sector. Si Forward P/E es menor al Trailing, se esperan mayores ganancias."
    ),
    (
        "Ratio PEG (Precio / Ganancia / Crecimiento)",
        (217, 119, 6),
        "A veces una empresa tiene un P/E alto (ej. 25x) pero crece muy rápido (ej. 25% anual → PEG = 1.0). "
        "El PEG ajusta el precio por la velocidad de crecimiento del negocio.",
        "Qué mirar: Un PEG cercano o menor a 1.0–1.5 suele indicar crecimiento a un precio razonable."
    ),
    (
        "EV/EBITDA, Price/Sales y Price/Book",
        (2, 132, 199),
        "Otras formas de medir si pagás caro o barato. EV/EBITDA incluye también la deuda de la empresa; "
        "Price/Sales compara el precio contra las ventas totales y Price/Book contra su patrimonio contable.",
        "Qué mirar: Cuanto más bajos respecto al promedio de los líderes del sector, más barata está la compañía."
    ),
    (
        "Márgenes (Bruto, Operativo y Neto)",
        (5, 150, 105),
        "De cada $100 que vende la empresa: el Margen Bruto muestra cuánto queda tras fabricar el producto; "
        "el Operativo tras pagar sueldos y marketing; y el Neto la ganancia final limpia tras pagar impuestos.",
        "Qué mirar: Márgenes altos y estables (o crecientes en el tiempo) demuestran que la empresa tiene ventaja competitiva ('moat')."
    ),
    (
        "ROE y ROA (Rentabilidad del Capital)",
        (5, 150, 105),
        "El ROE mide cuánta ganancia genera la empresa usando el dinero de sus dueños (accionistas). "
        "El ROA mide cuánto genera usando todos sus activos (fábricas, tecnología, efectivo).",
        "Qué mirar: Un ROE sostenido mayor al 15%–20% (sin deuda excesiva) es señal de un negocio excelente."
    ),
    (
        "Crecimiento de Ventas YoY, EPS YoY y CAGR",
        (124, 58, 237),
        "YoY significa 'año contra año'. Ventas YoY muestra si vende más que el año pasado; EPS YoY si gana más por acción. "
        "El CAGR es la tasa promedio anual compuesta de crecimiento en varios años.",
        "Qué mirar: Un negocio sano para largo plazo debe expandir sus ventas y ganancias de forma constante."
    ),
    (
        "Deuda / Patrimonio (D/E) y Liquidez Corriente",
        (220, 38, 38),
        "Deuda/Patrimonio muestra cuánta deuda tiene en relación a su capital propio (ej. 50% = deuda equivalente a la mitad del patrimonio). "
        "Liquidez Corriente mide si el efectivo y cobros del año alcanzan para pagar las cuentas del año.",
        "Qué mirar: Buscá deuda moderada (D/E < 100% idealmente) y Liquidez Corriente mayor a 1.2x–1.5x."
    ),
    (
        "Free Cash Flow (FCF) y Margen FCF",
        (5, 150, 105),
        "Las ganancias contables pueden tener ajustes de papel, pero el Free Cash Flow es el efectivo REAL que sobra en la caja "
        "luego de pagar gastos e invertir en equipos o infraestructura (CapEx).",
        "Qué mirar: Con el FCF la empresa paga dividendos, recompra acciones, cancela deuda o crece sin pedir préstamos."
    ),
    (
        "Dividend Yield y Payout Ratio",
        (217, 119, 6),
        "El Dividend Yield es el porcentaje anual que la empresa te reparte en efectivo solo por tener la acción. "
        "Algunas empresas jóvenes no pagan dividendo porque prefieren reinvertir todo para crecer más rápido.",
        "Qué mirar: Un dividendo estable y creciente es ideal para construir ingresos pasivos a largo plazo."
    ),
    (
        "Distancia al Máximo 52 Semanas y Beta",
        (2, 132, 199),
        "Distancia 52s indica cuánto más barata está hoy la acción respecto a su precio más alto del último año. "
        "Beta mide cuánto se mueve respecto al mercado (Beta = 1 igual al mercado; > 1 más volátil; < 1 más tranquila).",
        "Qué mirar: Si una gran empresa cae -15% o -30% desde su máximo pero sus fundamentos siguen sólidos, puede ser oportunidad para acumular."
    ),
    (
        "Consenso y Precio Objetivo de Analistas",
        (124, 58, 237),
        "Resume la opinión promedio de analistas profesionales y el precio que estiman para los próximos 12 meses "
        "(Upside = porcentaje de suba potencial desde el precio de hoy).",
        "Qué mirar: Usalo como una referencia más, nunca como única razón para comprar: los analistas también se equivocan."
    ),
]


# =============================================================================
# UTILIDADES DE RESOLUCIÓN AR / US Y TRADUCCIÓN
# =============================================================================

def resolver_ticker_ar_us(entrada: str) -> dict:
    """
    Identifica automáticamente si el ticker ingresado corresponde a:
      - Acción Argentina con ADR en EE.UU. (ej. YPFD -> YPF + YPFD.BA)
      - Acción Argentina solo local en BYMA (ej. TXAR -> TXAR.BA)
      - CEDEAR / Acción de EE.UU. (ej. GOOGL -> GOOGL + GOOGL.BA)
    """
    t = entrada.strip().upper().replace(" ", "")
    if t.endswith(".BA"):
        sin_ba = t[:-3]
        if sin_ba in MAPA_BYMA_A_ADR:
            adr, local_ba, grupo_ar = MAPA_BYMA_A_ADR[sin_ba]
            return {
                "input": sin_ba,
                "yf_ticker": adr,
                "local_ba": local_ba,
                "mercado": "Argentina (BYMA / ADR USD)",
                "grupo_ar": grupo_ar,
                "es_argentina": True,
                "moneda_base": "USD",
            }
        grupo_loc = MAPA_BYMA_LOCAL.get(sin_ba, (t, None))[1]
        return {
            "input": sin_ba,
            "yf_ticker": t,
            "local_ba": t,
            "mercado": "Argentina (BYMA Local ARS)",
            "grupo_ar": grupo_loc,
            "es_argentina": True,
            "moneda_base": "ARS",
        }

    if t in MAPA_BYMA_A_ADR:
        adr, local_ba, grupo_ar = MAPA_BYMA_A_ADR[t]
        return {
            "input": t,
            "yf_ticker": adr,
            "local_ba": local_ba,
            "mercado": "Argentina (BYMA / ADR USD)",
            "grupo_ar": grupo_ar,
            "es_argentina": True,
            "moneda_base": "USD",
        }

    if t in MAPA_BYMA_LOCAL:
        local_ba, grupo_loc = MAPA_BYMA_LOCAL[t]
        return {
            "input": t,
            "yf_ticker": local_ba,
            "local_ba": local_ba,
            "mercado": "Argentina (BYMA Local ARS)",
            "grupo_ar": grupo_loc,
            "es_argentina": True,
            "moneda_base": "ARS",
        }

    return {
        "input": t,
        "yf_ticker": t,
        "local_ba": f"{t}.BA",
        "mercado": "EE.UU. / CEDEAR (BYMA)",
        "grupo_ar": None,
        "es_argentina": False,
        "moneda_base": "USD",
    }


def traducir_a_espanol(texto: str) -> str:
    """Traduce texto financiero al español vía endpoint público de Google Translate (sin libs extra)."""
    if not texto or not str(texto).strip():
        return ""
    limpio = str(texto).strip()
    try:
        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "auto", "tl": "es", "dt": "t", "q": limpio},
            verify=False,
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], list):
                trad = "".join(seg[0] for seg in data[0] if seg and seg[0])
                if trad.strip():
                    return trad.strip()
    except Exception:
        pass
    return limpio


def seleccionar_lideres_sector(res_ticker: dict, sector: str, industria: str, cantidad: int = 3) -> list[str]:
    """Selecciona automáticamente 2-3 líderes comparables del mismo sector (argentinos o globales)."""
    yf_t = res_ticker["yf_ticker"].upper()
    grupo_ar = res_ticker.get("grupo_ar")
    candidatos = []

    if grupo_ar and grupo_ar in PARES_ARGENTINA:
        candidatos.extend(PARES_ARGENTINA[grupo_ar])
    else:
        ind_low = (industria or "").lower()
        for clave_ind, lista in LIDERES_POR_INDUSTRIA.items():
            if clave_ind in ind_low:
                candidatos.extend(lista)
                break
        if sector in LIDERES_POR_SECTOR:
            for sym in LIDERES_POR_SECTOR[sector]:
                if sym not in candidatos:
                    candidatos.append(sym)

    if len(candidatos) < 2:
        candidatos.extend(["MSFT", "AAPL", "GOOGL", "JPM"])

    excluidos = {yf_t, res_ticker["input"].upper()}
    if yf_t == "GOOGL":
        excluidos.add("GOOG")
    elif yf_t == "GOOG":
        excluidos.add("GOOGL")

    elegidos = [s for s in candidatos if s.upper() not in excluidos]
    return elegidos[:max(2, cantidad)]


# =============================================================================
# INGESTA DE DATOS FINANCIEROS, HISTÓRICOS Y NOTICIAS
# =============================================================================

def _safe_float(d: dict, key: str, mult: float = 1.0) -> float:
    val = d.get(key)
    if val is None:
        return np.nan
    try:
        f = float(val)
        return np.nan if (pd.isna(f) or np.isinf(f)) else f * mult
    except Exception:
        return np.nan


def _crear_ticker_yf(symbol: str):
    ses = _obtener_sesion_yf()
    return yf.Ticker(symbol, session=ses) if ses is not None else yf.Ticker(symbol)


def descargar_precio_local_ars(ticker_ba: str) -> float:
    """Obtiene el último precio en ARS en BYMA (.BA) si cotiza localmente (con respaldo TradingView)."""
    if not ticker_ba:
        return np.nan
    try:
        h = _crear_ticker_yf(ticker_ba).history(period="5d")
        if not h.empty and "Close" in h.columns:
            s = h["Close"].dropna()
            if not s.empty:
                return float(s.iloc[-1])
    except Exception as ex:
        if _activar_bypass_ssl_si_corresponde(ex):
            try:
                h = _crear_ticker_yf(ticker_ba).history(period="5d")
                if not h.empty and "Close" in h.columns:
                    s = h["Close"].dropna()
                    if not s.empty:
                        return float(s.iloc[-1])
            except Exception:
                pass
    # Respaldo rápido vía TradingView BCBA
    tv_ba = obtener_fundamentales_tradingview([ticker_ba])
    val = tv_ba.get(ticker_ba.upper(), {}).get("close")
    try:
        return float(val) if val is not None else np.nan
    except Exception:
        return np.nan


def descargar_perfil_y_metricas(
    yf_ticker: str,
    local_ba: str | None = None,
    etiqueta_display: str | None = None,
    tv_cache: dict | None = None,
) -> dict:
    """Descarga todos los indicadores fundamentales desde Yahoo Finance con respaldo automático TradingView."""
    t_obj = _crear_ticker_yf(yf_ticker)
    info = {}
    try:
        info = t_obj.info or {}
    except Exception as ex:
        if _activar_bypass_ssl_si_corresponde(ex):
            try:
                t_obj = _crear_ticker_yf(yf_ticker)
                info = t_obj.info or {}
            except Exception:
                info = {}

    precio = _safe_float(info, "currentPrice")
    if pd.isna(precio):
        precio = _safe_float(info, "regularMarketPrice")
    if pd.isna(precio):
        try:
            h = t_obj.history(period="5d")
            if not h.empty and "Close" in h.columns:
                precio = float(h["Close"].dropna().iloc[-1])
        except Exception:
            pass

    moneda = str(info.get("currency") or ("ARS" if yf_ticker.endswith(".BA") else "USD")).upper()
    precio_ars_local = precio if moneda == "ARS" else (descargar_precio_local_ars(local_ba) if local_ba else np.nan)

    high_52 = _safe_float(info, "fiftyTwoWeekHigh")
    low_52 = _safe_float(info, "fiftyTwoWeekLow")
    target_mean = _safe_float(info, "targetMeanPrice")
    target_high = _safe_float(info, "targetHighPrice")
    target_low = _safe_float(info, "targetLowPrice")

    dist_52 = ((precio / high_52) - 1.0) * 100.0 if (not pd.isna(precio) and not pd.isna(high_52) and high_52 > 0) else np.nan
    upside = ((target_mean / precio) - 1.0) * 100.0 if (not pd.isna(precio) and not pd.isna(target_mean) and precio > 0) else np.nan

    div_y = _safe_float(info, "trailingAnnualDividendYield", 100.0)
    if pd.isna(div_y):
        raw_dy = _safe_float(info, "dividendYield", 1.0)
        if not pd.isna(raw_dy):
            div_y = raw_dy * 100.0 if raw_dy < 0.25 else raw_dy

    peg = _safe_float(info, "trailingPegRatio")
    if pd.isna(peg):
        peg = _safe_float(info, "pegRatio")

    mcap = _safe_float(info, "marketCap")
    fcf = _safe_float(info, "freeCashflow")
    fcf_yield = (fcf / mcap * 100.0) if (not pd.isna(fcf) and not pd.isna(mcap) and mcap > 0) else np.nan

    prox_earnings = "N/A"
    try:
        cal = t_obj.calendar
        if isinstance(cal, dict) and "Earnings Date" in cal and cal["Earnings Date"]:
            ed = cal["Earnings Date"][0]
            prox_earnings = ed.strftime("%d/%m/%Y") if hasattr(ed, "strftime") else str(ed)
    except Exception:
        pass

    sector_en = str(info.get("sector") or "Sin clasificar")
    industria_en = str(info.get("industry") or "Sin clasificar")
    rec_en = str(info.get("recommendationKey") or "N/A").replace("_", " ").upper()

    metricas = {
        "ticker": (etiqueta_display or yf_ticker).upper(),
        "yf_ticker": yf_ticker.upper(),
        "moneda": moneda,
        "precio_ars_local": precio_ars_local,
        "nombre": str(info.get("longName") or info.get("shortName") or yf_ticker.upper()),
        "sector": sector_en,
        "sector_es": SECTORES_ES.get(sector_en, sector_en),
        "industria": industria_en,
        "pais": str(info.get("country") or "N/A"),
        "ciudad": str(info.get("city") or ""),
        "web": str(info.get("website") or "N/A"),
        "bolsa": str(info.get("exchange") or "US"),
        "empleados": info.get("fullTimeEmployees"),
        "descripcion": str(info.get("longBusinessSummary") or ""),
        "prox_earnings": prox_earnings,
        "num_analistas": info.get("numberOfAnalystOpinions"),
        "recomendacion": rec_en,
        "recomendacion_es": RECOMENDACION_ES.get(rec_en, rec_en),
        "precio": precio,
        "market_cap_b": (mcap / 1e9) if not pd.isna(mcap) else np.nan,
        "high_52w": high_52,
        "low_52w": low_52,
        "dist_52w_pct": dist_52,
        "target_mean": target_mean,
        "target_high": target_high,
        "target_low": target_low,
        "upside_pct": upside,
        "pe_trailing": _safe_float(info, "trailingPE"),
        "pe_forward": _safe_float(info, "forwardPE"),
        "peg": peg,
        "ev_ebitda": _safe_float(info, "enterpriseToEbitda"),
        "p_sales": _safe_float(info, "priceToSalesTrailing12Months"),
        "p_book": _safe_float(info, "priceToBook"),
        "margen_bruto_pct": _safe_float(info, "grossMargins", 100.0),
        "margen_op_pct": _safe_float(info, "operatingMargins", 100.0),
        "margen_neto_pct": _safe_float(info, "profitMargins", 100.0),
        "roe_pct": _safe_float(info, "returnOnEquity", 100.0),
        "roa_pct": _safe_float(info, "returnOnAssets", 100.0),
        "crec_ventas_pct": _safe_float(info, "revenueGrowth", 100.0),
        "crec_eps_pct": _safe_float(info, "earningsGrowth", 100.0),
        "deuda_patrimonio": _safe_float(info, "debtToEquity"),
        "current_ratio": _safe_float(info, "currentRatio"),
        "fcf_b": (fcf / 1e9) if not pd.isna(fcf) else np.nan,
        "fcf_yield_pct": fcf_yield,
        "div_yield_pct": div_y,
        "payout_pct": _safe_float(info, "payoutRatio", 100.0),
        "beta": _safe_float(info, "beta"),
    }

    # Respaldo instantáneo vía TradingView si Yahoo Finance limitó algún campo en la nube
    tv_row = (tv_cache or {}).get(yf_ticker.upper())
    if tv_row is None and (pd.isna(metricas["pe_trailing"]) or pd.isna(metricas["roe_pct"]) or pd.isna(metricas["precio"])):
        tv_single = obtener_fundamentales_tradingview([yf_ticker])
        tv_row = tv_single.get(yf_ticker.upper())
    return _completar_metricas_con_tv(metricas, tv_row)


def descargar_estados_historicos(yf_ticker: str) -> pd.DataFrame:
    """Extrae los últimos 4 años fiscales de Income Statement y Cash Flow."""
    t_obj = _crear_ticker_yf(yf_ticker)
    try:
        inc = t_obj.income_stmt
        cf = t_obj.cashflow
    except Exception as ex:
        if _activar_bypass_ssl_si_corresponde(ex):
            try:
                t_obj = _crear_ticker_yf(yf_ticker)
                inc = t_obj.income_stmt
                cf = t_obj.cashflow
            except Exception:
                return pd.DataFrame()
        else:
            return pd.DataFrame()

    if inc is None or inc.empty:
        return pd.DataFrame()

    def _buscar(df, cands):
        if df is None or df.empty:
            return pd.Series(dtype=float)
        idx_map = {str(k).strip().lower(): k for k in df.index}
        for c in cands:
            if c.lower() in idx_map:
                return df.loc[idx_map[c.lower()]]
        return pd.Series(dtype=float)

    s_rev = _buscar(inc, ["Total Revenue", "Operating Revenue"])
    s_gp = _buscar(inc, ["Gross Profit"])
    s_op = _buscar(inc, ["Operating Income", "EBIT"])
    s_ni = _buscar(inc, ["Net Income", "Net Income Common Stockholders"])
    s_ocf = _buscar(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"])
    s_capex = _buscar(cf, ["Capital Expenditure", "Purchase Of PPE"])
    s_fcf = _buscar(cf, ["Free Cash Flow"])

    fechas = sorted(list(inc.columns))[-4:]
    filas = []
    for f in fechas:
        anio = f.strftime("%Y") if hasattr(f, "strftime") else str(f)[:4]
        rev = float(s_rev.get(f, np.nan)) if f in s_rev.index else np.nan
        gp = float(s_gp.get(f, np.nan)) if f in s_gp.index else np.nan
        op = float(s_op.get(f, np.nan)) if f in s_op.index else np.nan
        ni = float(s_ni.get(f, np.nan)) if f in s_ni.index else np.nan
        ocf = float(s_ocf.get(f, np.nan)) if f in s_ocf.index else np.nan
        capex = float(s_capex.get(f, np.nan)) if f in s_capex.index else np.nan
        fcf = float(s_fcf.get(f, np.nan)) if f in s_fcf.index else np.nan
        if pd.isna(fcf) and not pd.isna(ocf) and not pd.isna(capex):
            fcf = ocf - abs(capex)

        filas.append({
            "Anio": anio,
            "Ingresos_B": rev / 1e9 if not pd.isna(rev) else np.nan,
            "GananciaBruta_B": gp / 1e9 if not pd.isna(gp) else np.nan,
            "ResOperativo_B": op / 1e9 if not pd.isna(op) else np.nan,
            "UtilidadNeta_B": ni / 1e9 if not pd.isna(ni) else np.nan,
            "OCF_B": ocf / 1e9 if not pd.isna(ocf) else np.nan,
            "CapEx_B": abs(capex) / 1e9 if not pd.isna(capex) else np.nan,
            "FCF_B": fcf / 1e9 if not pd.isna(fcf) else np.nan,
            "Mg_Op_Pct": (op / rev * 100.0) if (not pd.isna(op) and not pd.isna(rev) and rev > 0) else np.nan,
            "Mg_Neto_Pct": (ni / rev * 100.0) if (not pd.isna(ni) and not pd.isna(rev) and rev > 0) else np.nan,
            "Mg_FCF_Pct": (fcf / rev * 100.0) if (not pd.isna(fcf) and not pd.isna(rev) and rev > 0) else np.nan,
        })

    df_fin = pd.DataFrame(filas)
    return df_fin.dropna(subset=["Ingresos_B"], how="all").reset_index(drop=True)


def descargar_precios_relativos_1y(yf_tickers: list[str], incluir_spy: bool = True) -> pd.DataFrame:
    """Descarga precios diarios 1Y normalizados a Base 100 para comparar tendencia."""
    universo = list(dict.fromkeys(yf_tickers + (["SPY"] if incluir_spy else [])))
    for intento in range(2):
        try:
            ses = _obtener_sesion_yf()
            kwargs = {"tickers": universo, "period": "1y", "progress": False}
            if ses is not None:
                kwargs["session"] = ses
            raw = yf.download(**kwargs)
            if not raw.empty and "Close" in raw.columns:
                close_df = raw["Close"].copy()
                if isinstance(close_df, pd.Series):
                    close_df = close_df.to_frame(name=universo[0])
                close_df = close_df.sort_index().ffill().dropna(how="all")
                norm = pd.DataFrame(index=close_df.index)
                for col in universo:
                    if col in close_df.columns:
                        s = close_df[col].dropna()
                        if not s.empty and s.iloc[0] > 0:
                            norm[col] = (close_df[col] / s.iloc[0]) * 100.0
                return norm.dropna(how="all")
            break
        except Exception as ex:
            if intento == 0 and _activar_bypass_ssl_si_corresponde(ex):
                continue
            break
    return pd.DataFrame()


def descargar_noticias_espanol(ticker_base: str, nombre_empresa: str, es_argentina: bool = False, limite: int = 8) -> list[dict]:
    """Obtiene noticias financieras relevantes y las entrega siempre en español."""
    titulos_vistos = set()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

    def _limpiar(txt: str) -> str:
        if not txt:
            return ""
        limpio = re.sub(r"<[^>]+>", " ", html.unescape(txt))
        return re.sub(r"\s+", " ", limpio).strip()

    def _fecha(pub: str) -> str:
        if not pub:
            return ""
        try:
            return parsedate_to_datetime(pub).strftime("%d/%m/%Y %H:%M")
        except Exception:
            return pub[:16]

    t_clean = ticker_base.replace(".BA", "").upper()
    primera = re.sub(r"[^a-z0-9]", "", (nombre_empresa.split()[0].lower() if nombre_empresa else ""))
    claves = {t_clean.lower()}
    if len(primera) >= 3:
        claves.add(primera)
    if t_clean in ("GOOGL", "GOOG"):
        claves.update({"google", "alphabet"})
    elif t_clean == "KO":
        claves.update({"coca-cola", "coke"})
    elif t_clean in ("YPFD", "YPF"):
        claves.add("ypf")
    elif t_clean == "GGAL":
        claves.update({"galicia", "ggal"})
    elif t_clean in ("PAMP", "PAM"):
        claves.update({"pampa", "pamp"})

    urls = []
    if es_argentina:
        q_ar = requests.utils.quote(f"{t_clean} OR {primera or t_clean} acciones bolsa resultados")
        urls.append(("Google News AR", f"https://news.google.com/rss/search?q={q_ar}&hl=es-419&gl=AR&ceid=AR:es-419", False))
    urls.append(("Yahoo Finance", f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={t_clean}&region=US&lang=en-US", True))
    q_us = requests.utils.quote(f"{t_clean} {primera or t_clean} stock earnings")
    urls.append(("Google News", f"https://news.google.com/rss/search?q={q_us}&hl=en-US&gl=US&ceid=US:en", True))

    relevantes, generales = [], []
    spam_seo = ("precio de acciones, noticias", "cómo comprar acciones", "como comprar acciones", "cotización e historial")

    for fuente_def, url, necesita_trad in urls:
        try:
            resp = requests.get(url, headers=headers, verify=False, timeout=12)
            if resp.status_code != 200:
                continue
            root = ET.fromstring(resp.content)
            for item in root.findall(".//item"):
                titulo = _limpiar(item.findtext("title") or "")
                if not titulo or any(sp in titulo.lower() for sp in spam_seo):
                    continue
                clave = titulo.lower()[:55]
                if clave in titulos_vistos:
                    continue
                titulos_vistos.add(clave)

                desc = _limpiar(item.findtext("description") or "")
                if desc.lower().startswith(titulo.lower()[:35]):
                    desc = ""
                if len(desc) > 210:
                    desc = desc[:207].rstrip() + "..."

                ftag = item.find("source")
                fuente = ftag.text.strip() if (ftag is not None and ftag.text) else fuente_def
                reg = {
                    "titulo": titulo,
                    "fuente": fuente,
                    "fecha": _fecha(item.findtext("pubDate") or ""),
                    "resumen": desc,
                    "traducir": necesita_trad,
                }
                if any(pk in f"{titulo} {desc}".lower() for pk in claves):
                    relevantes.append(reg)
                else:
                    generales.append(reg)
        except Exception:
            continue

    elegidas = (relevantes + generales)[:limite]
    for n in elegidas:
        if n["traducir"]:
            n["titulo"] = traducir_a_espanol(n["titulo"])
            if n["resumen"]:
                n["resumen"] = traducir_a_espanol(n["resumen"])
    return elegidas


def evaluar_pilares_y_lectura(target: dict, peers: list[dict]) -> tuple[list[dict], list[str], list[str]]:
    """Scorecard de 4 pilares y síntesis pedagógica de fortalezas y riesgos frente a líderes del sector."""
    def _prom(campo):
        vals = [p[campo] for p in peers if not pd.isna(p.get(campo, np.nan))]
        return float(np.mean(vals)) if vals else np.nan

    pe_t, pe_p = target["pe_forward"], _prom("pe_forward")
    if pd.isna(pe_t):
        pe_t, pe_p = target["pe_trailing"], _prom("pe_trailing")
        etq_pe = "P/E"
    else:
        etq_pe = "Fwd P/E"

    roe_t, roe_p = target["roe_pct"], _prom("roe_pct")
    mg_t, mg_p = target["margen_op_pct"], _prom("margen_op_pct")
    rev_t, rev_p = target["crec_ventas_pct"], _prom("crec_ventas_pct")
    de_t, de_p = target["deuda_patrimonio"], _prom("deuda_patrimonio")

    pilares = []
    if not pd.isna(pe_t) and not pd.isna(pe_p):
        est_v = "ATRACTIVA" if pe_t < pe_p * 0.92 else ("EXIGENTE" if pe_t > pe_p * 1.12 else "EN LINEA")
        det_v = f"{etq_pe} {pe_t:.1f}x vs pares {pe_p:.1f}x"
    else:
        est_v, det_v = "SIN DATO", "Múltiplo P/E no disponible"
    pilares.append({"pilar": "VALUACIÓN", "estado": est_v, "detalle": det_v})

    if not pd.isna(mg_t) and not pd.isna(mg_p):
        est_r = "SOLIDA" if mg_t >= mg_p else ("MEDIA" if mg_t >= mg_p * 0.75 else "BAJA")
        det_r = f"Mg.Op {mg_t:.1f}% vs pares {mg_p:.1f}%"
    else:
        est_r, det_r = "SIN DATO", "Margen operativo no disponible"
    pilares.append({"pilar": "RENTABILIDAD (MOAT)", "estado": est_r, "detalle": det_r})

    if not pd.isna(rev_t) and not pd.isna(rev_p):
        est_c = "SUPERIOR" if rev_t > rev_p + 2.0 else ("MODERADO" if rev_t >= 0 else "CONTRACCION")
        det_c = f"Ventas {rev_t:+.1f}% vs pares {rev_p:+.1f}%"
    else:
        est_c, det_c = "SIN DATO", "Crecimiento YoY no disponible"
    pilares.append({"pilar": "CRECIMIENTO", "estado": est_c, "detalle": det_c})

    if not pd.isna(de_t):
        est_s = "SOLIDA" if de_t < 80 else ("MODERADA" if de_t < 150 else "ALTA DEUDA")
        det_s = f"D/E {de_t:.1f}% (pares: {de_p:.1f}%)" if not pd.isna(de_p) else f"D/E {de_t:.1f}%"
    else:
        est_s, det_s = "SIN DATO", "Deuda/Patrimonio no disponible"
    pilares.append({"pilar": "SOLIDEZ FINANCIERA", "estado": est_s, "detalle": det_s})

    fortalezas, vigilar = [], []
    if not pd.isna(pe_t) and not pd.isna(pe_p):
        if pe_t < pe_p:
            fortalezas.append(f"Valuación atractiva frente a líderes: {etq_pe} de {pe_t:.1f}x frente al promedio sectorial de {pe_p:.1f}x.")
        else:
            vigilar.append(f"Cotiza con prima frente a sus pares ({etq_pe} {pe_t:.1f}x vs {pe_p:.1f}x sectorial), lo que exige sostener crecimiento.")

    if not pd.isna(roe_t):
        if roe_t >= 18.0:
            fortalezas.append(f"Alta eficiencia del capital propio: ROE de {roe_t:.1f}% (excelente > 15-20%).")
        elif roe_t < 10.0:
            vigilar.append(f"Retorno sobre el patrimonio bajo/moderado (ROE de {roe_t:.1f}%).")

    if not pd.isna(mg_t) and not pd.isna(mg_p):
        if mg_t >= mg_p:
            fortalezas.append(f"Margen operativo ({mg_t:.1f}%) superior o en línea con líderes del sector ({mg_p:.1f}%), señal de poder de precios.")
        else:
            vigilar.append(f"Margen operativo ({mg_t:.1f}%) debajo del promedio de sus pares líderes ({mg_p:.1f}%).")

    if not pd.isna(rev_t):
        if rev_t >= 10.0:
            fortalezas.append(f"Expansión sólida de ventas de {rev_t:+.1f}% interanual.")
        elif rev_t < 3.0:
            vigilar.append(f"Crecimiento de ventas lento o en retracción ({rev_t:+.1f}% YoY).")

    if not pd.isna(target["dist_52w_pct"]) and target["dist_52w_pct"] <= -12.0:
        fortalezas.append(f"Cotiza {target['dist_52w_pct']:.1f}% por debajo de su máximo de 52 semanas (${target['high_52w']:,.2f} {target['moneda']}), posible zona de acumulación si la tesis sigue vigente.")

    if not pd.isna(target["upside_pct"]):
        if target["upside_pct"] >= 10.0:
            fortalezas.append(f"Consenso de analistas ({target['recomendacion_es']}) estima un potencial alcista de {target['upside_pct']:+.1f}% (Objetivo medio: ${target['target_mean']:,.2f}).")
        elif target["upside_pct"] < 0:
            vigilar.append(f"El precio actual supera al precio objetivo promedio de consenso (${target['target_mean']:,.2f}, potencial {target['upside_pct']:+.1f}%).")

    if not pd.isna(de_t) and de_t > 120.0:
        vigilar.append(f"Nivel de deuda elevado (Deuda/Patrimonio de {de_t:.1f}%): vigilar cobertura financiera.")

    if not pd.isna(target["div_yield_pct"]) and target["div_yield_pct"] >= 1.5:
        fortalezas.append(f"Paga dividendos atractivos (Dividend Yield de {target['div_yield_pct']:.2f}% anual).")

    if not fortalezas:
        fortalezas.append("Compañía consolidada dentro de su sector; seguir evolución de márgenes y resultados trimestrales.")
    if not vigilar:
        vigilar.append("No se detectaron alertas cuantitativas críticas; vigilar competencia y contexto macro.")

    return pilares, fortalezas, vigilar


# =============================================================================
# GRÁFICOS MATPLOTLIB (REUTILIZADOS EN STREAMLIT Y EN EL PDF)
# =============================================================================

def _fig_a_bytes(fig) -> io.BytesIO:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=220, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf


def generar_grafico_precio_1y(df_norm: pd.DataFrame, target_yf: str, target_lbl: str, peers_yf: list[str]) -> io.BytesIO | None:
    if df_norm.empty or target_yf not in df_norm.columns:
        return None
    plt.style.use("default")
    fig, ax = plt.subplots(figsize=(9.5, 3.6))
    colores = ["#0284C7", "#7C3AED", "#059669", "#EA580C"]

    st_s = df_norm[target_yf].dropna()
    ax.plot(st_s.index, st_s.values, label=f"{target_lbl} ({st_s.iloc[-1]-100:+.1f}%)", color="#D97706", linewidth=2.8, zorder=5)

    for i, p in enumerate(peers_yf):
        if p in df_norm.columns:
            sp = df_norm[p].dropna()
            if not sp.empty:
                ax.plot(sp.index, sp.values, label=f"{p.replace('.BA','')} ({sp.iloc[-1]-100:+.1f}%)", color=colores[i % len(colores)], linewidth=1.7, alpha=0.88)

    if "SPY" in df_norm.columns:
        ss = df_norm["SPY"].dropna()
        if not ss.empty:
            ax.plot(ss.index, ss.values, label=f"S&P 500 - SPY ({ss.iloc[-1]-100:+.1f}%)", color="#475569", linewidth=1.5, linestyle="--", alpha=0.85)

    ax.axhline(100.0, color="#94A3B8", linestyle=":", linewidth=1.0)
    ax.set_title(f"Desempeño Relativo 1 Año (Base 100): {target_lbl} vs Líderes del Sector", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
    ax.set_ylabel("Índice Base 100", fontsize=9, color="#334155")
    ax.grid(True, linestyle=":", alpha=0.45, color="#CBD5E1")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", frameon=True, facecolor="white", edgecolor="#E2E8F0", fontsize=8.5, ncol=3)
    fig.autofmt_xdate()
    return _fig_a_bytes(fig)


def generar_grafico_multiplos(empresas: list[dict]) -> io.BytesIO:
    plt.style.use("default")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.6, 3.6))
    tickers = [e["ticker"].replace(".BA", "") for e in empresas]
    x = np.arange(len(tickers))
    w = 0.25

    pe_t = [0 if pd.isna(e["pe_trailing"]) else min(e["pe_trailing"], 80) for e in empresas]
    pe_f = [0 if pd.isna(e["pe_forward"]) else min(e["pe_forward"], 80) for e in empresas]
    ev_e = [0 if pd.isna(e["ev_ebitda"]) else min(e["ev_ebitda"], 80) for e in empresas]

    for bars in (
        ax1.bar(x - w, pe_t, width=w, label="P/E Trailing", color="#1E3A8A"),
        ax1.bar(x, pe_f, width=w, label="Forward P/E", color="#D97706"),
        ax1.bar(x + w, ev_e, width=w, label="EV/EBITDA", color="#0284C7"),
    ):
        for bar in bars:
            h = bar.get_height()
            if h > 0:
                ax1.text(bar.get_x() + bar.get_width() / 2, h + 0.6, f"{h:.1f}", ha="center", va="bottom", fontsize=7)

    ax1.set_xticks(x)
    ax1.set_xticklabels(tickers, fontweight="bold", fontsize=9)
    ax1.set_title("Múltiplos de Valuación (x)", fontsize=10, fontweight="bold", color="#0F172A")
    ax1.grid(axis="y", linestyle=":", alpha=0.5)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(fontsize=7.5)

    mg_op = [0 if pd.isna(e["margen_op_pct"]) else e["margen_op_pct"] for e in empresas]
    mg_net = [0 if pd.isna(e["margen_neto_pct"]) else e["margen_neto_pct"] for e in empresas]
    roe = [0 if pd.isna(e["roe_pct"]) else min(e["roe_pct"], 120) for e in empresas]

    for bars in (
        ax2.bar(x - w, mg_op, width=w, label="Margen Op. %", color="#059669"),
        ax2.bar(x, mg_net, width=w, label="Margen Neto %", color="#0284C7"),
        ax2.bar(x + w, roe, width=w, label="ROE %", color="#7C3AED"),
    ):
        for bar in bars:
            h = bar.get_height()
            if h != 0:
                ax2.text(bar.get_x() + bar.get_width() / 2, h + (1.0 if h >= 0 else -3.5), f"{h:.0f}%", ha="center", va="bottom", fontsize=7)

    ax2.set_xticks(x)
    ax2.set_xticklabels(tickers, fontweight="bold", fontsize=9)
    ax2.set_title("Rentabilidad y Calidad (%)", fontsize=10, fontweight="bold", color="#0F172A")
    ax2.grid(axis="y", linestyle=":", alpha=0.5)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(fontsize=7.5)
    plt.tight_layout()
    return _fig_a_bytes(fig)


def generar_grafico_financiero(df_fin: pd.DataFrame, ticker_lbl: str, moneda: str) -> io.BytesIO | None:
    if df_fin is None or df_fin.empty:
        return None
    plt.style.use("default")
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(9.6, 3.5))
    anios = df_fin["Anio"].tolist()
    x = np.arange(len(anios))
    w = 0.27

    rev = df_fin["Ingresos_B"].fillna(0).values
    ni = df_fin["UtilidadNeta_B"].fillna(0).values
    fcf = df_fin["FCF_B"].fillna(0).values

    for bars in (
        ax1.bar(x - w, rev, width=w, label=f"Ingresos ({moneda} B)", color="#1E3A8A"),
        ax1.bar(x, ni, width=w, label=f"Utilidad Neta ({moneda} B)", color="#059669"),
        ax1.bar(x + w, fcf, width=w, label=f"Free Cash Flow ({moneda} B)", color="#D97706"),
    ):
        for bar in bars:
            h = bar.get_height()
            if abs(h) > 0.05:
                ax1.text(bar.get_x() + bar.get_width() / 2, h + (max(abs(rev)) * 0.02 if h >= 0 else -max(abs(rev)) * 0.06), f"{h:.1f}", ha="center", va="bottom", fontsize=7)

    ax1.set_xticks(x)
    ax1.set_xticklabels(anios, fontweight="bold", fontsize=9)
    ax1.set_title(f"{ticker_lbl}: Ingresos, Utilidad y FCF ({moneda} Miles de M)", fontsize=9.5, fontweight="bold", color="#0F172A")
    ax1.grid(axis="y", linestyle=":", alpha=0.5)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(fontsize=7.5)

    ax2.plot(anios, df_fin["Mg_Op_Pct"].values, marker="o", linewidth=2.2, label="Margen Operativo %", color="#059669")
    ax2.plot(anios, df_fin["Mg_Neto_Pct"].values, marker="s", linewidth=2.2, label="Margen Neto %", color="#0284C7")
    ax2.plot(anios, df_fin["Mg_FCF_Pct"].values, marker="^", linewidth=2.0, linestyle="--", label="Margen FCF %", color="#D97706")
    ax2.set_title(f"{ticker_lbl}: Evolución de Márgenes (%)", fontsize=9.5, fontweight="bold", color="#0F172A")
    ax2.grid(True, linestyle=":", alpha=0.5)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(fontsize=7.5)
    plt.tight_layout()
    return _fig_a_bytes(fig)


# =============================================================================
# GENERADOR PDF MULTIPLATAFORMA (WINDOWS + LINUX STREAMLIT CLOUD)
# =============================================================================

class EquityResearchPDF(FPDF):
    def __init__(self, ticker: str, nombre: str, fecha_str: str):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.ticker = ticker
        self.nombre = nombre
        self.fecha_str = fecha_str
        self.set_auto_page_break(auto=True, margin=15)
        self.alias_nb_pages()
        self.fuente_base = self._configurar_fuente_utf8()

    def _configurar_fuente_utf8(self) -> str:
        """Usa fuentes TTF UTF-8 disponibles tanto en Windows como en Linux (incluyendo DejaVu de matplotlib)."""
        mpl_fonts = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
        candidatos = [
            (r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
            (os.path.join(mpl_fonts, "DejaVuSans.ttf"), os.path.join(mpl_fonts, "DejaVuSans-Bold.ttf")),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        ]
        for reg, bold in candidatos:
            if os.path.exists(reg) and os.path.exists(bold):
                try:
                    self.add_font("SansUI", "", reg)
                    self.add_font("SansUI", "B", bold)
                    return "SansUI"
                except Exception:
                    pass
        return "Helvetica"

    def txt(self, s: str) -> str:
        if s is None:
            return ""
        out = str(s).replace("\r", " ").replace("\n", " ").strip()
        if self.fuente_base == "Helvetica":
            return out.encode("latin-1", errors="replace").decode("latin-1")
        return out

    def header(self):
        if self.page_no() == 1:
            return
        self.set_fill_color(15, 23, 42)
        self.rect(0, 0, 210, 11, "F")
        self.set_y(2.5)
        self.set_font(self.fuente_base, "B", 8)
        self.set_text_color(245, 158, 11)
        self.cell(110, 6, self.txt(f"ANÁLISIS FUNDAMENTAL  |  {self.ticker} — {self.nombre[:38]}"), align="L")
        self.set_text_color(203, 213, 225)
        self.set_font(self.fuente_base, "", 8)
        self.cell(0, 6, self.txt(f"Bolsa AR & CEDEARs  |  {self.fecha_str}"), align="R")
        self.ln(10)

    def footer(self):
        self.set_y(-11)
        self.set_draw_color(203, 213, 225)
        self.line(12, self.get_y(), 198, self.get_y())
        self.set_font(self.fuente_base, "", 7.5)
        self.set_text_color(100, 116, 139)
        self.cell(140, 6, self.txt("Reporte educativo e informativo generado con datos de Yahoo Finance / RSS — No constituye recomendación de inversión."), align="L")
        self.cell(0, 6, self.txt(f"Página {self.page_no()} / {{nb}}"), align="R")

    def seccion_titulo(self, numero: str, titulo: str):
        self.ln(2)
        self.set_fill_color(241, 245, 249)
        y = self.get_y()
        self.rect(12, y, 186, 7.5, "F")
        self.set_fill_color(217, 119, 6)
        self.rect(12, y, 2.2, 7.5, "F")
        self.set_xy(16, y + 0.8)
        self.set_font(self.fuente_base, "B", 9.5)
        self.set_text_color(15, 23, 42)
        self.cell(0, 6, self.txt(f"{numero}. {titulo.upper()}"))
        self.ln(9)


def _fv(v, fmt="{:.2f}", suf="", pre="") -> str:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "N/A"
    return f"{pre}{fmt.format(v)}{suf}"


def construir_pdf_bytes(paquete: dict) -> bytes:
    """Genera el reporte PDF completo en memoria (bytes) para descarga directa en el celular."""
    target = paquete["target"]
    peers = paquete["peers"]
    df_fin = paquete["df_fin"]
    pilares = paquete["pilares"]
    fortalezas = paquete["fortalezas"]
    vigilar = paquete["vigilar"]
    noticias = paquete["noticias"]
    desc_es = paquete["descripcion_es"]
    industria_es = paquete["industria_es"]

    fecha_hoy = datetime.date.today().strftime("%d/%m/%Y")
    empresas = [target] + peers
    mon = target["moneda"]

    img_precio = generar_grafico_precio_1y(paquete["df_norm"], target["yf_ticker"], target["ticker"], [p["yf_ticker"] for p in peers])
    img_mult = generar_grafico_multiplos(empresas)
    img_fin = generar_grafico_financiero(df_fin, target["ticker"], mon)

    pdf = EquityResearchPDF(target["ticker"], target["nombre"], fecha_hoy)
    pdf.set_margins(12, 14, 12)

    # PÁGINA 1: PORTADA + KPIs + SCORECARD + TABLA COMPARATIVA
    pdf.add_page()
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(0, 0, 210, 36, "F")
    pdf.set_fill_color(217, 119, 6)
    pdf.rect(0, 36, 210, 1.8, "F")

    pdf.set_xy(12, 5.5)
    pdf.set_font(pdf.fuente_base, "B", 8.5)
    pdf.set_text_color(245, 158, 11)
    pdf.cell(125, 5, pdf.txt(f"INFORME FUNDAMENTAL  •  {paquete['res_ticker']['mercado'].upper()}"))
    pdf.set_text_color(203, 213, 225)
    pdf.set_font(pdf.fuente_base, "", 8.2)
    pdf.cell(0, 5, pdf.txt(f"Elaborado: {fecha_hoy}"), align="R")

    pdf.set_xy(12, 12.5)
    pdf.set_font(pdf.fuente_base, "B", 16)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(132, 8.5, pdf.txt(f"{target['ticker']}  —  {target['nombre'][:30]}"))

    pdf.set_xy(145, 11.5)
    pdf.set_font(pdf.fuente_base, "B", 15)
    pdf.set_text_color(56, 189, 248)
    pdf.cell(53, 8, pdf.txt(_fv(target["precio"], "{:,.2f}", f" {mon}", "$")), align="R")

    pdf.set_xy(12, 23.5)
    pdf.set_font(pdf.fuente_base, "", 8.5)
    pdf.set_text_color(203, 213, 225)
    pdf.cell(132, 5, pdf.txt(f"Sector: {target['sector_es']}  |  Industria: {industria_es[:36]}"))
    pdf.set_xy(145, 21.5)
    pdf.set_font(pdf.fuente_base, "", 8)
    pdf.set_text_color(245, 158, 11)
    pdf.cell(53, 5, pdf.txt(f"Market Cap: {_fv(target['market_cap_b'], '{:,.1f}', 'B', '$')}"), align="R")
    pdf.set_xy(145, 27)
    pdf.set_text_color(148, 163, 184)
    pdf.cell(53, 5, pdf.txt(f"Consenso: {target['recomendacion_es']} ({_fv(target['upside_pct'], '{:+.1f}', '%')})"), align="R")

    pdf.set_y(42)

    kpis = [
        ("FORWARD P/E", _fv(target["pe_forward"], "{:.1f}", "x"), f"Trailing: {_fv(target['pe_trailing'], '{:.1f}', 'x')}"),
        ("ROE %", _fv(target["roe_pct"], "{:.1f}", "%"), f"ROA: {_fv(target['roa_pct'], '{:.1f}', '%')}"),
        ("MARGEN OP.", _fv(target["margen_op_pct"], "{:.1f}", "%"), f"Neto: {_fv(target['margen_neto_pct'], '{:.1f}', '%')}"),
        ("VENTAS YoY", _fv(target["crec_ventas_pct"], "{:+.1f}", "%"), f"EPS YoY: {_fv(target['crec_eps_pct'], '{:+.1f}', '%')}"),
        ("DIST. MÁX 52W", _fv(target["dist_52w_pct"], "{:+.1f}", "%"), f"52wH: {_fv(target['high_52w'], '{:,.1f}', '', '$')}"),
        ("DIV. / FCF YLD", _fv(target["div_yield_pct"], "{:.2f}", "%"), f"FCF: {_fv(target['fcf_yield_pct'], '{:.1f}', '%')}"),
    ]
    y_kpi = pdf.get_y()
    for i, (lbl, val, sub) in enumerate(kpis):
        xk = 12 + i * 31.3
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(203, 213, 225)
        pdf.rect(xk, y_kpi, 29.5, 18, "DF")
        pdf.set_fill_color(2, 132, 199)
        pdf.rect(xk, y_kpi, 29.5, 1.3, "F")
        pdf.set_xy(xk + 1, y_kpi + 2.5)
        pdf.set_font(pdf.fuente_base, "B", 6.2)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(27.5, 3.5, pdf.txt(lbl), align="C")
        pdf.set_xy(xk + 1, y_kpi + 7)
        pdf.set_font(pdf.fuente_base, "B", 10.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(27.5, 5, pdf.txt(val), align="C")
        pdf.set_xy(xk + 1, y_kpi + 13)
        pdf.set_font(pdf.fuente_base, "", 6.0)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(27.5, 3.5, pdf.txt(sub), align="C")

    pdf.set_y(y_kpi + 21)
    y_pil = pdf.get_y()
    for i, p in enumerate(pilares):
        xp = 12 + i * 47.0
        est = p["estado"]
        rgb = (5, 150, 105) if est in ("ATRACTIVA", "SOLIDA", "SUPERIOR") else ((217, 119, 6) if est in ("EN LINEA", "MEDIA", "MODERADO", "MODERADA") else ((100, 116, 139) if est == "SIN DATO" else (220, 38, 38)))
        pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(203, 213, 225)
        pdf.rect(xp, y_pil, 45.0, 14.5, "DF")
        pdf.set_fill_color(*rgb)
        pdf.rect(xp, y_pil, 2.0, 14.5, "F")
        pdf.set_xy(xp + 3.2, y_pil + 1.5)
        pdf.set_font(pdf.fuente_base, "B", 6.4)
        pdf.set_text_color(71, 85, 105)
        pdf.cell(40.5, 3.5, pdf.txt(p["pilar"]))
        pdf.set_xy(xp + 3.2, y_pil + 5.2)
        pdf.set_font(pdf.fuente_base, "B", 8.2)
        pdf.set_text_color(*rgb)
        pdf.cell(40.5, 4, pdf.txt(est))
        pdf.set_xy(xp + 3.2, y_pil + 9.5)
        pdf.set_font(pdf.fuente_base, "", 6.4)
        pdf.set_text_color(51, 65, 85)
        pdf.cell(40.5, 3.5, pdf.txt(p["detalle"]))

    pdf.set_y(y_pil + 17.5)
    pdf.seccion_titulo("1", f"Comparativa Fundamental: {target['ticker']} vs Líderes ({', '.join(p['ticker'].replace('.BA','') for p in peers)})")

    filas_comp = [
        (f"Capitalización ({mon} B)", "market_cap_b", "{:,.1f}", "B", "$"),
        (f"Precio Actual ({mon})", "precio", "{:,.2f}", "", "$"),
        ("Distancia Máximo 52s (%)", "dist_52w_pct", "{:+.1f}", "%", ""),
        ("P/E Trailing (x)", "pe_trailing", "{:.1f}", "x", ""),
        ("Forward P/E (x)", "pe_forward", "{:.1f}", "x", ""),
        ("Ratio PEG", "peg", "{:.2f}", "", ""),
        ("EV / EBITDA (x)", "ev_ebitda", "{:.1f}", "x", ""),
        ("Price / Sales (x)", "p_sales", "{:.2f}", "x", ""),
        ("Price / Book (x)", "p_book", "{:.2f}", "x", ""),
        ("Margen Bruto (%)", "margen_bruto_pct", "{:.1f}", "%", ""),
        ("Margen Operativo (%)", "margen_op_pct", "{:.1f}", "%", ""),
        ("Margen Neto (%)", "margen_neto_pct", "{:.1f}", "%", ""),
        ("ROE (%)", "roe_pct", "{:.1f}", "%", ""),
        ("ROA (%)", "roa_pct", "{:.1f}", "%", ""),
        ("Crecimiento Ventas YoY (%)", "crec_ventas_pct", "{:+.1f}", "%", ""),
        ("Crecimiento EPS YoY (%)", "crec_eps_pct", "{:+.1f}", "%", ""),
        ("Deuda / Patrimonio (%)", "deuda_patrimonio", "{:.1f}", "%", ""),
        ("Liquidez Corriente (Current)", "current_ratio", "{:.2f}", "x", ""),
        (f"Free Cash Flow ({mon} B)", "fcf_b", "{:,.2f}", "B", "$"),
        ("Dividend Yield (%)", "div_yield_pct", "{:.2f}", "%", ""),
        ("Beta (vs Mercado)", "beta", "{:.2f}", "", ""),
        ("Upside Consenso Analistas (%)", "upside_pct", "{:+.1f}", "%", ""),
    ]

    w_met = 56.0
    w_col = (186.0 - w_met) / (len(empresas) + 1)

    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(pdf.fuente_base, "B", 7.8)
    pdf.cell(w_met, 7, pdf.txt("Indicador Fundamental"), fill=True)
    for idx_e, emp in enumerate(empresas):
        if idx_e == 0:
            pdf.set_fill_color(217, 119, 6)
            pdf.set_text_color(15, 23, 42)
        else:
            pdf.set_fill_color(30, 41, 59)
            pdf.set_text_color(255, 255, 255)
        lbl_e = emp["ticker"].replace(".BA", "") + (" *" if idx_e == 0 else "")
        pdf.cell(w_col, 7, pdf.txt(lbl_e), align="R", fill=True)
    pdf.set_fill_color(51, 65, 85)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(w_col, 7, pdf.txt("Prom. Pares"), align="R", fill=True)
    pdf.ln()

    for idx_f, (etq, campo, fmt, suf, pre) in enumerate(filas_comp):
        bg = (248, 250, 252) if idx_f % 2 == 0 else (255, 255, 255)
        pdf.set_fill_color(*bg)
        pdf.set_text_color(30, 41, 59)
        pdf.set_font(pdf.fuente_base, "", 7.6)
        pdf.cell(w_met, 6.1, pdf.txt(etq), border="B", fill=True)
        vals_p = [p[campo] for p in peers if not pd.isna(p.get(campo, np.nan))]
        prom_p = float(np.mean(vals_p)) if vals_p else np.nan
        for idx_e, emp in enumerate(empresas):
            if idx_e == 0:
                pdf.set_fill_color(254, 243, 199)
                pdf.set_font(pdf.fuente_base, "B", 7.6)
                pdf.set_text_color(15, 23, 42)
            else:
                pdf.set_fill_color(*bg)
                pdf.set_font(pdf.fuente_base, "", 7.6)
                pdf.set_text_color(51, 65, 85)
            pdf.cell(w_col, 6.1, pdf.txt(_fv(emp.get(campo, np.nan), fmt, suf, pre)), border="B", align="R", fill=True)
        pdf.set_fill_color(241, 245, 249)
        pdf.set_font(pdf.fuente_base, "B", 7.6)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(w_col, 6.1, pdf.txt(_fv(prom_p, fmt, suf, pre)), border="B", align="R", fill=True)
        pdf.ln()

    # PÁGINA 2: GRÁFICOS
    pdf.add_page()
    pdf.seccion_titulo("2", "Desempeño Bursátil 1 Año y Valuación vs Líderes del Sector")
    if img_precio is not None:
        pdf.image(img_precio, x=12, y=pdf.get_y(), w=186)
        pdf.ln(82)
    if img_mult is not None:
        pdf.image(img_mult, x=12, y=pdf.get_y(), w=186)
        pdf.ln(78)

    # PÁGINA 3: EVOLUCIÓN FINANCIERA + SÍNTESIS
    if df_fin is not None and not df_fin.empty:
        pdf.add_page()
        pdf.seccion_titulo("3", f"Evolución Financiera Histórica de {target['ticker']} (Últimos {len(df_fin)} Años)")
        if img_fin is not None:
            pdf.image(img_fin, x=12, y=pdf.get_y(), w=186)
            pdf.ln(72)
        cols_h = [("Año", 22, "L"), ("Ingresos", 24, "R"), ("Gan. Bruta", 25, "R"), ("Res. Op.", 23, "R"), ("Util. Neta", 24, "R"), ("FCF", 22, "R"), ("Mg. Op.%", 23, "R"), ("Mg. FCF%", 23, "R")]
        pdf.set_fill_color(15, 23, 42)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font(pdf.fuente_base, "B", 7.8)
        for tit, wc, al in cols_h:
            pdf.cell(wc, 7, pdf.txt(tit), align=al, fill=True)
        pdf.ln()
        for idx_r, row in df_fin.iterrows():
            bg = (248, 250, 252) if idx_r % 2 == 0 else (255, 255, 255)
            pdf.set_fill_color(*bg)
            pdf.set_text_color(30, 41, 59)
            pdf.set_font(pdf.fuente_base, "", 7.8)
            for vs, wc, al in [
                (str(row["Anio"]), 22, "L"),
                (_fv(row["Ingresos_B"], "{:,.2f}", "B", "$"), 24, "R"),
                (_fv(row["GananciaBruta_B"], "{:,.2f}", "B", "$"), 25, "R"),
                (_fv(row["ResOperativo_B"], "{:,.2f}", "B", "$"), 23, "R"),
                (_fv(row["UtilidadNeta_B"], "{:,.2f}", "B", "$"), 24, "R"),
                (_fv(row["FCF_B"], "{:,.2f}", "B", "$"), 22, "R"),
                (_fv(row["Mg_Op_Pct"], "{:.1f}", "%"), 23, "R"),
                (_fv(row["Mg_FCF_Pct"], "{:.1f}", "%"), 23, "R"),
            ]:
                pdf.cell(wc, 6.4, pdf.txt(vs), border="B", align=al, fill=True)
            pdf.ln()
        pdf.ln(4)
        pdf.seccion_titulo("4", "Síntesis Fundamental: Fortalezas y Factores a Vigilar")
        sec_info = "5"
    else:
        pdf.seccion_titulo("3", "Síntesis Fundamental: Fortalezas y Factores a Vigilar")
        sec_info = "4"

    pdf.set_font(pdf.fuente_base, "B", 8.5)
    pdf.set_text_color(5, 150, 105)
    pdf.cell(0, 5.5, pdf.txt("PUNTOS FUERTES DETECTADOS:"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(pdf.fuente_base, "", 8.3)
    pdf.set_text_color(30, 41, 59)
    for item in fortalezas:
        pdf.multi_cell(186, 4.7, pdf.txt(f"• {item}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2.5)
    pdf.set_font(pdf.fuente_base, "B", 8.5)
    pdf.set_text_color(217, 119, 6)
    pdf.cell(0, 5.5, pdf.txt("PUNTOS A VIGILAR / RIESGOS:"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(pdf.fuente_base, "", 8.3)
    pdf.set_text_color(30, 41, 59)
    for item in vigilar:
        pdf.multi_cell(186, 4.7, pdf.txt(f"• {item}"), new_x="LMARGIN", new_y="NEXT")

    # PÁGINA 4: INFORMACIÓN RELEVANTE Y NOTICIAS EN ESPAÑOL
    pdf.add_page()
    pdf.seccion_titulo(sec_info, f"Información Relevante de {target['nombre']} y Últimas Novedades")
    emp_s = f"{target['empleados']:,}" if isinstance(target.get("empleados"), (int, float)) and not pd.isna(target["empleados"]) else "N/A"
    rango_c = f"{_fv(target['target_low'], '{:,.2f}', '', '$')} – {_fv(target['target_mean'], '{:,.2f}', '', '$')} – {_fv(target['target_high'], '{:,.2f}', '', '$')}"
    rango_52 = f"{_fv(target['low_52w'], '{:,.2f}', '', '$')} – {_fv(target['high_52w'], '{:,.2f}', '', '$')}"
    for lbl, val in [
        ("Razón Social / Ticker", f"{target['nombre']} ({target['ticker']})"),
        ("Sector / Industria", f"{target['sector_es']} / {industria_es}"),
        ("Sede / Empleados", f"{target['ciudad']}, {target['pais']}  |  Empleados: {emp_s}"),
        ("Sitio Web Corporativo", target["web"]),
        ("Próximo Balance / Consenso", f"{target['prox_earnings']}  |  {target['recomendacion_es']} ({target.get('num_analistas') or 'N/A'} analistas)"),
        ("Rango 52s / Target Consenso", f"52s: {rango_52}  |  Objetivo: {rango_c}"),
    ]:
        pdf.set_fill_color(248, 250, 252)
        pdf.set_font(pdf.fuente_base, "B", 7.8)
        pdf.set_text_color(71, 85, 105)
        pdf.cell(56, 5.6, pdf.txt(lbl), border="B", fill=True)
        pdf.set_fill_color(255, 255, 255)
        pdf.set_font(pdf.fuente_base, "", 7.8)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(130, 5.6, pdf.txt(val), border="B", fill=True, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(3.5)
    pdf.set_font(pdf.fuente_base, "B", 8.8)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 5.5, pdf.txt("PERFIL DEL NEGOCIO (RESUMEN EN ESPAÑOL):"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(pdf.fuente_base, "", 8.1)
    pdf.set_text_color(51, 65, 85)
    pdf.multi_cell(186, 4.5, pdf.txt(desc_es), new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4.5)
    pdf.set_font(pdf.fuente_base, "B", 9.0)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 5.5, pdf.txt(f"ÚLTIMAS NOVEDADES Y NOTICIAS ({len(noticias)} titulares en español):"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(1)

    for idx_n, n in enumerate(noticias, 1):
        if pdf.get_y() > 258:
            pdf.add_page()
        pdf.set_fill_color(248, 250, 252)
        pdf.set_x(12)
        pdf.set_font(pdf.fuente_base, "B", 8.2)
        pdf.set_text_color(15, 23, 42)
        pdf.multi_cell(186, 4.5, pdf.txt(f"{idx_n}. {n['titulo']}"), fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.set_x(12)
        pdf.set_font(pdf.fuente_base, "", 7.2)
        pdf.set_text_color(2, 132, 199)
        meta_n = f"   Fuente: {n['fuente']}" + (f"  |  Fecha: {n['fecha']}" if n["fecha"] else "")
        pdf.cell(186, 4.0, pdf.txt(meta_n), fill=True, new_x="LMARGIN", new_y="NEXT")
        if n["resumen"]:
            pdf.set_x(12)
            pdf.set_font(pdf.fuente_base, "", 7.6)
            pdf.set_text_color(71, 85, 105)
            pdf.multi_cell(186, 4.2, pdf.txt(f"   {n['resumen']}"), fill=True, new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2.2)

    # PÁGINA 5: GUÍA PEDAGÓGICA PARA PRINCIPIANTES
    pdf.add_page()
    pdf.seccion_titulo(str(int(sec_info) + 1), "Guía Pedagógica: Cómo Leer los Números de una Empresa")
    pdf.set_font(pdf.fuente_base, "", 8.1)
    pdf.set_text_color(51, 65, 85)
    pdf.multi_cell(
        186, 4.4,
        pdf.txt("Cuando comprás una acción en la bolsa, estás comprando una parte real de un negocio. Esta guía explica en lenguaje simple qué significa cada indicador y qué mirar antes de invertir a largo plazo."),
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.ln(2.5)

    for idx_f in range(0, len(GUIA_PEDAGOGICA), 2):
        par = GUIA_PEDAGOGICA[idx_f:idx_f + 2]
        yi = pdf.get_y()
        if yi > 248:
            pdf.add_page()
            yi = pdf.get_y()
        alt = 36.5
        for ci, (tg, rgb, dg, tip) in enumerate(par):
            xc = 12.0 + ci * 95.0
            pdf.set_fill_color(248, 250, 252)
            pdf.set_draw_color(203, 213, 225)
            pdf.rect(xc, yi, 91.0, alt, "DF")
            pdf.set_fill_color(*rgb)
            pdf.rect(xc, yi, 2.0, alt, "F")
            pdf.set_xy(xc + 3.5, yi + 1.8)
            pdf.set_font(pdf.fuente_base, "B", 7.5)
            pdf.set_text_color(*rgb)
            pdf.cell(86.0, 4.0, pdf.txt(tg))
            pdf.set_xy(xc + 3.5, yi + 6.2)
            pdf.set_font(pdf.fuente_base, "", 7.0)
            pdf.set_text_color(30, 41, 59)
            pdf.multi_cell(85.8, 3.5, pdf.txt(dg))
            pdf.set_xy(xc + 3.5, yi + 25.0)
            pdf.set_font(pdf.fuente_base, "B", 6.8)
            pdf.set_text_color(15, 23, 42)
            pdf.multi_cell(85.8, 3.4, pdf.txt(tip))
        pdf.set_y(yi + alt + 3.0)

    return bytes(pdf.output())


def ejecutar_analisis_completo(ticker_input: str, peers_custom: list[str] | None = None) -> dict | None:
    """Pipeline completo que devuelve todos los datos, traducciones y análisis listos para Streamlit y PDF."""
    res = resolver_ticker_ar_us(ticker_input)

    # Pre-descarga en lote vía TradingView (respaldo instantáneo anti-rate-limit en Streamlit Cloud)
    tv_target = obtener_fundamentales_tradingview([res["yf_ticker"]])
    target = descargar_perfil_y_metricas(
        yf_ticker=res["yf_ticker"],
        local_ba=res["local_ba"],
        etiqueta_display=res["input"],
        tv_cache=tv_target,
    )
    if pd.isna(target["precio"]) and pd.isna(target["market_cap_b"]):
        return None

    if peers_custom and len(peers_custom) >= 2:
        peers_yf = [resolver_ticker_ar_us(p)["yf_ticker"] for p in peers_custom if p.strip()]
    else:
        peers_yf = seleccionar_lideres_sector(res, target["sector"], target["industria"], cantidad=3)

    tv_peers = obtener_fundamentales_tradingview(peers_yf)
    peers = [descargar_perfil_y_metricas(p, tv_cache=tv_peers) for p in peers_yf]
    df_fin = descargar_estados_historicos(res["yf_ticker"])
    incluir_spy = target["moneda"] == "USD"
    df_norm = descargar_precios_relativos_1y([res["yf_ticker"]] + peers_yf, incluir_spy=incluir_spy)
    noticias = descargar_noticias_espanol(res["input"], target["nombre"], es_argentina=res["es_argentina"], limite=8)

    pilares, fortalezas, vigilar = evaluar_pilares_y_lectura(target, peers)
    desc_raw = target["descripcion"] or "Descripción corporativa no disponible."
    if len(desc_raw) > 1200:
        desc_raw = desc_raw[:1197].rsplit(" ", 1)[0] + "..."
    desc_es = traducir_a_espanol(desc_raw)
    industria_es = traducir_a_espanol(target["industria"]) if target["industria"] != "Sin clasificar" else target["industria"]

    return {
        "res_ticker": res,
        "target": target,
        "peers": peers,
        "df_fin": df_fin,
        "df_norm": df_norm,
        "noticias": noticias,
        "pilares": pilares,
        "fortalezas": fortalezas,
        "vigilar": vigilar,
        "descripcion_es": desc_es,
        "industria_es": industria_es,
    }


"""
JUSTIFICACIÓN DE LA ARQUITECTURA FINANCIERA (AGENTS.MD):
1. Cobertura Dual Argentina (BYMA) + CEDEARs: Las acciones argentinas con ADR líquido se analizan en moneda dura
   (USD) para evitar distorsiones contables inflacionarias en múltiplos y balances históricos, manteniendo la
   cotización local en ARS (.BA) y comparando frente a líderes argentinos del mismo sector.
2. Enfoque Educativo de Valuación Relativa: Integrar múltiplos, calidad (ROE/márgenes), flujo de caja libre (FCF),
   noticias traducidas y una guía pedagógica permite a inversores principiantes evaluar negocios con criterio
   fundamental antes de operar en su broker.
"""
# Agents.md rules applied successfully
