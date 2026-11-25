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

