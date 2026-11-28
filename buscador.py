import json, os, re, sys, time, traceback
from urllib.parse import quote
import requests

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
MANUAL = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"

# =====================================================================
#  QUÉ BUSCAR  (puedes agregar o quitar palabras o categorías)
#  "descuento" = % mínimo bajo el precio normal para avisarte.
#  En ropa y maquillaje los descuentos grandes son comunes, por eso
#  la exigencia es más alta: así solo te llegan los realmente raros.
# =====================================================================
CATEGORIAS = {
    "Vestuario mujer": {"descuento": 75, "palabras": [
        "jeans mujer", "chaqueta mujer", "blazer mujer"]},
    "Zapatillas mujer": {"descuento": 70, "palabras": [
        "zapatillas mujer", "zapatillas nike mujer", "zapatillas adidas mujer",
        "zapatillas new balance mujer", "zapatillas puma mujer"]},
    "Carteras y accesorios": {"descuento": 70, "palabras": [
        "cartera", "bolso mujer", "mochila mujer", "billetera mujer",
        "aros", "collar"]},
    "Decoración": {"descuento": 70, "palabras": [
        "lampara", "espejo decorativo"]},
    "Maquillaje y belleza": {"descuento": 70, "palabras": [
        "maquillaje", "base de maquillaje", "labial", "mascara de pestañas",
        "paleta de sombras", "crema facial", "serum facial"]},
    "Tecnología": {"descuento": 60, "palabras": [
        "audifonos", "parlante bluetooth"]},
    "Hogar": {"descuento": 60, "palabras": [
        "velador", "escritorio", "ventilador"]},
    "Otros": {"descuento": 60, "palabras": [
        "secador"]},
}
PRECIO_MAXIMO = 25000  # solo te avisa de productos que cuesten esto o menos
PRECIO_MINIMO = 0      # súbelo (ej. 5000) si te llegan cosas muy baratas
PAGINAS = 4          # páginas revisadas por cada palabra
CAIDA_MINIMA = 40    # % de baja vs la revisión anterior (señal fuerte)
MAX_ALERTAS = 20     # máximo de alertas por tienda en cada revisión

EMOJI = {"falabella": "🟢", "mercadolibre": "🟡"}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-CL,es;q=0.9",
}


def telegram(texto):
    if not TOKEN or not CHAT_ID:
        print("Faltan los secretos de Telegram")
        return
    r = requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                      data={"chat_id": CHAT_ID, "text": texto[:4000]},
                      timeout=30)
    print("Telegram:", r.status_code, r.text[:200])


def a_numero(texto):
    if isinstance(texto, (int, float)):
        return int(texto)
    texto = str(texto or "").strip()
    if re.fullmatch(r"\d+\.\d{1,2}", texto):
        return int(float(texto))
    solo = re.sub(r"\D", "", texto.split(",")[0])
    return int(solo) if solo else None


# ---------------------------- Falabella ----------------------------

def falabella(termino, pagina):
    r = requests.get("https://www.falabella.com/falabella-cl/search",
                     params={"Ntt": termino, "page": pagina},
                     headers=HEADERS, timeout=30)
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>',
                  r.text, re.S)
    if not m:
        print(f"Falabella no respondió bien: '{termino}' "
              f"(código {r.status_code})")
        return []
    datos = json.loads(m.group(1))
    resultados = (datos.get("props", {}).get("pageProps", {})
                  .get("results", []) or [])
    productos = []
    for p in resultados:
        precios = {}
        for pr in p.get("prices", []) or []:
            valor = a_numero((pr.get("price") or [""])[0])
            if valor:
                precios[pr.get("type")] = valor
        actuales = [v for k, v in precios.items() if k != "cmrPrice"]
        if not actuales:
            continue
        productos.append({
            "id": f"falabella-{p.get('productId')}",
            "nombre": p.get("displayName", "Producto"),
            "precio": min(actuales),
            "normal": precios.get("normalPrice") or max(actuales),
            "url": p.get("url", ""),
        })
    return productos


# ------------- Lector genérico (para tiendas futuras) -------------

CLAVES_NOMBRE = ("name", "displayName", "productName", "title", "nombre")
CLAVES_URL = ("url", "link", "href", "productUrl", "pdpUrl", "slug")
CLAVES_ID = ("sku", "id", "productId", "partNumber", "skuId", "uniqueID")
PALABRAS_TARJETA = ("card", "cmr", "tarjeta", "ripley", "cencosud", "tc")


def jsons_de_pagina(html):
    bloques = re.findall(
        r'<script[^>]*type="application/(?:ld\+)?json"[^>]*>(.*?)</script>',
        html, re.S)
    bloques += re.findall(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    bloques += re.findall(
        r'window\.__[A-Z_]+__\s*=\s*(\{.*?\})\s*;?\s*</script>', html, re.S)
    datos = []
    for b in bloques:
        try:
            datos.append(json.loads(b.strip()))
        except Exception:
            pass
    return datos


def precios_de(obj, prefijo="", nivel=0):
    encontrados = {}
    if nivel > 2:
        return encontrados
    items = obj.items() if isinstance(obj, dict) else enumerate(obj)
    for k, v in items:
        clave = f"{prefijo}{k}".lower()
        if isinstance(v, (dict, list)):
            if any(w in clave for w in ("price", "precio", "offer")):
                encontrados.update(precios_de(v, clave + ".", nivel + 1))
        elif any(w in clave for w in ("price", "precio")) \
                and not any(w in clave for w in ("currency", "percent",
                                                 "discount", "valid")):
            n = a_numero(v)
            if n and 990 <= n <= 100_000_000:
                encontrados[clave] = n
    return encontrados


def buscar_productos(obj, tienda, salida, vistos):
    if isinstance(obj, dict):
        nombre = next((obj[k] for k in CLAVES_NOMBRE
                       if isinstance(obj.get(k), str)), None)
        if nombre and len(nombre.strip()) < 4:
            nombre = None
        precios = precios_de(obj) if nombre else {}
        if nombre and precios:
            normales = [v for k, v in precios.items()
                        if not any(w in k for w in PALABRAS_TARJETA)]
            if normales:
                url = next((obj[k] for k in CLAVES_URL
                            if isinstance(obj.get(k), str)), "")
                ident = next((str(obj[k]) for k in CLAVES_ID
                              if obj.get(k) not in (None, "")), url or nombre)
                clave = f"{tienda}-{ident}"
                if clave not in vistos:
                    vistos.add(clave)
                    salida.append({"id": clave, "nombre": nombre.strip(),
                                   "precio": min(normales),
                                   "normal": max(normales), "url": url})
                return
        for v in obj.values():
            buscar_productos(v, tienda, salida, vistos)
    elif isinstance(obj, list):
        for v in obj:
            buscar_productos(v, tienda, salida, vistos)


def lector_generico(tienda, url, params, base):
    r = requests.get(url, params=params, headers=HEADERS, timeout=30)
    if r.status_code != 200:
        print(f"{tienda} respondió código {r.status_code}")
        return []
    productos, vistos = [], set()
    for datos in jsons_de_pagina(r.text):
        buscar_productos(datos, tienda, productos, vistos)
    for p in productos:
        if p["url"] and not p["url"].startswith("http"):
            p["url"] = base + "/" + p["url"].lstrip("/")
    if not productos:
        print(f"{tienda}: no encontré productos en {r.url}")
    return productos


def mercadolibre(termino, pagina):
    limite = 50
    r = requests.get("https://api.mercadolibre.com/sites/MLC/search",
                     params={"q": termino, "offset": (pagina - 1) * limite,
                             "limit": limite},
                     headers={"User-Agent": HEADERS["User-Agent"]}, timeout=30)
    if r.status_code == 200:
        productos = []
        for p in r.json().get("results", []):
            precio = a_numero(p.get("price"))
            if not precio:
                continue
            productos.append({
                "id": f"mercadolibre-{p.get('id')}",
                "nombre": p.get("title", "Producto"),
                "precio": precio,
                "normal": a_numero(p.get("original_price")) or precio,
                "url": p.get("permalink", ""),
            })
        return productos
    print(f"Mercado Libre API respondió código {r.status_code}, "
          f"pruebo con la página web")
    desde = f"_Desde_{(pagina - 1) * 48 + 1}" if pagina > 1 else ""
    return lector_generico(
        "mercadolibre",
        f"https://listado.mercadolibre.cl/{quote(termino.replace(' ', '-'))}{desde}",
        None, "https://www.mercadolibre.cl")


TIENDAS = {"falabella": falabella, "mercadolibre": mercadolibre}
NOMBRES = {"falabella": "Falabella", "mercadolibre": "Mercado Libre"}


# ------------------------------ Lógica ------------------------------

def pesos(n):
    return "$" + f"{n:,}".replace(",", ".")


def revisar(tienda):
    lector = TIENDAS[tienda]
    nombre_tienda = NOMBRES.get(tienda, tienda.capitalize())
    emoji = EMOJI.get(tienda, "🛍️")
    archivo = f"precios-{tienda}.json"

    historial = {}
    for ruta in (archivo, "precios.json" if tienda == "falabella" else None):
        if ruta and os.path.exists(ruta):
            try:
                with open(ruta) as f:
                    historial = json.load(f)
                break
            except Exception:
                pass
    primera_vuelta = not historial

    alertas, revisados = [], set()
    for categoria, conf in CATEGORIAS.items():
        for termino in conf["palabras"]:
            for pagina in range(1, PAGINAS + 1):
                try:
                    productos = lector(termino, pagina)
                except Exception as e:
                    print(f"Error en {nombre_tienda} '{termino}':", e)
                    productos = []
                time.sleep(2)
                if not productos:
                    break  # no hay más páginas para esta palabra
                for p in productos:
                    if not p["normal"] or p["id"] in revisados:
                        continue
                    revisados.add(p["id"])
                    previo = historial.get(p["id"], {})
                    descuento = round(100 * (1 - p["precio"] / p["normal"]))
                    caida = 0
                    if previo.get("precio"):
                        caida = round(100 * (1 - p["precio"] / previo["precio"]))
                    en_rango = PRECIO_MINIMO <= p["precio"] <= PRECIO_MAXIMO
                    oferta = en_rango and (descuento >= conf["descuento"]
                                           or caida >= CAIDA_MINIMA)
                    avisado = previo.get("avisado")
                    if oferta and (not avisado or p["precio"] < avisado):
                        texto = (f"{emoji} {nombre_tienda} · {categoria}\n"
                                 f"{p['nombre']}\n"
                                 f"💰 {pesos(p['precio'])} (normal "
                                 f"{pesos(p['normal'])}, -{descuento}%)")
                        if caida >= CAIDA_MINIMA:
                            texto += (f"\n📉 Bajó {caida}% desde la última "
                                      f"revisión ({pesos(previo['precio'])})")
                        texto += f"\n{p['url']}"
                        alertas.append((max(descuento, caida), texto))
                        avisado = p["precio"]
                    elif not oferta:
                        avisado = None
                    historial[p["id"]] = {"nombre": p["nombre"],
                                          "precio": p["precio"],
                                          "avisado": avisado}

    with open(archivo, "w") as f:
        json.dump(historial, f, ensure_ascii=False, indent=1)

    if not primera_vuelta:
        alertas.sort(key=lambda a: a[0], reverse=True)
        for _, texto in alertas[:MAX_ALERTAS]:
            telegram(texto)
        if len(alertas) > MAX_ALERTAS:
            telegram(f"{emoji} {nombre_tienda}: hay "
                     f"{len(alertas) - MAX_ALERTAS} alertas más "
                     f"(te mostré las más fuertes).")

    if MANUAL or primera_vuelta or not revisados:
        if not revisados:
            telegram(f"⚠️ {nombre_tienda}: no pude leer ningún producto.")
        elif primera_vuelta:
            telegram(f"{emoji} {nombre_tienda}: primera revisión lista, "
                     f"guardé {len(revisados)} precios. Desde la próxima "
                     f"te aviso de las ofertas.")
        else:
            telegram(f"{emoji} {nombre_tienda}: revisé {len(revisados)} "
                     f"productos. Alertas: {len(alertas)}")


if __name__ == "__main__":
    tiendas = sys.argv[1:] or list(TIENDAS)
    for t in tiendas:
        try:
            revisar(t)
        except Exception:
            error = traceback.format_exc()
            print(error)
            telegram(f"❌ {NOMBRES.get(t, t)} falló:\n" + error[-3000:])
            raise
