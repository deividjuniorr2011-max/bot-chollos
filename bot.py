#!/usr/bin/env python3
"""
Bot de chollos para Vinted y Wallapop (versión 2).

Cada pocos minutos busca los anuncios más recientes, les pone una nota del 1 al 10
y te avisa por Telegram de los mejores:
  1. Reglas (gratis, todos los anuncios): margen de beneficio, batería leída
     en el texto, palabras buenas ("factura") y malas ("arañazo", "pantalla cambiada").
  2. IA de Google Gemini (gratis, solo los que sacan buena nota): mira las fotos
     y la descripción y busca desperfectos o señales de estafa.
  3. Cada noche te manda el ranking de los mejores anuncios del día.

Uso:
    python bot.py            -> arranca el bot
    python bot.py --chatid   -> muestra tu chat_id de Telegram
    python bot.py --prueba   -> mensaje de prueba + una ronda que te enseña las notas, sin guardar nada
    python bot.py --una-ronda -> una sola ronda y termina (lo usa GitHub Actions cada 5 minutos)
"""

import base64
import html
import json
import os
import random
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from curl_cffi import requests as http_lib  # se hace pasar por Chrome: menos bloqueos
    USA_CURL_CFFI = True
except ImportError:
    import requests as http_lib
    USA_CURL_CFFI = False

CARPETA = Path(__file__).resolve().parent


def cargar_claves():
    """Lee claves.env (TELEGRAM_TOKEN=..., etc.) si existe."""
    archivo = CARPETA / "claves.env"
    if archivo.exists():
        for linea in archivo.read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


cargar_claves()

# =====================================================================
#  CONFIGURACIÓN: cambia solo esta parte
#  (las claves secretas van en claves.env, no aquí)
# =====================================================================

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Modelo de Gemini. Si Google lo retira, cambia el nombre (ver aistudio.google.com).
GEMINI_MODELO = os.environ.get("GEMINI_MODELO") or "gemini-flash-latest"
GEMINI_MODELO_RESERVA = os.environ.get("GEMINI_MODELO_RESERVA") or "gemini-flash-lite-latest"
MAX_ANALISIS_IA_POR_DIA = 150   # por debajo del límite gratuito de Google
SEGUNDOS_ENTRE_ANALISIS_IA = 8

# Tu ciudad: Zaragoza. Los anuncios a menos de RADIO_LOCAL_KM suben puntos
# (puedes ir a verlo y pagarlo en mano).
LATITUD = 41.6488
LONGITUD = -0.8891
CIUDAD = "Zaragoza"
RADIO_LOCAL_KM = 30

MINUTOS_ENTRE_RONDAS = 4        # no bajes de 3
ZONA_HORARIA = "Europe/Madrid"

NOTA_PARA_ANALIZAR_CON_IA = 6.0  # los que pasan esta nota por reglas van a la IA a revisar las fotos
# Si la IA no ha podido mirar las fotos (límite gratuito o error), solo avisa si la nota
# por reglas es muy alta. Así no te llegan móviles dañados sin revisar.
NOTA_MINIMA_SIN_IA = 9.0
# Cuánto resta cada nivel de daños que la IA vea en las fotos
PUNTOS_DANOS = {"ninguno": 0.3, "leves": -0.5, "moderados": -2.5, "graves": -10}
NOTA_MINIMA_AVISO = 7.0          # no te avisa de nada por debajo (5 = precio normal de mercado)
HORA_RESUMEN_DIARIO = 21         # ranking del día a esta hora (None para desactivar)

# ---- Qué iPhones buscar ----
GENERACIONES = ["14", "15", "16", "17"]   # iPhone 14 o más nuevos (incluye Plus, Pro, Pro Max, e, Air)
PRECIO_MIN = 120    # por debajo casi siempre es funda, roto o estafa
PRECIO_MAX = 450    # precio anunciado máximo
# Modelos que no quieres aunque salgan baratos, por ejemplo ["14 plus"]
MODELOS_EXCLUIDOS = []

# ---- Web en directo (tabla con TODOS los iPhone publicados) ----
WEB_ACTIVA = True
GENERACIONES_WEB = ["11", "12", "13", "14", "15", "16", "17"]   # qué iPhone salen en la web
WEB_PRECIO_MIN = 60
WEB_PRECIO_MAX = 1500
WEB_HORAS = 24              # cuántas horas de anuncios enseña la web
WEB_MAX_ANUNCIOS = 600
DIAS_PRECIO_HABITUAL = 7    # el precio habitual es la mediana de los últimos 7 días

# Precio realista de reventa = mediana de lo que se pide en Wallapop x este factor
# (los vendedores piden más de lo que acaban cobrando)
FACTOR_PRECIO_VENTA = 0.93
HORAS_ENTRE_ESTUDIOS_DE_MERCADO = 12

# Medianas de Wallapop del estudio grande del 16/12/2026 (4.356 anuncios válidos).
# Si el bot no puede entrar en Wallapop (en GitHub está bloqueado) usa estos precios.
MERCADO_INICIAL_FECHA = 1797447300  # 16/12/2026 19:55
MERCADO_INICIAL = {
    "14": 297, "14 plus": 349, "14 pro": 399, "14 pro max": 450, "15": 395, "15 plus": 450,
    "15 pro": 510, "15 pro max": 600, "16e": 450, "16": 550, "16 plus": 600, "16 pro": 650,
    "16 pro max": 750, "17": 790, "17 air": 711, "17 pro": 965, "17 pro max": 1000,
    "17e": 620,
}
MERCADO_INICIAL_ALM = {
    "14|128": 290, "14|256": 350, "14 plus|128": 335, "14 plus|256": 350, "14 pro|128": 399,
    "14 pro|256": 412, "14 pro max|128": 445, "14 pro max|256": 478, "14 pro max|512": 478,
    "15|128": 385, "15|256": 427, "15 plus|128": 450, "15 plus|256": 470, "15 plus|512": 560,
    "15 pro|128": 500, "15 pro|256": 550, "15 pro|512": 565, "15 pro max|256": 595,
    "15 pro max|512": 620, "15 pro max|1tb": 899, "16e|128": 449, "16e|256": 483,
    "16|128": 550, "16|256": 580, "16 plus|128": 600, "16 plus|256": 645, "16 plus|512": 795,
    "16 pro|128": 600, "16 pro|256": 700, "16 pro max|256": 750, "16 pro max|512": 800,
    "17|256": 790, "17 air|256": 710, "17 air|512": 949, "17 pro|256": 955,
    "17 pro|512": 1069, "17 pro max|256": 995, "17 pro max|512": 1125,
}

# Precio al que se VENDE de verdad (no el que se pide): el 25 % más barato de Wallapop.
# Los caros se quedan sin vender y suben la mediana; lo que se vende está por aquí.
REVENTA_REAL = {
    "14": 276, "14|128": 271, "14|256": 302, "14 plus": 300, "14 plus|128": 300,
    "14 plus|256": 339, "14 pro": 360, "14 pro|128": 350, "14 pro|256": 367,
    "14 pro max": 400, "14 pro max|128": 405, "14 pro max|256": 430, "14 pro max|512": 425,
    "15": 362, "15|128": 369, "15|256": 400, "15 plus": 410, "15 plus|128": 400,
    "15 plus|256": 450, "15 plus|512": 472, "15 pro": 480, "15 pro|128": 480,
    "15 pro|256": 480, "15 pro|512": 500, "15 pro max": 564, "15 pro max|256": 550,
    "15 pro max|512": 604, "15 pro max|1tb": 695, "16e": 411, "16e|128": 410, "16e|256": 435,
    "16": 500, "16|128": 500, "16|256": 550, "16 plus": 570, "16 plus|128": 570,
    "16 plus|256": 600, "16 plus|512": 700, "16 pro": 600, "16 pro|128": 590,
    "16 pro|256": 650, "16 pro max": 720, "16 pro max|256": 720, "16 pro max|512": 800,
    "17": 750, "17|256": 750, "17 air": 680, "17 air|256": 679, "17 air|512": 762,
    "17 pro": 899, "17 pro|256": 890, "17 pro|512": 975, "17 pro max": 950,
    "17 pro max|256": 950, "17 pro max|512": 1042,
}

# ---- Vendedor (Vinted) ----
# Solo te avisa de vendedores con al menos estas valoraciones y esta nota media (sobre 5)
MIN_VALORACIONES = 5
MIN_ESTRELLAS = 4.0
PUNTOS_VENDEDOR_TOP = 0.4   # 4,8 estrellas o más y 20 valoraciones o más

# ---- Puntos extra (suman o restan a la nota) ----
PUNTOS_WALLAPOP_CON_ENVIO = 0.8
PUNTOS_EN_MI_CIUDAD = 1.0
PUNTOS_WALLAPOP_SIN_ENVIO_LEJOS = -2.5   # no lo puedes comprar salvo que viajes
PUNTOS_VINTED_ADMITE_OFERTAS = 0.2       # Vinted siempre deja hacer ofertas
PUNTOS_NEGOCIABLE = 0.7
PUNTOS_PRECIO_FIJO = -0.8
PUNTOS_GARANTIA_WALLAPOP = 0.5

PALABRAS_NEGOCIABLE = ["negociable", "acepto ofertas", "escucho ofertas", "abierto a ofertas",
                       "admito ofertas", "hablamos", "se puede hablar", "algo negociable",
                       "precio a convenir", "haz tu oferta", "ofertas razonables"]
PALABRAS_PRECIO_FIJO = ["precio fijo", "no negociable", "no acepto ofertas", "no rebajo",
                        "no se rebaja", "precio cerrado", "abstenerse ofertas",
                        "abstenganse ofertas", "no hago rebajas", "precio innegociable"]

# Palabras que descartan cualquier anuncio (título o descripción)
EXCLUIR_SIEMPRE = [
    "roto", "rota", "piezas", "despiece", "para reparar", "no funciona",
    "averiado", "averiada", "bloqueado", "bloqueada", "pantalla rota",
    "face id no", "sin face id", "busco", "compro", "cambio por",
    "solo caja", "caja vacia", "replica", "clon", "imitacion",
    "icloud activado", "cuenta icloud", "reportado", "lista negra", "solo placa",
    "placa base", "chasis", "tapa trasera", "carcasa trasera", "android", "apariencia",
    "aspecto de iphone", "tipo iphone", "estilo iphone", "convertido", "housing", "copia",
    "1 1", "dummy", "maqueta", "fake", "riparatore", "per tecnico", "para tecnico",
    "despiezar", "reparacion", "modulo", "lcd", "rotto", "rotta", "casse", "cassee",
    "partido", "partida", "estropeado", "estropeada",
    "chassis", "display", "ecran", "pas acheter", "no comprar", "ne pas", "no funciona bien",
    "hs", "en panne", "pour pieces", "para piezas", "solo pantalla", "solo carcasa",
]

# Si el título EMPIEZA por una de estas palabras, es una pieza o accesorio, no un móvil
EMPIEZA_POR_PIEZA = ["pantalla", "chasis", "chassis", "ecran", "vitre", "nappe", "batterie", "display",
                     "back glass", "carcasa", "bateria", "camara", "tapa", "funda",
                     "cristal", "placa", "modulo", "lcd", "altavoz", "conector", "cable",
                     "cargador", "protector", "lote", "caja"]

# Precio sospechoso: si cuesta menos que este % del precio de mercado, casi seguro es
# estafa, robado, imitación o pieza. Por debajo de PRECIO_SOSPECHOSO se descarta;
# entre ese valor y PRECIO_RARO se avisa con penalización.
PRECIO_SOSPECHOSO = 0.55
PRECIO_RARO = 0.65

# ---- Señales de estafa en el texto del anuncio ----
# Si aparece alguna de estas, el anuncio se descarta (piden salir de la app o pagar por fuera)
ESTAFA_DESCARTA = [
    "whatsapp", "whats app", "wasap", "watsap", "telegram", "llamame", "escribeme al",
    "bizum", "transferencia", "paypal amigos", "paypal familia", "pago por fuera", "fuera de la app",
    "fuera de vinted", "fuera de wallapop", "sin pasar por", "no vinted", "no wallapop", "hors vinted", "pago adelantado", "solo pago por",
    "western union", "criptomoneda", "bitcoin", "envio por mi cuenta", "mandame tu correo",
    "1 1", "copia exacta", "aaa", "clonado", "no es original", "imitacion",
]
# Estas restan puntos (no siempre son estafa, pero hay que mirar con lupa)
ESTAFA_PUNTOS = {
    "regalo no deseado": -0.7, "sin estrenar": -0.3, "precintado": -0.3, "sin caja": -0.3,
    "sin factura": -0.5, "no tengo factura": -0.7, "me lo regalaron": -0.5, "importado": -0.6,
    "version americana": -1.0, "bloqueado operador": -1.5, "liberado": 0.0, "no se devuelve": -0.5,
    "sin devolucion": -0.5, "urgente hoy": -0.4, "primero que pague": -0.6, "reservado para": 0.0,
    "no hago fotos": -1.0, "no mando fotos": -1.0, "no doy imei": -2.5, "no paso imei": -2.5,
}
RE_TELEFONO = re.compile(r'(?<!\d)(?:\+?34[\s.-]?)?[67]\d{2}[\s.-]?\d{3}[\s.-]?\d{3}(?!\d)')
RE_EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')

# Precio de reventa recomendado: entre un 5 % y un 7 % por debajo del habitual, para vender rápido.
# La ganancia se calcula con el más bajo (el peor caso).
FACTOR_REVENTA_MAX = 0.95
FACTOR_REVENTA_MIN = 0.93
FACTOR_REVENTA_RAPIDA = FACTOR_REVENTA_MIN

# Oferta al vendedor (regateando fuerte)
OFERTA_SI_YA_BARATO = 0.85  # ya está un 20 % o más por debajo del habitual: ofrece un 15 % menos
OFERTA_NORMAL = 0.80        # precio normal: ofrece un 20 % menos
OFERTA_SI_CARO = 0.75       # por encima del precio habitual: hasta un 25 % menos
OFERTA_MINIMA = 0.72        # nunca ofrezcas menos del 72 % (por debajo casi nadie contesta)
GANANCIA_MINIMA = 80        # € que quieres ganar como mínimo por móvil (avisos, "máx." y filtro de la web)

# Reglas de puntuación por palabras: palabra -> puntos
PALABRAS_PUNTOS = {
    "factura": 0.6, "garantia": 0.6, "con caja": 0.2, "caja original": 0.2,
    "libre de icloud": 0.3, "impecable": 0.4, "como nuevo": 0.4,
    "sin aranazos": 0.4, "sin rayas": 0.4, "siempre con funda": 0.3,
    "protector": 0.1, "urge": 0.3, "urgente": 0.3, "me mudo": 0.3,
    "bateria nueva": 0.4, "bateria cambiada": 0.2,
    "aranazo": -0.6, "aranazos": -0.6, "rayado": -0.6, "rayada": -0.6,
    "rayones": -0.6, "marcas de uso": -0.4, "golpe": -0.9, "golpes": -0.9,
    "abolladura": -1.0, "desconchon": -0.6, "pantalla cambiada": -1.5,
    "pantalla no original": -1.5, "pieza desconocida": -1.5,
    "no original": -1.2, "camara no funciona": -3, "sin cargador": -0.1,
    "esim": -0.3, "solo esim": -1.0, "version americana": -1.0, "usa": -0.3,
}

# Palabras que delatan un anuncio de Vinted de otro país (Francia, Italia, Portugal...)
PALABRAS_EXTRANJERO = ["batterie", "etat", "tres bon", "avec", "seule", "vendu", "neuf",
                       "blanc", "noir", "go", "batteria", "ottimo", "stato", "nero", "bianco",
                       "per", "com caixa", "telemovel"]

USAR_VINTED = True
# En GitHub, Wallapop bloquea al bot, así que allí se desactiva (ver bot.yml)
USAR_WALLAPOP = os.environ.get("USAR_WALLAPOP", "si") != "si"

# Gastos aproximados al comprar en Vinted (si la web no da el total)
VINTED_PROTECCION_PCT = 0.05
VINTED_PROTECCION_FIJA = 0.70
VINTED_ENVIO = 4.0

# =====================================================================
#  A partir de aquí no hace falta tocar nada
# =====================================================================

CARPETA_ESTADO = CARPETA / "estado"   # memoria del bot (en GitHub se guarda en el repositorio)
CARPETA_ESTADO.mkdir(exist_ok=True)
ARCHIVO_VISTOS = CARPETA_ESTADO / "vistos.json"
ARCHIVO_DIA = CARPETA_ESTADO / "hoy.json"
ARCHIVO_MERCADO = CARPETA_ESTADO / "mercado.json"
ARCHIVO_IA = CARPETA_ESTADO / "ia.json"
ARCHIVO_REGISTRO = CARPETA_ESTADO / "analizados.json"
ARCHIVO_REGISTRO_MD = CARPETA_ESTADO / "analizados.md"   # tabla para leer en GitHub
MAX_REGISTRO = 200
_GENS = sorted(set(GENERACIONES) | (set(GENERACIONES_WEB) if WEB_ACTIVA else set()), key=int)
# Una sola búsqueda "iphone" ordenada por novedad: trae los 96 anuncios más nuevos de golpe
# (más rápido y con menos peticiones que buscar modelo a modelo). El modelo se saca del título.
BUSQUEDAS = [{"nombre": "iPhone", "texto": "iphone",
              "min": min(PRECIO_MIN, WEB_PRECIO_MIN) if WEB_ACTIVA else PRECIO_MIN,
              "max": max(PRECIO_MAX, WEB_PRECIO_MAX) if WEB_ACTIVA else PRECIO_MAX,
              "bateria": True}]
ARCHIVO_WEB = CARPETA_ESTADO / "web.json"
ARCHIVO_PRECIOS = CARPETA_ESTADO / "precios.json"
MAX_VISTOS = 15000
VINTED_BASE = "https://www.vinted.es"
WALLAPOP_API = "https://api.wallapop.com/api/v3/search"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
TZ = ZoneInfo(ZONA_HORARIA)


@dataclass
class Anuncio:
    id: str
    plataforma: str
    titulo: str
    precio: float
    url: str
    fotos: list = field(default_factory=list)
    lugar: str = ""
    descripcion: str = ""
    estado: str = ""
    precio_total: float | None = None
    valoraciones: int | None = None    # número de valoraciones del vendedor
    estrellas: float | None = None     # nota media del vendedor (0-5)
    modelo: str | None = None          # "14 pro", "15", "16e"...
    almacenamiento: str | None = None  # "128", "256", "1tb"...
    envio: bool | None = None          # Wallapop: el vendedor acepta envíos
    distancia_km: float | None = None  # Wallapop: distancia a tu ciudad
    garantia: bool = False
    venta: float | None = None         # precio realista de reventa
    # se rellenan al puntuar
    nota: float = 0.0
    nota_reglas: float = 0.0
    bateria: int | None = None
    positivos: list = field(default_factory=list)
    negativos: list = field(default_factory=list)
    ia: dict | None = None
    motivo: str = ""


class Bloqueado(Exception):
    pass


def ahora():
    return datetime.now(TZ)


def log(msg):
    print(f"[{ahora():%d/%m %H:%M:%S}] {msg}", flush=True)


def plegar(texto):
    """Minúsculas y sin tildes, conservando símbolos (para leer '87 %')."""
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()


def normalizar(texto):
    """Solo letras y números separados por espacios, para buscar palabras."""
    t = "".join(c if c.isalnum() else " " for c in plegar(texto))
    return " " + " ".join(t.split()) + " "


def contiene_palabra(texto_norm, palabra):
    p = normalizar(palabra).strip()
    if not p:
        return False
    if len(p) <= 3 or p.isdigit():
        return f" {p} " in texto_norm
    return p in texto_norm


def nueva_sesion():
    if USA_CURL_CFFI:
        s = http_lib.Session(impersonate="chrome")
    else:
        s = http_lib.Session()
        s.headers["User-Agent"] = UA
    s.headers["Accept-Language"] = "es-ES,es;q=0.9"
    return s


def a_numero(valor):
    if isinstance(valor, dict):
        valor = valor.get("amount")
    try:
        return float(str(valor).replace(",", "."))
    except (TypeError, ValueError):
        return None


# ------------------------- Modelo y distancia ------------------------

RE_MODELO = re.compile(r'iphone\s*(1[1-9])\s*(e\b|air\b)?\s*(pro\s*max|pro|plus|max|air)?')
RE_ALMACENAMIENTO = re.compile(r'\b(64|128|256|512)\s*(?:gb|g|gigas?)?\b|\b(1)\s*tb\b')


def detectar_modelo(texto):
    """'iPhone 14 Pro Max 256GB' -> '14 pro max'; 'iPhone 16e' -> '16e'."""
    m = RE_MODELO.search(plegar(texto))
    if not m:
        return None
    gen, suf = m.group(1), (m.group(2) or "").strip()
    var = (m.group(3) or "").replace(" ", "")
    if suf == "e":
        return f"{gen}e"
    if suf == "air" or var == "air":
        return f"{gen} air"
    var = {"promax": "pro max", "max": "pro max", "pro": "pro", "plus": "plus"}.get(var, "")
    return f"{gen} {var}".strip()


def detectar_almacenamiento(texto):
    m = RE_ALMACENAMIENTO.search(plegar(texto))
    if not m:
        return None
    return m.group(1) if m.group(1) else "1tb"


def distancia_km(lat, lon):
    from math import asin, cos, radians, sin, sqrt
    if lat is None or lon is None:
        return None
    dlat, dlon = radians(lat - LATITUD), radians(lon - LONGITUD)
    h = sin(dlat / 2) ** 2 + cos(radians(LATITUD)) * cos(radians(lat)) * sin(dlon / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


# ----------------------------- Wallapop ------------------------------

def buscar_wallapop(sesion, b):
    params = {
        "source": "search_box", "keywords": b["texto"], "order_by": "newest",
        "latitude": LATITUD, "longitude": LONGITUD,
        "min_sale_price": b["min"], "max_sale_price": b["max"],
    }
    headers = {"Accept": "application/json, text/plain, */*", "X-DeviceOS": "0",
               "Origin": "https://es.wallapop.com", "Referer": "https://es.wallapop.com/"}
    r = sesion.get(WALLAPOP_API, params=params, headers=headers, timeout=25)
    if r.status_code in (403, 429):
        raise Bloqueado(f"Wallapop respondió {r.status_code}")
    r.raise_for_status()
    datos = r.json()
    items = (((datos.get("data") or {}).get("section") or {}).get("payload") or {}).get("items")
    if items is None:
        items = datos.get("search_objects") or []
    anuncios = []
    for it in items:
        precio = a_numero(it.get("price"))
        if precio is None or not it.get("id"):
            continue
        fotos = []
        for img in it.get("images") or []:
            if isinstance(img, dict):
                urls = img.get("urls") or {}
                u = urls.get("big") or urls.get("medium") or urls.get("small")
                if u:
                    fotos.append(u)
        if (it.get("reserved") or {}).get("flag"):
            continue  # reservado: ya no se puede comprar
        slug = it.get("web_slug") or it.get("id")
        loc = it.get("location") or {}
        envio = it.get("shipping") or {}
        anuncios.append(Anuncio(
            id=f"wallapop:{it['id']}", plataforma="Wallapop",
            titulo=it.get("title", ""), precio=precio,
            url=f"https://es.wallapop.com/item/{slug}", fotos=fotos,
            lugar=loc.get("city", ""),
            descripcion=it.get("description", "") or "",
            envio=bool(envio.get("item_is_shippable") and envio.get("user_allows_shipping")),
            distancia_km=distancia_km(loc.get("latitude"), loc.get("longitude")),
            garantia=bool((it.get("has_warranty") or {}).get("flag")),
        ))
    return anuncios


# ------------------------------ Vinted -------------------------------

RE_VINTED_IMG = re.compile(r'<img\b[^>]*data-testid="product-item-id-(\d+)--image--img"[^>]*>')
RE_VINTED_ATTR = re.compile(r'\b(src|alt)="([^"]*)"')
RE_VINTED_PRECIO = re.compile(r'(\d+(?:[.,]\d{1,2})?)\s*€')
RE_VINTED_CAMPOS = re.compile(r',\s*(?:marca|brand|modelo|model|estado|condition|talla|size)\s*:', re.I)
RE_VINTED_FOTO_GRANDE = re.compile(r'https://images\d*\.vinted\.net/t/[^"\\\s]+?/f800/[^"\\\s]+')
RE_LDJSON = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)


def preparar_vinted(sesion):
    sesion.get(VINTED_BASE + "/", timeout=25)


def buscar_vinted(sesion, b):
    """Lee la página de búsqueda de Vinted (filtrada por precio y ordenada por novedad)."""
    params = {"search_text": b["texto"], "order": "newest_first",
              "price_from": b["min"], "price_to": b["max"], "currency": "EUR"}
    r = sesion.get(VINTED_BASE + "/catalog", params=params, timeout=25)
    if r.status_code in (403, 429):
        raise Bloqueado(f"Vinted respondió {r.status_code}")
    r.raise_for_status()
    pagina = r.text
    slugs = dict(re.findall(r'href="/items/(\d+)-([^"?]+)', pagina))
    anuncios, vistos = [], set()
    for m in RE_VINTED_IMG.finditer(pagina):
        item_id = m.group(1)
        if item_id in vistos:
            continue
        vistos.add(item_id)
        attrs = dict(RE_VINTED_ATTR.findall(m.group(0)))
        alt = html.unescape(attrs.get("alt", ""))
        # alt = "Título, marca: Apple, modelo: iPhone 13, estado: Muy bueno, 200.00 €, 210.70 €"
        precios = [a_numero(p) for p in RE_VINTED_PRECIO.findall(alt)]
        if not precios:
            continue
        sin_precios = RE_VINTED_PRECIO.sub("", alt).strip(" ,")
        titulo = RE_VINTED_CAMPOS.split(sin_precios, maxsplit=1)[0].strip()
        detalle = sin_precios[len(titulo):].strip(" ,")
        m_estado = re.search(r'(?:estado|condition)\s*:\s*([^,]+)', detalle, re.I)
        slug = slugs.get(item_id)
        foto = html.unescape(attrs.get("src", ""))
        anuncios.append(Anuncio(
            id=f"vinted:{item_id}", plataforma="Vinted", titulo=titulo,
            precio=precios[0],
            url=f"{VINTED_BASE}/items/{item_id}" + (f"-{slug}" if slug else ""),
            fotos=[foto] if foto else [],
            estado=m_estado.group(1).strip() if m_estado else "",
            precio_total=precios[1] if len(precios) > 1 else None,
        ))
    return anuncios


def completar_vinted(sesion, a):
    """Abre el anuncio de Vinted para leer la descripción y las fotos grandes."""
    r = sesion.get(a.url, timeout=25)
    if r.status_code in (403, 429):
        raise Bloqueado(f"Vinted respondió {r.status_code}")
    if r.status_code != 200:
        return
    pagina = r.text
    for bloque in RE_LDJSON.findall(pagina):
        try:
            datos = json.loads(bloque)
        except json.JSONDecodeError:
            continue
        if isinstance(datos, dict) and datos.get("@type") == "Product":
            a.descripcion = datos.get("description") or a.descripcion
            break
    m_num = re.search(r'feedback_count\\*":(\d+)', pagina)
    m_rep = re.search(r'feedback_reputation\\*":([\d.]+)', pagina)
    if m_num:
        a.valoraciones = int(m_num.group(1))
    if m_rep:
        a.estrellas = round(float(m_rep.group(1)) * 5, 1)
    fotos = []
    for u in RE_VINTED_FOTO_GRANDE.findall(pagina):
        u = html.unescape(u)
        if u not in fotos:
            fotos.append(u)
    if fotos:
        a.fotos = fotos[:5]


# ----------------------------- Filtros -------------------------------

def encaja(a, b):
    """Filtro rápido: precio, que sea un iPhone 14 o más nuevo, y palabras prohibidas."""
    if not (PRECIO_MIN <= a.precio <= PRECIO_MAX):
        return False
    a.modelo = detectar_modelo(a.titulo)
    if not a.modelo or a.modelo.split()[0].rstrip("e") not in GENERACIONES:
        return False
    if a.modelo in [plegar(m) for m in MODELOS_EXCLUIDOS]:
        return False
    if es_pieza(a.titulo):
        return False
    a.almacenamiento = detectar_almacenamiento(a.titulo + " " + a.descripcion)
    return not descartado_por_texto(a)


# Accesorios: no son iPhone, no salen en la web
ACCESORIOS = ["coque", "funda", "fundas", "case", "carcasa", "carcasas", "protector", "cristal",
              "cable", "cargador", "magsafe", "skin", "soporte", "correa", "pegatina", "vinilo",
              "cover", "housse", "etui", "custodia", "capa", "rhinoshield", "otterbox", "spigen",
              "airpods", "pop socket", "popsocket", "lote fundas", "templado"]


def es_accesorio(titulo):
    t = normalizar(titulo)
    return any(contiene_palabra(t, p) for p in ACCESORIOS)


def es_pieza(titulo):
    t = normalizar(titulo).strip()
    return any(t.startswith(p) for p in EMPIEZA_POR_PIEZA)


def descartado_por_texto(a):
    todo = normalizar(a.titulo + " " + a.descripcion)
    return any(contiene_palabra(todo, p) for p in EXCLUIR_SIEMPRE)


# ------------------------- Estudio de mercado ------------------------

class Mercado:
    """Precio mediano que se pide en Wallapop por cada modelo (y capacidad)."""

    def __init__(self):
        datos = leer_json(ARCHIVO_MERCADO, {})
        self.fecha = datos.get("fecha", 0)
        if self.fecha < MERCADO_INICIAL_FECHA or not datos.get("modelos"):
            # el estudio guardado es más viejo que los precios de referencia: no se usa
            self.fecha = MERCADO_INICIAL_FECHA
            self.modelos = dict(MERCADO_INICIAL)
            self.modelos_alm = dict(MERCADO_INICIAL_ALM)
        else:
            self.modelos = datos["modelos"]
            self.modelos_alm = datos.get("modelos_alm") or {}

    def caducado(self):
        return time.time() - self.fecha > HORAS_ENTRE_ESTUDIOS_DE_MERCADO * 3600

    def actualizar(self, sesion):
        from statistics import median
        precios, precios_alm = {}, {}
        headers = {"Accept": "application/json", "X-DeviceOS": "0",
                   "Origin": "https://es.wallapop.com", "Referer": "https://es.wallapop.com/"}
        for gen in GENERACIONES:
            params = {"source": "search_box", "keywords": f"iphone {gen}", "order_by": "newest",
                      "latitude": LATITUD, "longitude": LONGITUD,
                      "min_sale_price": 100, "max_sale_price": 2500}
            siguiente = None
            for _ in range(3):  # 3 páginas de 40 anuncios por generación
                try:
                    r = sesion.get(WALLAPOP_API, params={"next_page": siguiente} if siguiente else params,
                                   headers=headers, timeout=25)
                    if r.status_code != 200:
                        break
                    datos = r.json()
                except Exception:
                    break
                items = (((datos.get("data") or {}).get("section") or {}).get("payload") or {}).get("items") or []
                for it in items:
                    a = Anuncio(id="", plataforma="Wallapop", titulo=it.get("title", ""),
                                precio=a_numero(it.get("price")) or 0, url="",
                                descripcion=it.get("description", "") or "")
                    modelo = detectar_modelo(a.titulo)
                    if not modelo or not a.precio or descartado_por_texto(a):
                        continue
                    precios.setdefault(modelo, []).append(a.precio)
                    alm = detectar_almacenamiento(a.titulo)
                    if alm:
                        precios_alm.setdefault(f"{modelo}|{alm}", []).append(a.precio)
                siguiente = (datos.get("meta") or {}).get("next_page")
                if not siguiente:
                    break
                time.sleep(random.uniform(2, 4))
        nuevos = {k: round(median(v)) for k, v in precios.items() if len(v) >= 5}
        if len(nuevos) >= 4:  # solo si el estudio ha salido bien
            self.modelos.update(nuevos)
            self.modelos_alm = {k: round(median(v)) for k, v in precios_alm.items() if len(v) >= 5}
            self.fecha = time.time()
            guardar_json(ARCHIVO_MERCADO, {"fecha": self.fecha, "modelos": self.modelos,
                                           "modelos_alm": self.modelos_alm})
            log("Mercado actualizado: " + ", ".join(f"{k} {v} €" for k, v in sorted(nuevos.items())))
        else:
            log("No se pudo actualizar el mercado; uso los últimos precios conocidos.")

    def mediana(self, modelo, almacenamiento=None):
        if almacenamiento and f"{modelo}|{almacenamiento}" in self.modelos_alm:
            return self.modelos_alm[f"{modelo}|{almacenamiento}"]
        return self.modelos.get(modelo)


MERCADO = None  # se crea en main()


# --------------------------- Puntuación ------------------------------

RE_BATERIA = [
    re.compile(r'(?:bateria|bat\.?|battery|salud)[^0-9%]{0,30}?(\d{2,3})\s*%'),
    re.compile(r'(\d{2,3})\s*%[^0-9%]{0,25}?(?:bateria|bat\b|battery|salud)'),
    re.compile(r'(?:bateria|bat\.?|battery)\s*(?:al|del|de)?\s*(\d{2,3})\b'),
]


def leer_bateria(texto):
    t = plegar(texto)
    for patron in RE_BATERIA:
        for m in patron.finditer(t):
            v = int(m.group(1))
            if 50 <= v <= 100:
                return v
    return None


def ajuste_bateria(bat):
    if bat is None:
        return 0.0, None
    if bat >= 95:
        return 1.2, f"Batería {bat} %"
    if bat >= 90:
        return 0.9, f"Batería {bat} %"
    if bat >= 85:
        return 0.3, f"Batería {bat} %"
    if bat >= 80:
        return -0.6, f"Batería {bat} % (justa)"
    return -1.8, f"Batería {bat} % (baja: vale menos)"


def precio_oferta(precio, habitual):
    """Precio recomendado para ofrecer al vendedor, redondeado a 5 € hacia abajo."""
    if habitual and precio <= habitual * 0.80:
        factor = OFERTA_SI_YA_BARATO
    elif habitual and precio > habitual:
        factor = max(OFERTA_SI_CARO, min(OFERTA_NORMAL, habitual * 0.85 / precio))
    else:
        factor = OFERTA_NORMAL
    oferta = int(precio * factor // 5 * 5)
    return max(oferta, int(precio * OFERTA_MINIMA // 5 * 5))


def coste_con_envio(precio, plataforma):
    if plataforma == "Vinted":
        return precio * (1 + VINTED_PROTECCION_PCT) + VINTED_PROTECCION_FIJA + VINTED_ENVIO
    return precio


def precio_maximo(reventa, plataforma):
    """Lo más que puedes pagar (precio del anuncio) para ganar al menos GANANCIA_MINIMA."""
    disponible = reventa - GANANCIA_MINIMA
    if plataforma == "Vinted":
        disponible = (disponible - VINTED_ENVIO - VINTED_PROTECCION_FIJA) / (1 + VINTED_PROTECCION_PCT)
    return int(disponible // 5 * 5)


def coste_total(a):
    if a.plataforma == "Vinted":
        if a.precio_total:
            return a.precio_total + VINTED_ENVIO
        return a.precio * (1 + VINTED_PROTECCION_PCT) + VINTED_PROTECCION_FIJA + VINTED_ENVIO
    return a.precio


def interpolar(x, puntos):
    """Interpola linealmente en una lista [(x, y), ...] ordenada por x."""
    if x <= puntos[0][0]:
        return puntos[0][1]
    for (x1, y1), (x2, y2) in zip(puntos, puntos[1:]):
        if x <= x2:
            return y1 + (y2 - y1) * (x - x1) / (x2 - x1)
    return puntos[-1][1]


def senales_estafa(a):
    """Devuelve (descartar, puntos, motivos) según el texto del anuncio."""
    texto_original = f"{a.titulo} {a.descripcion}"
    texto = normalizar(texto_original)
    motivos, puntos = [], 0.0
    for p in ESTAFA_DESCARTA:
        if contiene_palabra(texto, p):
            return True, 0, [f"el anuncio dice «{'1:1' if p == '1 1' else p}»"]
    if RE_TELEFONO.search(texto_original) or RE_EMAIL.search(texto_original):
        return True, 0, ["pone teléfono o correo para contactar fuera de la app"]
    for p, pts in ESTAFA_PUNTOS.items():
        if pts and contiene_palabra(texto, p):
            puntos += pts
            motivos.append(p)
    return False, puntos, motivos


def puntuar_reglas(a, b):
    """Nota de 1 a 10 sin IA: margen de beneficio + batería + palabras + envío/ciudad."""
    mediana = MERCADO.mediana(a.modelo, a.almacenamiento) if MERCADO else MERCADO_INICIAL.get(a.modelo)
    if not mediana:
        return None
    real = REVENTA_REAL.get(f"{a.modelo}|{a.almacenamiento}") or REVENTA_REAL.get(a.modelo)
    a.venta = real if real else round(mediana * FACTOR_PRECIO_VENTA)
    proporcion = a.precio / mediana
    if proporcion < PRECIO_SOSPECHOSO:
        return None  # demasiado barato para ser verdad
    coste = coste_total(a)
    margen = (a.venta - coste) / coste if coste else 0
    # Escala: a precio de mercado (~10 % de margen) sale un 5; un buen chollo, 7-8; un chollazo, 9-10.
    # El precio por sí solo da como mucho un 9: el resto lo ganan batería, estado y fotos.
    nota = interpolar(margen, [(-0.10, 1.0), (0.0, 3.0), (0.10, 5.0), (0.20, 6.5), (0.30, 7.5),
                               (0.45, 8.5), (0.60, 9.0)])
    a.positivos, a.negativos = [], []
    texto = normalizar(a.titulo + " " + a.descripcion)
    if proporcion < PRECIO_RARO:
        nota -= 1.5
        a.negativos.append(f"Precio sospechoso ({proporcion:.0%} del mercado)")
    # Dónde está y si se puede enviar
    if a.plataforma == "Wallapop":
        if a.distancia_km is not None and a.distancia_km <= RADIO_LOCAL_KM:
            nota += PUNTOS_EN_MI_CIUDAD
            a.positivos.append(f"En {CIUDAD} ({a.distancia_km:.0f} km)")
        elif a.envio:
            nota += PUNTOS_WALLAPOP_CON_ENVIO
            a.positivos.append("Envío activado")
        else:
            nota += PUNTOS_WALLAPOP_SIN_ENVIO_LEJOS
            lejos = f" y a {a.distancia_km:.0f} km" if a.distancia_km is not None else ""
            a.negativos.append(f"Sin envío{lejos}")
        if a.garantia:
            nota += PUNTOS_GARANTIA_WALLAPOP
            a.positivos.append("Con garantía")
    elif a.plataforma == "Vinted":
        nota += PUNTOS_VINTED_ADMITE_OFERTAS
        if (a.estrellas or 0) >= 4.8 and (a.valoraciones or 0) >= 20:
            nota += PUNTOS_VENDEDOR_TOP
            a.positivos.append(f"Vendedor top ({a.estrellas:.1f}★, {a.valoraciones})")
    # ¿Se puede regatear?
    if any(contiene_palabra(texto, p) for p in PALABRAS_PRECIO_FIJO):
        nota += PUNTOS_PRECIO_FIJO
        a.negativos.append("Precio fijo")
    elif any(contiene_palabra(texto, p) for p in PALABRAS_NEGOCIABLE):
        nota += PUNTOS_NEGOCIABLE
        a.positivos.append("Negociable")
    elif a.plataforma == "Vinted":
        a.positivos.append("Admite ofertas")
    for palabra, puntos in PALABRAS_PUNTOS.items():
        if contiene_palabra(texto, palabra):
            nota += puntos
            (a.positivos if puntos > 0 else a.negativos).append(palabra)
    _, puntos_estafa, motivos_estafa = senales_estafa(a)
    if motivos_estafa:
        nota += puntos_estafa
        a.negativos.append("Ojo: " + ", ".join(motivos_estafa[:3]))
    if b.get("bateria"):
        a.bateria = leer_bateria(a.titulo + " " + a.descripcion)
        extra, motivo = ajuste_bateria(a.bateria)
        nota += extra
        if motivo:
            (a.positivos if extra > 0 else a.negativos).append(motivo)
    # Vinted mezcla anuncios de otros países: envío más caro y lento, peor para reclamar
    if a.plataforma == "Vinted" and sum(contiene_palabra(texto, p) for p in PALABRAS_EXTRANJERO) >= 1:
        nota -= 0.7
        a.negativos.append("parece de otro país")
    if a.estado:
        e = plegar(a.estado)
        if "nuevo" in e:
            nota += 0.4
        elif "satisfactorio" in e:
            nota -= 0.6
    a.nota_reglas = round(max(1.0, min(10.0, nota)), 1)
    a.nota = a.nota_reglas
    return a.nota


# ------------------------------ IA (Gemini) --------------------------

class ContadorIA:
    def __init__(self):
        self.dia = ahora().date()
        self.usados = 0
        self.pausa_hasta = 0.0
        self.ultimo = 0.0

    def disponible(self):
        if not GEMINI_API_KEY:
            return False
        if ahora().date() != self.dia:
            self.dia, self.usados = ahora().date(), 0
        return self.usados < MAX_ANALISIS_IA_POR_DIA and time.time() >= self.pausa_hasta


IA = ContadorIA()

PROMPT_IA = """Eres un experto en compraventa de electrónica de segunda mano en España.
Analiza este anuncio de "{producto}" que alguien quiere comprar para revender.

Título: {titulo}
Precio: {precio:.0f} € ({plataforma}). Precio normal de este modelo hoy en Wallapop: unos {mercado} €.
Estado declarado: {estado}
Descripción: {descripcion}

Mira con atención las fotos adjuntas:
- desperfectos. Revisa CADA foto con lupa: pantalla (rayas, grietas, manchas, píxeles), bordes y
  esquinas del marco (golpes, picotazos, desconchones, pintura pelada), cristal trasero
  (grietas, rayas), lentes de la cámara (rayas, cristal roto). Un móvil con picotazos o arañazos
  visibles vale bastante menos al revender: no lo describas como "buen estado".
- capturas de pantalla con la salud de la batería u otros datos
- señales de estafa: fotos de catálogo o sacadas de internet, producto distinto al anunciado,
  precio absurdo, pide pagar fuera de la plataforma
- si el producto parece realmente el modelo anunciado. Guía de cámaras traseras:
  iPhone 14/15/16/17 normal y Plus = 2 cámaras; 14/15/16/17 Pro y Pro Max = 3 cámaras
  en triángulo; 16e y 17 Air = 1 cámara. Si en las fotos se ve un número de cámaras que no
  corresponde al modelo anunciado, el anuncio engaña.

Lee la descripción con ojo de detective. Señales de estafa típicas en España: pedir WhatsApp,
Bizum, transferencia o pagar fuera de la app; prisa exagerada; "regalo no deseado" o "sin estrenar"
con un precio muy bajo; no querer dar el IMEI ni más fotos; fotos de catálogo o de otro móvil;
texto copiado o traducido raro; vendedor que dice estar fuera de España; contradicciones entre
el texto y las fotos (capacidad, color, estado). Un anuncio normal y detallado es buena señal.

El precio ya lo valora otro sistema con datos actuales: NO opines sobre si el precio es alto o bajo
y NO pongas alertas por el precio. Tampoco pongas alertas solo porque falte una foto concreta.

Responde SOLO con un JSON con esta forma exacta:
{{"nota_estado": número del 1 al 10 (10 = impecable y anuncio fiable; 1 = muy dañado o probable estafa),
  "modelo_coincide": true, false o null (false solo si las fotos muestran claramente otro modelo),
  "bateria": número entero o null (solo si aparece en el texto o en una captura),
  "danos": "ninguno", "leves", "moderados" o "graves"
     (leves = marcas pequeñas que casi no se ven; moderados = arañazos o picotazos que se ven
      a simple vista; graves = grietas, cristal roto, golpes fuertes o abolladuras),
  "desperfectos": [frases muy cortas, una por desperfecto, diciendo dónde está],
  "estafa": "baja", "media" o "alta" (riesgo de que el anuncio sea una estafa),
  "motivo_estafa": "frase corta con lo que te hace sospechar, o vacío si el riesgo es bajo",
  "alertas": [frases muy cortas sobre estafa o problemas graves; vacío si no hay],
  "resumen": "una frase corta en español"}}"""


def descargar_foto(sesion, url):
    try:
        r = sesion.get(url, timeout=20)
        if r.status_code != 200 or len(r.content) > 4_000_000:
            return None
        tipo = (r.headers.get("content-type") or "").split(";")[0].strip()
        if not tipo.startswith("image/"):
            tipo = "image/webp" if ".webp" in url else "image/jpeg"
        return {"inline_data": {"mime_type": tipo, "data": base64.b64encode(r.content).decode()}}
    except Exception:
        return None


def analizar_con_ia(sesion, a, b):
    espera = SEGUNDOS_ENTRE_ANALISIS_IA - (time.time() - IA.ultimo)
    if espera > 0:
        time.sleep(espera)
    partes = [{"text": PROMPT_IA.format(
        producto=f"iPhone {a.modelo}", titulo=a.titulo, precio=a.precio, plataforma=a.plataforma,
        mercado=MERCADO.mediana(a.modelo, a.almacenamiento) if MERCADO else "?",
        estado=a.estado or "no indicado", descripcion=(a.descripcion or "sin descripción")[:2000])}]
    for url in a.fotos[:5]:
        foto = descargar_foto(sesion, url)
        if foto:
            partes.append(foto)
    cuerpo = {"contents": [{"parts": partes}],
              "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}}
    IA.ultimo = time.time()
    r = None
    for modelo in (GEMINI_MODELO, GEMINI_MODELO_RESERVA):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
        try:
            r = sesion.post(url, json=cuerpo, timeout=90,
                            headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"})
        except Exception as e:
            log(f"IA: no se pudo conectar ({e})")
            r = None
            continue
        IA.usados += 1
        if r.status_code not in (500, 503):  # 503 = saturado: probar el modelo de reserva
            break
    if r is None:
        return None
    if r.status_code == 429:
        IA.pausa_hasta = time.time() + 3600
        log("IA: límite gratuito alcanzado; sigo solo con reglas durante 1 hora.")
        return None
    if r.status_code != 200:
        log(f"IA: error {r.status_code}: {r.text[:200]}")
        if r.status_code in (400, 403, 404):
            IA.pausa_hasta = time.time() + 6 * 3600  # clave o modelo mal: no insistir
        return None
    try:
        texto = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        texto = texto.strip().removeprefix("```json").removeprefix("```").removesuffix("```")
        datos = json.loads(texto)
        datos["nota_estado"] = float(datos.get("nota_estado", 5))
        return datos
    except Exception as e:
        log(f"IA: respuesta no válida ({e})")
        return None


def combinar_con_ia(a, b, datos):
    a.ia = datos
    if datos.get("modelo_coincide") is False:
        a.nota = 1.0  # las fotos son de otro modelo: no se avisa
        a.negativos.append("Las fotos no son del modelo anunciado")
        return
    estafa = plegar(str(datos.get("estafa") or "")).strip()
    if estafa == "alta":
        a.nota = 1.0
        a.negativos.append("IA: riesgo alto de estafa" + (f" ({datos.get('motivo_estafa')})" if datos.get("motivo_estafa") else ""))
        return
    # Parte de la nota por reglas y la sube o baja según lo que la IA ve en las fotos
    nota = a.nota_reglas + (datos["nota_estado"] - 7) * 0.5
    danos = plegar(str(datos.get("danos") or "")).strip()
    if danos in PUNTOS_DANOS:
        nota += PUNTOS_DANOS[danos]
        if danos != "ninguno":
            a.negativos.append(f"Daños {danos} en las fotos")
        else:
            a.positivos.append("Sin daños visibles")
    if a.bateria is None and b.get("bateria") and isinstance(datos.get("bateria"), (int, float)):
        a.bateria = int(datos["bateria"])
        extra, motivo = ajuste_bateria(a.bateria)
        nota += extra
        if motivo:
            (a.positivos if extra > 0 else a.negativos).append(motivo + " (foto)")
    if datos.get("alertas"):
        nota -= 1.5
    if estafa == "media":
        nota -= 2.0
        a.negativos.append("IA: riesgo medio de estafa" + (f" ({datos.get('motivo_estafa')})" if datos.get("motivo_estafa") else ""))
    a.nota = round(max(1.0, min(10.0, nota)), 1)


# ----------------------------- Telegram ------------------------------

def etiqueta(nota):
    if nota >= 9.0:
        return "🔥🔥 CHOLLAZO"
    if nota >= 8.0:
        return "🔥 CHOLLO"
    return "👍 Buena compra"


def mensaje(a, b):
    coste = coste_total(a)
    e = html.escape
    lineas = [
        f"<b>{etiqueta(a.nota)} · {a.nota:.1f}/10 · iPhone {e(a.modelo.title())}"
        + (f" {a.almacenamiento.upper() if a.almacenamiento == '1tb' else a.almacenamiento + ' GB'}"
           if a.almacenamiento else "") + "</b>",
        e(a.titulo[:120]),
        "",
        f"💶 <b>{a.precio:.0f} €</b> en {a.plataforma}"
        + (f" (≈{coste:.0f} € con protección y envío)" if a.plataforma == "Vinted" else ""),
        f"📈 Beneficio estimado: ~{a.venta - coste:.0f} € (se vende por unos {a.venta:.0f} €)",
        f"💬 Ofrécele <b>{precio_oferta(a.precio, a.venta / FACTOR_PRECIO_VENTA):.0f} €</b> → ganarías "
        f"~{a.venta - coste_con_envio(precio_oferta(a.precio, a.venta / FACTOR_PRECIO_VENTA), a.plataforma):.0f} €"
        f" · no pagues más de <b>{precio_maximo(a.venta, a.plataforma)} €</b>",
    ]
    if a.estado:
        lineas.append(f"🏷️ Estado: {e(a.estado)}")
    if a.valoraciones is not None:
        lineas.append(f"⭐ Vendedor: {a.estrellas:.1f}/5 ({a.valoraciones} valoraciones)")
    if a.lugar:
        lineas.append(f"📍 {e(a.lugar)}")
    if a.positivos:
        lineas.append("✅ " + e(" · ".join(a.positivos[:5])))
    if a.negativos:
        lineas.append("⚠️ " + e(" · ".join(a.negativos[:5])))
    if a.ia:
        d = a.ia.get("desperfectos") or []
        al = a.ia.get("alertas") or []
        if d:
            lineas.append("🔍 Fotos: " + e(", ".join(map(str, d[:4]))))
        if al:
            lineas.append("🚨 " + e(", ".join(map(str, al[:3]))))
        if a.ia.get("resumen"):
            lineas.append("🤖 " + e(str(a.ia["resumen"])[:160]))
        if plegar(str(a.ia.get("estafa") or "")) == "baja":
            lineas.append("🛡️ Riesgo de estafa: bajo")
    else:
        lineas.append("🤖 Sin análisis de fotos (solo reglas)")
    lineas += ["", f'<a href="{e(a.url)}">Abrir anuncio</a>']
    return "\n".join(lineas)


def telegram(sesion, texto, foto=None):
    if not TELEGRAM_TOKEN or not TELEGRAM_CHAT_ID:
        log("Telegram sin configurar: aviso solo en pantalla.\n" + re.sub(r"<[^>]+>", "", texto))
        return False
    base = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"
    try:
        if foto and len(texto) <= 1024:
            r = sesion.post(base + "/sendPhoto", timeout=25, data={
                "chat_id": TELEGRAM_CHAT_ID, "photo": foto, "caption": texto, "parse_mode": "HTML"})
            if r.status_code == 200:
                return True
        r = sesion.post(base + "/sendMessage", timeout=25, data={
            "chat_id": TELEGRAM_CHAT_ID, "text": texto, "parse_mode": "HTML",
            "disable_web_page_preview": "false"})
        if r.status_code != 200:
            log(f"Telegram falló ({r.status_code}): {r.text[:200]}")
        return r.status_code == 200
    except Exception as e:
        log(f"No se pudo enviar a Telegram: {e}")
        return False


def mostrar_chat_id():
    if not TELEGRAM_TOKEN:
        print("Primero pon el token de tu bot en claves.env (TELEGRAM_TOKEN=...).")
        return
    r = nueva_sesion().get(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates", timeout=25)
    chats = {}
    for upd in r.json().get("result", []):
        chat = (upd.get("message") or {}).get("chat") or {}
        if chat.get("id"):
            chats[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
    if not chats:
        print("No hay mensajes. Escribe algo a tu bot en Telegram y vuelve a ejecutar esto.")
    for cid, nombre in chats.items():
        print(f"chat_id: {cid}   ({nombre})")


# ------------------------- Memoria y ranking -------------------------

def leer_json(ruta, defecto):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return defecto


def guardar_json(ruta, datos):
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    tmp.replace(ruta)


def apuntar_del_dia(a, b):
    hoy = ahora().date().isoformat()
    dia = leer_json(ARCHIVO_DIA, {})
    if dia.get("fecha") != hoy:
        dia = {"fecha": hoy, "resumen_enviado": False, "anuncios": []}
    dia["anuncios"].append({"nota": a.nota, "producto": f"iPhone {a.modelo}", "titulo": a.titulo[:80],
                            "precio": a.precio, "plataforma": a.plataforma, "url": a.url})
    guardar_json(ARCHIVO_DIA, dia)


def resumen_diario(sesion):
    if HORA_RESUMEN_DIARIO is None or ahora().hour < HORA_RESUMEN_DIARIO:
        return
    dia = leer_json(ARCHIVO_DIA, {})
    hoy = ahora().date().isoformat()
    if dia.get("fecha") != hoy:
        dia = {"fecha": hoy, "resumen_enviado": False, "anuncios": []}
    if dia.get("resumen_enviado"):
        return
    mejores = sorted(dia["anuncios"], key=lambda x: x["nota"], reverse=True)[:10]
    if mejores:
        lineas = [f"<b>🏆 Ranking de hoy ({len(dia['anuncios'])} avisos)</b>", ""]
        for i, x in enumerate(mejores, 1):
            lineas.append(f'{i}. <b>{x["nota"]:.1f}</b> · {html.escape(x["producto"])} · '
                          f'{x["precio"]:.0f} € ({x["plataforma"]}) · '
                          f'<a href="{html.escape(x["url"])}">ver</a>')
        lineas += ["", "Ojo: los mejores pueden estar ya vendidos."]
    else:
        lineas = ["🏆 Hoy no ha salido ningún anuncio con nota suficiente."]
    telegram(sesion, "\n".join(lineas))
    dia["resumen_enviado"] = True
    guardar_json(ARCHIVO_DIA, dia)


# ----------------------- Registro de analizados ----------------------

def registrar(a):
    """Guarda cada anuncio evaluado (avisado o no) para poder revisarlo en GitHub."""
    registro = leer_json(ARCHIVO_REGISTRO, [])
    ia = a.ia or {}
    registro.insert(0, {
        "hora": ahora().strftime("%d/%m %H:%M"),
        "modelo": f"iPhone {a.modelo or '?'}" + (f" {a.almacenamiento}" if a.almacenamiento else ""),
        "precio": round(a.precio), "plataforma": a.plataforma,
        "vendedor": f"{a.estrellas:.1f}★ ({a.valoraciones})" if a.valoraciones is not None else "",
        "nota": a.nota if a.motivo and not a.motivo.startswith(("Vendedor", "Descartado", "Precio")) else None,
        "danos": ia.get("danos", ""),
        "ia": "; ".join(map(str, (ia.get("desperfectos") or [])[:3])) or str(ia.get("resumen", ""))[:80],
        "motivo": a.motivo, "url": a.url,
    })
    registro = registro[:MAX_REGISTRO]
    guardar_json(ARCHIVO_REGISTRO, registro)
    filas = ["# Anuncios analizados por el bot", "",
             f"Los últimos {len(registro)}, el más reciente arriba. Nota mínima para avisar: {NOTA_MINIMA_AVISO:g}.", "",
             "| Hora | iPhone | Precio | Vendedor | Nota | Daños | Lo que vio la IA | Resultado | Anuncio |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in registro:
        celda = lambda x: str(x).replace("|", "/").replace("\n", " ")
        nota = f"{r['nota']:.1f}" if isinstance(r.get("nota"), (int, float)) else "—"
        filas.append(f"| {r['hora']} | {celda(r['modelo'])} | {r['precio']} € ({r['plataforma']}) | "
                     f"{celda(r['vendedor'])} | {nota} | {celda(r['danos'])} | {celda(r['ia'])} | "
                     f"{celda(r['motivo'])} | [ver]({r['url']}) |")
    ARCHIVO_REGISTRO_MD.write_text("\n".join(filas) + "\n", encoding="utf-8")


# --------------------------- Web en directo --------------------------

class Web:
    """Guarda todos los iPhone vistos para la tabla en directo (web.json) y el precio habitual."""

    def __init__(self):
        datos = leer_json(ARCHIVO_WEB, {})
        self.items = {x["id"]: x for x in datos.get("anuncios", [])}
        self.precios = leer_json(ARCHIVO_PRECIOS, {})  # "15 pro|128" -> [[segundos, precio], ...]

    def habitual(self, modelo, alm):
        """Mediana de Vinted (7 días) sin los precios absurdos de estafas y rotos."""
        from statistics import median
        mercado = MERCADO.mediana(modelo, alm) if MERCADO else MERCADO_INICIAL.get(modelo)
        for clave in ([f"{modelo}|{alm}"] if alm else []) + [modelo]:
            valores = [p for _, p in self.precios.get(clave, [])]
            if mercado:  # fuera lo que cueste menos de la mitad del precio de mercado
                valores = [p for p in valores if p >= mercado * 0.5]
            if len(valores) >= 5:
                valores.sort()
                corte = len(valores) // 10  # quita el 10 % más barato y el 10 % más caro
                valores = valores[corte:len(valores) - corte] or valores
                return round(median(valores)), clave
        return (round(mercado), "mercado") if mercado else (None, None)

    def anadir(self, a):
        modelo = a.modelo or detectar_modelo(a.titulo)
        if not modelo or modelo.split()[0].rstrip("e") not in GENERACIONES_WEB:
            return
        if not (WEB_PRECIO_MIN <= a.precio <= WEB_PRECIO_MAX) or es_accesorio(a.titulo):
            return
        alm = a.almacenamiento or detectar_almacenamiento(a.titulo)
        pieza = es_pieza(a.titulo) or descartado_por_texto(a)
        habitual, _ = self.habitual(modelo, alm)
        if not pieza:  # las piezas y los rotos no cuentan para el precio habitual
            ahora_s = int(time.time())
            for clave in ([f"{modelo}|{alm}"] if alm else []) + [modelo]:
                self.precios.setdefault(clave, []).append([ahora_s, a.precio])
        variacion = round((a.precio - habitual) / habitual * 100, 1) if habitual else None
        self.items[a.id] = {
            "id": a.id, "t": int(time.time()), "plataforma": a.plataforma,
            "modelo": modelo, "alm": alm, "titulo": a.titulo[:90], "precio": a.precio,
            "total": a.precio_total, "habitual": habitual, "variacion": variacion,
            "estado": a.estado, "foto": a.fotos[0] if a.fotos else None, "url": a.url,
            "pieza": pieza, "sospechoso": bool(variacion is not None and variacion <= -45 and not pieza),
            "estafa": ("Posible estafa: " + senales_estafa(a)[2][0]) if senales_estafa(a)[0] else "",
            "nota": None, "motivo": "", "vendedor": "",
        }

    def actualizar(self, a):
        x = self.items.get(a.id)
        if not x:
            return
        if a.nota and a.motivo and not a.motivo.startswith(("Vendedor", "Descartado", "Precio")):
            x["nota"] = a.nota
        x["motivo"] = a.motivo
        if a.valoraciones is not None:
            x["vendedor"] = f"{a.estrellas:.1f}★ ({a.valoraciones})"
        if a.ia and a.ia.get("danos"):
            x["danos"] = a.ia.get("danos")
        if (a.motivo or "").startswith("Posible estafa"):
            x["estafa"] = a.motivo

    def guardar(self):
        ahora_s = time.time()
        corte = ahora_s - WEB_HORAS * 3600
        anuncios = sorted((x for x in self.items.values() if x["t"] >= corte),
                          key=lambda x: x["t"], reverse=True)[:WEB_MAX_ANUNCIOS]
        corte_precios = ahora_s - DIAS_PRECIO_HABITUAL * 86400
        for clave in list(self.precios):
            v = [e for e in self.precios[clave] if e[0] >= corte_precios][-400:]
            if v:
                self.precios[clave] = v
            else:
                del self.precios[clave]
        # recalcula precio habitual y rebaja con los datos más recientes
        for x in anuncios:
            if not x.get("estafa"):
                senal = senales_estafa(Anuncio(id="", plataforma="", titulo=x["titulo"], precio=0, url=""))
                if senal[0]:
                    x["estafa"] = "Posible estafa: " + senal[2][0]
            habitual, _ = self.habitual(x["modelo"], x.get("alm"))
            x["habitual"] = habitual
            x["variacion"] = round((x["precio"] - habitual) / habitual * 100, 1) if habitual else None
            x["sospechoso"] = bool(x["variacion"] is not None and x["variacion"] <= -45 and not x["pieza"])
            if habitual and not x["pieza"] and not x["sospechoso"] and not x.get("estafa"):
                # precio para revender rápido: un poco por debajo del habitual, redondeado a 5 €
                reventa = int(round(habitual * FACTOR_REVENTA_MIN / 5) * 5)
                x["reventa_max"] = int(round(habitual * FACTOR_REVENTA_MAX / 5) * 5)
                real = REVENTA_REAL.get(f'{x["modelo"]}|{x.get("alm")}') or REVENTA_REAL.get(x["modelo"])
                if real:  # nunca por encima de lo que se vende de verdad en Wallapop
                    reventa = min(reventa, int(round(real / 5) * 5))
                    x["reventa_max"] = max(reventa, min(x["reventa_max"], int(round(real * 1.03 / 5) * 5)))
                if x["plataforma"] == "Vinted":
                    coste = (x.get("total") or x["precio"] * (1 + VINTED_PROTECCION_PCT) + VINTED_PROTECCION_FIJA) + VINTED_ENVIO
                else:
                    coste = x["precio"]
                x["reventa"], x["ganancia"] = reventa, round(reventa - coste)
                oferta = precio_oferta(x["precio"], habitual)
                x["oferta"] = oferta
                x["ganancia_oferta"] = round(reventa - coste_con_envio(oferta, x["plataforma"]))
                x["maximo"] = precio_maximo(reventa, x["plataforma"])
            else:
                x["reventa"] = x["reventa_max"] = x["ganancia"] = x["oferta"] = None
                x["ganancia_oferta"] = x["maximo"] = None
        series = {k: [p for _, p in v[-20:]] for k, v in self.precios.items() if "|" not in k}
        dia = [x for x in anuncios if x["t"] >= ahora_s - 86400 and not x["pieza"]]
        guardar_json(ARCHIVO_WEB, {
            "actualizado": ahora().isoformat(timespec="seconds"),
            "resumen": {"ultimas_24h": len(dia), "ganancia_minima": GANANCIA_MINIMA,
                        "rebajados_15": sum(1 for x in dia if (x["variacion"] or 0) <= -15),
                        "minutos_entre_rondas": 5},
            "series": series, "anuncios": anuncios})
        guardar_json(ARCHIVO_PRECIOS, self.precios)


WEB = None  # se crea en main() si WEB_ACTIVA


# ---------------------------- Bucle principal ------------------------

def evaluar(sesion, a, b):
    """Completa, puntúa y (si merece la pena) analiza con IA un anuncio. Devuelve la nota."""
    if a.plataforma == "Vinted":
        completar_vinted(sesion, a)
        time.sleep(random.uniform(1.5, 3))
        if descartado_por_texto(a):
            a.motivo = "Descartado por la descripción (roto, piezas...)"
            return None
    descartar, _, motivos = senales_estafa(a)
    if descartar:
        a.motivo = "Posible estafa: " + motivos[0]
        return None
    if a.plataforma == "Vinted":
        if a.valoraciones is not None and a.valoraciones < MIN_VALORACIONES:
            a.motivo = f"Vendedor con pocas valoraciones ({a.valoraciones})"
            return None
        if a.estrellas is not None and a.valoraciones and a.estrellas < MIN_ESTRELLAS:
            a.motivo = f"Vendedor mal valorado ({a.estrellas:.1f}★)"
            return None
    if puntuar_reglas(a, b) is None:
        a.motivo = "Precio sospechosamente bajo o modelo sin precio de mercado"
        return None
    if a.nota_reglas >= NOTA_PARA_ANALIZAR_CON_IA and IA.disponible():
        datos = analizar_con_ia(sesion, a, b)
        if datos:
            combinar_con_ia(a, b, datos)
    ganancia_oferta = a.venta - coste_con_envio(precio_oferta(a.precio, a.venta / FACTOR_PRECIO_VENTA), a.plataforma)
    if ganancia_oferta < GANANCIA_MINIMA:
        a.nota = min(a.nota, NOTA_MINIMA_AVISO - 0.1)
        a.motivo = f"Ganancia ofertando ~{ganancia_oferta:.0f} € (menos de {GANANCIA_MINIMA} €)"
        return a.nota
    if a.ia is None and a.nota_reglas < NOTA_MINIMA_SIN_IA:
        # sin revisar las fotos no nos fiamos: no llega a aviso
        a.nota = min(a.nota, NOTA_MINIMA_AVISO - 0.1)
        a.motivo = "La IA no pudo mirar las fotos" if a.nota_reglas >= NOTA_PARA_ANALIZAR_CON_IA \
            else "Poco margen o mala descripción (nota baja por reglas)"
    elif a.nota >= NOTA_MINIMA_AVISO:
        a.motivo = "✅ AVISADO"
    elif a.ia and plegar(str(a.ia.get("danos") or "")) in ("moderados", "graves"):
        a.motivo = "Daños en las fotos"
    elif a.ia and a.ia.get("modelo_coincide") is False:
        a.motivo = "Las fotos no son del modelo anunciado"
    elif a.ia and plegar(str(a.ia.get("estafa") or "")) in ("alta", "media"):
        a.motivo = f"Posible estafa según la IA: {a.ia.get('motivo_estafa') or 'riesgo ' + str(a.ia.get('estafa'))}"
    else:
        a.motivo = "Nota final por debajo del mínimo"
    return a.nota


ESTADO_WEBS = {"bloqueadas": set()}


def ronda(sesion, vistos_set, avisar=True, evaluar_nuevos=True, max_por_busqueda=None):
    """Revisa todas las búsquedas. Devuelve [(anuncio, búsqueda)] evaluados."""
    resultados = []
    fuentes = []
    if USAR_WALLAPOP:
        fuentes.append(("Wallapop", buscar_wallapop))
    if USAR_VINTED:
        fuentes.append(("Vinted", buscar_vinted))
    bloqueadas = set()
    for b in BUSQUEDAS:
        for nombre, buscar in fuentes:
            if nombre in bloqueadas:
                continue
            try:
                anuncios = buscar(sesion, b)
            except Bloqueado as e:
                log(f"{e}: salto {nombre} en esta ronda y sigo con lo demás.")
                bloqueadas.add(nombre)
                continue
            except Exception as e:
                log(f"{nombre} / {b['nombre']}: error ({e})")
                continue
            evaluados_aqui = 0
            for a in anuncios:
                if max_por_busqueda and evaluados_aqui >= max_por_busqueda:
                    break
                if a.id in vistos_set:
                    continue
                vistos_set.add(a.id)
                if WEB is not None:
                    try:
                        WEB.anadir(a)
                    except Exception as e:
                        log(f"Web: no se pudo añadir {a.url}: {e}")
                if not evaluar_nuevos or not encaja(a, b):
                    continue
                evaluados_aqui += 1
                try:
                    nota = evaluar(sesion, a, b)
                except Bloqueado as e:
                    log(f"{e}: salto {nombre} en esta ronda.")
                    vistos_set.discard(a.id)  # se volverá a mirar en la próxima ronda
                    bloqueadas.add(nombre)
                    break
                except Exception as e:
                    log(f"Error evaluando {a.url}: {e}")
                    continue
                if avisar:
                    try:
                        registrar(a)
                    except Exception as e:
                        log(f"No se pudo guardar el registro: {e}")
                if WEB is not None:
                    WEB.actualizar(a)
                if nota is None:
                    continue
                resultados.append((a, b))
                if avisar and nota >= NOTA_MINIMA_AVISO:
                    telegram(sesion, mensaje(a, b), a.fotos[0] if a.fotos else None)
                    apuntar_del_dia(a, b)
                    log(f"Aviso: {nota:.1f} · iPhone {a.modelo} · {a.precio:.0f} € · {a.url}")
            time.sleep(random.uniform(0.5, 1.5))
    ESTADO_WEBS["bloqueadas"] = bloqueadas
    if fuentes and bloqueadas >= {n for n, _ in fuentes}:
        raise Bloqueado("Todas las webs han bloqueado al bot")
    return resultados


def una_ronda(sesion):
    """Modo GitHub Actions: una sola ronda, guarda la memoria y termina."""
    estado_ia = leer_json(ARCHIVO_IA, {})
    if estado_ia.get("fecha") == ahora().date().isoformat():
        IA.usados = estado_ia.get("usados", 0)
    IA.pausa_hasta = estado_ia.get("pausa_hasta", 0)

    vistos = leer_json(ARCHIVO_VISTOS, None)
    vistos_set = set(vistos or [])
    try:
        if vistos is None:
            log("Primera ejecución: memorizando los anuncios actuales (no se avisan)...")
            ronda(sesion, vistos_set, avisar=False, evaluar_nuevos=False)
            guardar_json(ARCHIVO_VISTOS, list(vistos_set))
            webs = [n for n, activa in (("Wallapop", USAR_WALLAPOP), ("Vinted", USAR_VINTED))
                    if activa and n not in ESTADO_WEBS["bloqueadas"]]
            bloq = sorted(ESTADO_WEBS["bloqueadas"])
            telegram(sesion, "🤖 Bot de chollos en marcha en GitHub. Reviso cada 5–20 min y te aviso "
                             f"de los iPhone nuevos con nota ≥ {NOTA_MINIMA_AVISO:g}/10.\n"
                             f"✅ Funciona: {', '.join(webs) or 'ninguna'}"
                             + (f"\n⛔ Me bloquea: {', '.join(bloq)}" if bloq else ""))
            return
        antes = set(vistos_set)
        res = ronda(sesion, vistos_set)
        orden = vistos + [i for i in vistos_set if i not in antes]
        guardar_json(ARCHIVO_VISTOS, orden[-MAX_VISTOS:])
        avisos = sum(1 for a, _ in res if a.nota >= NOTA_MINIMA_AVISO)
        log(f"Ronda hecha: {len(res)} nuevos evaluados, {avisos} avisos. IA hoy: {IA.usados}.")
        resumen_diario(sesion)
        if USAR_WALLAPOP and MERCADO.caducado():
            MERCADO.actualizar(sesion)
    except Bloqueado as e:
        log(f"{e}. Lo intento en la próxima ronda.")
    finally:
        guardar_json(ARCHIVO_IA, {"fecha": ahora().date().isoformat(), "usados": IA.usados,
                                  "pausa_hasta": IA.pausa_hasta})
        if WEB is not None:
            WEB.guardar()


def main():
    if "--chatid" in sys.argv:
        mostrar_chat_id()
        return

    sesion = nueva_sesion()
    if not USA_CURL_CFFI:
        log("Aviso: instala curl_cffi (pip install curl_cffi) para que te bloqueen menos.")
    if not GEMINI_API_KEY:
        log("Sin GEMINI_API_KEY: puntúo solo con reglas, sin mirar las fotos.")
    if USAR_VINTED:
        try:
            preparar_vinted(sesion)
        except Exception as e:
            log(f"No se pudo abrir Vinted: {e}")

    global MERCADO, WEB
    MERCADO = Mercado()
    if WEB_ACTIVA:
        WEB = Web()
    if USAR_WALLAPOP and MERCADO.caducado():
        log("Estudiando precios de mercado en Wallapop (1-2 min)...")
        MERCADO.actualizar(sesion)

    if "--prueba" in sys.argv:
        telegram(sesion, "✅ Prueba del bot de chollos: Telegram funciona.")
        global MAX_ANALISIS_IA_POR_DIA
        MAX_ANALISIS_IA_POR_DIA = min(MAX_ANALISIS_IA_POR_DIA, 3)  # en la prueba, pocas llamadas a la IA
        res = ronda(sesion, set(), avisar=False, max_por_busqueda=4)
        res.sort(key=lambda x: x[0].nota, reverse=True)
        log(f"Prueba terminada: {len(res)} anuncios evaluados. Los 10 mejores ahora mismo:")
        for a, b in res[:10]:
            ia = " +IA" if a.ia else ""
            log(f"  {a.nota:4.1f}{ia} | iPhone {a.modelo} | {a.plataforma} | {a.precio:.0f} € | "
                f"{a.titulo[:45]} | {a.url}")
        if res:
            print("\nAsí se vería el primer aviso:\n" + re.sub(r"<[^>]+>", "", mensaje(*res[0])))
        return

    if "--una-ronda" in sys.argv:
        una_ronda(sesion)
        return

    vistos = leer_json(ARCHIVO_VISTOS, None)
    vistos_set = set(vistos or [])
    if vistos is None:
        log("Primera ejecución: memorizando los anuncios actuales (no se avisan)...")
        ronda(sesion, vistos_set, avisar=False, evaluar_nuevos=False)
        guardar_json(ARCHIVO_VISTOS, list(vistos_set))
        telegram(sesion, f"🤖 Bot de chollos en marcha. Vigilo {len(BUSQUEDAS)} búsquedas cada "
                         f"{MINUTOS_ENTRE_RONDAS} min y te aviso de los anuncios nuevos con nota "
                         f"≥ {NOTA_MINIMA_AVISO:g}/10.")
    orden = list(vistos or vistos_set)

    espera_extra = 0
    while True:
        try:
            antes = set(vistos_set)
            res = ronda(sesion, vistos_set)
            orden += [i for i in vistos_set if i not in antes]
            orden = orden[-MAX_VISTOS:]
            vistos_set = set(orden)
            guardar_json(ARCHIVO_VISTOS, orden)
            if WEB is not None:
                WEB.guardar()
            avisos = sum(1 for a, _ in res if a.nota >= NOTA_MINIMA_AVISO)
            log(f"Ronda hecha: {len(res)} nuevos evaluados, {avisos} avisos. IA hoy: {IA.usados}.")
            resumen_diario(sesion)
            if MERCADO.caducado():
                MERCADO.actualizar(sesion)
            espera_extra = 0
        except Bloqueado as e:
            espera_extra = min(max(espera_extra * 2, 10), 60)
            log(f"{e}. Pauso {espera_extra} min extra y renuevo la sesión.")
            sesion = nueva_sesion()
            try:
                preparar_vinted(sesion)
            except Exception:
                pass
        except KeyboardInterrupt:
            raise
        except Exception as e:
            log(f"Error inesperado: {e}")
        time.sleep((MINUTOS_ENTRE_RONDAS + espera_extra + random.uniform(0, 1.5)) * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Bot detenido.")
