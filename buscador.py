 import json, os, re, time, traceback
import requests

TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
MANUAL = os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"

# Qué buscar (puedes agregar o quitar palabras)
BUSQUEDAS = ["televisor", "notebook", "celular", "audifonos",
             "refrigerador", "lavadora", "consola", "smartwatch"]
PAGINAS = 3
DESCUENTO_MINIMO = 60  # % bajo el precio normal
CAIDA_MINIMA = 40      # % de baja vs la última revisión

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0 Safari/537.36",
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
    solo = re.sub(r"\D", "", str(texto or ""))
    return int(solo) if solo else None


def falabella(termino, pagina):
    url = (f"https://www.falabella.com/falabella-cl/search"
           f"?Ntt={termino}&page={pagina}")
    r = requests.get(url, headers=HEADERS, timeout=30)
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
            "tienda": "Falabella",
        })
    return productos


TIENDAS = [falabella]


def pesos(n):
    return "$" + f"{n:,}".replace(",", ".")


def main():
    try:
        with open("precios.json") as f:
            historial = json.load(f)
    except Exception:
        historial = {}

    alertas, revisados = [], 0
    for tienda in TIENDAS:
        for termino in BUSQUEDAS:
            for pagina in range(1, PAGINAS + 1):
                try:
                    productos = tienda(termino, pagina)
                except Exception as e:
                    print("Error:", e)
                    productos = []
                for p in productos:
                    revisados += 1
                    previo = historial.get(p["id"], {})
                    descuento = round(100 * (1 - p["precio"] / p["normal"]))
                    caida = 0
                    if previo.get("precio"):
                        caida = round(100 * (1 - p["precio"] / previo["precio"]))
                    oferta = (descuento >= DESCUENTO_MINIMO
                              or caida >= CAIDA_MINIMA)
                    avisado = previo.get("avisado")
                    if oferta and (not avisado or p["precio"] < avisado):
                        alertas.append(
                            f"🚨 {p['tienda']}: {p['nombre']}\n"
                            f"{pesos(p['precio'])} (normal "
                            f"{pesos(p['normal'])}, -{descuento}%)\n"
                            f"{p['url']}")
                        avisado = p["precio"]
                    elif not oferta:
                        avisado = None
                    historial[p["id"]] = {"nombre": p["nombre"],
                                          "precio": p["precio"],
                                          "avisado": avisado}
                time.sleep(2)

    with open("precios.json", "w") as f:
        json.dump(historial, f, ensure_ascii=False, indent=1)

    for a in alertas[:20]:
        telegram(a)
    if MANUAL:
        if revisados == 0:
            telegram("⚠️ Buscadora: no pude leer ninguna tienda.")
        else:
            telegram(f"✅ Buscadora funcionando: revisé {revisados} "
                     f"productos y encontré {len(alertas)} alertas.")


try:
    main()
except Exception:
    error = traceback.format_exc()
    print(error)
    telegram("❌ Buscadora falló:\n" + error[-3000:])
    raise
