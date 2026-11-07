"""
OmniDesk RPA - Bot de Consulta RUC (SUNAT)
==========================================

Lee una lista de RUC desde un Excel, consulta cada uno en la página pública
"Consulta RUC" de SUNAT con un navegador automatizado (Playwright), extrae:

    - Razón social
    - Dirección fiscal (domicilio fiscal)
    - Condición del contribuyente (HABIDO / NO HABIDO / NO HALLADO)
    - Fecha de inicio de actividades
    (+ estado del contribuyente, que se obtiene gratis en la misma ficha)

y escribe los resultados limpios en un Excel de salida con formato,
una hoja de resumen y una captura de pantalla por cada RUC como evidencia.

Uso (desde la carpeta rpa_sunat):
    pip install -r requirements.txt
    python -m playwright install chromium
    python bot_consulta_ruc.py                       # usa rucs_entrada.xlsx
    python bot_consulta_ruc.py --entrada rucs_prueba_errores.xlsx
    python bot_consulta_ruc.py --headless            # sin ventana (SUNAT lo bloquea)
    python bot_consulta_ruc.py --canal chrome        # usa el Chrome instalado
    python bot_consulta_ruc.py --fuente api          # contingencia: API pública, sin navegador

Flujo por cada RUC (equivalente a una secuencia de UiPath):
    1. Validar formato y dígito verificador (módulo 11)  -> si falla, no consulta
    2. Abrir una pestaña nueva y entrar a Consulta RUC
    3. Escribir el RUC y pulsar "Buscar"
    4. Esperar la ficha del contribuyente y extraer los campos. Si SUNAT/Cloudflare
       pide verificación humana, el bot pausa (BOT ASISTIDO): la persona la completa
       en la ventana, presiona ENTER y el bot reintenta en la misma pestaña.
    5. Limpiar los datos (espacios, mayúsculas, fecha dd/mm/aaaa)
    6. Guardar captura de evidencia y cerrar la pestaña
"""

import argparse
import json
import logging
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from playwright.sync_api import sync_playwright

URL_CONSULTA = "https://e-consultaruc.sunat.gob.pe/cl-ti-itmrconsruc/FrameCriterioBusquedaWeb.jsp"
URL_API = "https://api.apis.net.pe/v1/ruc?numero="   # contingencia: API pública sin token
TIEMPO_ESPERA_API_S = 10
PAUSA_API_S = 1
CARPETA = Path(__file__).resolve().parent
TIEMPO_ESPERA_MS = 30_000      # máximo para que cargue la ficha
PAUSA_ENTRE_CONSULTAS_S = 4    # cortesía con el servidor de SUNAT
REINTENTOS = 2                 # reintentos por RUC ante errores de red
ESPERA_FORMULARIO_S = 10       # tras el goto: si no aparece #txtRuc se asume desafío de Cloudflare
ESPERA_RESULTADO_S = 20        # tras "Buscar": espera de ficha / desafío / formulario vacío
MAX_VERIFICACIONES = 3         # ciclos de verificación humana permitidos por RUC

# Etiquetas tal como aparecen en la ficha de SUNAT (se comparan sin tildes ni mayúsculas)
ETIQUETAS = {
    "numero de ruc": "ruc_razon",
    "estado del contribuyente": "estado",
    "condicion del contribuyente": "condicion",
    "fecha de inicio de actividades": "fecha_inicio",
    "domicilio fiscal": "direccion",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(CARPETA / "bot_consulta_ruc.log", encoding="utf-8"),
    ],
)
log = logging.getLogger("rpa_ruc")


# ---------------------------------------------------------------------------
# 1. Validación
# ---------------------------------------------------------------------------
def validar_ruc(ruc: str):
    """Devuelve (True, '') si el RUC es válido o (False, motivo) si no lo es."""
    if not ruc:
        return False, "Celda vacía"
    if not ruc.isdigit():
        return False, "Contiene caracteres no numéricos"
    if len(ruc) != 11:
        return False, f"Debe tener 11 dígitos numéricos (tiene {len(ruc)})"
    if ruc[:2] not in ("10", "15", "16", "17", "20"):
        return False, "Prefijo no válido (10, 15, 16, 17 o 20)"
    factores = [5, 4, 3, 2, 7, 6, 5, 4, 3, 2]
    suma = sum(int(d) * f for d, f in zip(ruc[:10], factores))
    digito = 11 - (suma % 11)
    digito = {10: 0, 11: 1}.get(digito, digito)
    if digito != int(ruc[10]):
        return False, "Dígito verificador incorrecto (módulo 11)"
    return True, ""


# ---------------------------------------------------------------------------
# 2. Limpieza de datos
# ---------------------------------------------------------------------------
def _sin_tildes(texto: str) -> str:
    import unicodedata
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def limpiar(texto: str) -> str:
    """Quita saltos de línea, espacios dobles y guiones de relleno."""
    texto = re.sub(r"\s+", " ", (texto or "")).strip()
    texto = re.sub(r"(\s*-\s*){2,}", " - ", texto)   # '- - -' que SUNAT pone en blanco
    return texto.strip(" -")


def limpiar_fecha(texto: str) -> str:
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", texto or "")
    return f"{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else "-"


# ---------------------------------------------------------------------------
# 3. Extracción (scraping de la ficha)
# ---------------------------------------------------------------------------
JS_PARES_ETIQUETA_VALOR = """
() => {
  // Recorre cada fila de la ficha y arma pares etiqueta -> valor.
  // Una columna cuyo texto termina en ':' es etiqueta; la siguiente es su valor.
  const pares = [];
  document.querySelectorAll('.list-group-item .row, .list-group .row').forEach(fila => {
    const cols = Array.from(fila.children);
    for (let i = 0; i < cols.length - 1; i++) {
      const t = cols[i].innerText.trim();
      if (t.endsWith(':')) pares.push([t.slice(0, -1), cols[i + 1].innerText]);
    }
  });
  return pares;
}
"""


def extraer_ficha(pagina) -> dict:
    datos = {}
    for etiqueta, valor in pagina.evaluate(JS_PARES_ETIQUETA_VALOR):
        clave = ETIQUETAS.get(_sin_tildes(limpiar(etiqueta)))
        if clave and clave not in datos:
            datos[clave] = valor
    if "ruc_razon" not in datos:
        raise ValueError("No se encontró la ficha del contribuyente en la página")

    # 'Número de RUC' viene como '20100047218 - BANCO DE CREDITO DEL PERU'
    ruc_razon = limpiar(datos["ruc_razon"])
    razon = ruc_razon.split(" - ", 1)[1] if " - " in ruc_razon else ruc_razon
    return {
        "razon_social": limpiar(razon).upper(),
        "direccion_fiscal": limpiar(datos.get("direccion", "-")).upper() or "-",
        "condicion": limpiar(datos.get("condicion", "-")).upper() or "-",
        "estado": limpiar(datos.get("estado", "-")).upper() or "-",
        "fecha_inicio": limpiar_fecha(datos.get("fecha_inicio", "")),
    }


def consultar_ruc_api(ruc: str) -> dict:
    """Contingencia (Cloudflare bloquea la web): consulta HTTP GET a una API pública, sin navegador."""
    req = urllib.request.Request(URL_API + ruc, headers={"User-Agent": "OmniDesk-RPA/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIEMPO_ESPERA_API_S) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        raise ValueError("El RUC no existe en la API" if e.code in (404, 422) else f"API respondió HTTP {e.code}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise ValueError(f"Error de red/API: {e}")
    razon = limpiar(d.get("nombre") or d.get("razonSocial") or "")
    if not razon:
        raise ValueError("La API no devolvió razón social")
    # 'direccion' + distrito, provincia y departamento (solo los que vienen informados)
    partes = [limpiar(d.get(k) or "") for k in ("direccion", "distrito", "provincia", "departamento")]
    return {
        "razon_social": razon.upper(),
        "direccion_fiscal": " - ".join(x for x in partes if x).upper() or "-",
        "condicion": limpiar(d.get("condicion") or "").upper() or "-",
        "estado": limpiar(d.get("estado") or "").upper() or "-",
        "fecha_inicio": limpiar_fecha(d.get("fechaInicio") or d.get("fecha_inicio") or ""),
    }


def _pausar(mensaje: str):
    """Pausa del bot asistido: aviso muy visible en consola (y en el log) y espera ENTER."""
    barra = "=" * 78
    for linea in (barra, ">>> " + mensaje, barra):
        log.warning(linea)
    input()


class Bloqueado(Exception):
    """Se agotaron las verificaciones humanas permitidas para un RUC."""


def _hay_desafio(pagina) -> bool:
    return ("just a moment" in pagina.title().lower()
            or pagina.locator("iframe[src*='challenges.cloudflare.com']").count() > 0
            or pagina.get_by_text(re.compile("verify you are human|verifica que eres humano", re.I)).count() > 0)


def _esperar_resultado(pagina) -> str:
    """Espera hasta ESPERA_RESULTADO_S a que ocurra: 'ficha', 'desafio' o 'formulario' (vacío)."""
    limite = time.monotonic() + ESPERA_RESULTADO_S
    while time.monotonic() < limite:
        try:
            if pagina.locator(".list-group-item").first.is_visible():
                return "ficha"
            if _hay_desafio(pagina):
                return "desafio"
            campo = pagina.locator("#txtRuc")
            if campo.is_visible() and campo.input_value() == "":
                return "formulario"   # SUNAT devolvió el formulario vacío (la búsqueda no se procesó)
        except PlaywrightError:
            pass                      # la página está navegando; se reintenta
        pagina.wait_for_timeout(500)
    raise PlaywrightTimeout(f"No apareció la ficha ni un desafío en {ESPERA_RESULTADO_S} s")


def _formulario_visible(pagina) -> bool:
    try:
        pagina.locator("#txtRuc").wait_for(state="visible", timeout=ESPERA_FORMULARIO_S * 1000)
        return True
    except PlaywrightTimeout:
        return False


def _pedir_verificacion(registro: dict, ruc: str):
    if registro["verificaciones"] >= MAX_VERIFICACIONES:
        raise Bloqueado()
    registro["verificaciones"] += 1
    _pausar(f"VERIFICACIÓN REQUERIDA para RUC {ruc}: complétala en la ventana y presiona ENTER aquí")


def _buscar(pagina, ruc: str):
    campo = pagina.locator("#txtRuc")
    campo.wait_for(state="visible", timeout=TIEMPO_ESPERA_MS)
    campo.fill(ruc)

    # SUNAT puede mostrar un captcha en algunos momentos: el bot pausa y deja
    # que una persona lo resuelva (patrón "attended bot" de RPA).
    if pagina.locator("#txtCodigo").is_visible():
        _pausar("SUNAT muestra un captcha: resuélvelo en la ventana y presiona ENTER aquí")

    pagina.locator("#btnAceptar").click()


def consultar_ruc(contexto, ruc: str, carpeta_capturas: Path, registro: dict) -> dict:
    """Abre una pestaña, consulta el RUC, extrae la ficha y cierra la pestaña.

    Bot asistido: ante un desafío de Cloudflare (o el formulario vacío) pide a la persona
    que verifique y presione ENTER; cuenta cada pausa en registro['verificaciones'].
    """
    pagina = contexto.new_page()
    try:
        pagina.goto(URL_CONSULTA, wait_until="domcontentloaded", timeout=TIEMPO_ESPERA_MS)

        # Sin formulario en 10 s = desafío de Cloudflare al cargar: se pausa y se sigue en esta pestaña
        while not _formulario_visible(pagina):
            _pedir_verificacion(registro, ruc)
        _buscar(pagina, ruc)

        while _esperar_resultado(pagina) != "ficha":
            _pedir_verificacion(registro, ruc)
            if not pagina.locator(".list-group-item").first.is_visible():
                _buscar(pagina, ruc)   # misma pestaña: se reescribe el RUC y se pulsa Buscar

        if pagina.get_by_text(re.compile("no existe|no se encontr", re.I)).count():
            raise ValueError("SUNAT indica que el RUC no existe")

        datos = extraer_ficha(pagina)
        pagina.screenshot(path=str(carpeta_capturas / f"{ruc}.png"), full_page=True)
        return datos
    finally:
        pagina.close()   # Paso "cerrar pestaña" de la consigna


# ---------------------------------------------------------------------------
# 4. Lectura y escritura de Excel
# ---------------------------------------------------------------------------
def leer_entrada(ruta: Path):
    hoja = load_workbook(ruta, data_only=True).active
    filas = []
    for fila in hoja.iter_rows(min_row=2, values_only=True):
        if fila is None or all(v is None for v in fila):
            continue
        valor = fila[0]
        if isinstance(valor, (int, float)):        # Excel guardó el RUC como número
            valor = str(int(valor))
        ruc = re.sub(r"[\s\-.]", "", str(valor or ""))  # quita espacios, guiones y puntos
        referencia = str(fila[1]).strip() if len(fila) > 1 and fila[1] else ""
        filas.append((ruc, referencia))
    return filas


COLUMNAS = [
    ("N°", 5), ("RUC", 14), ("Empresa (referencia)", 26), ("Razón social", 42),
    ("Dirección fiscal", 60), ("Condición", 13), ("Estado", 12),
    ("Fecha inicio actividades", 14), ("Resultado", 12), ("Observación", 38),
    ("Requirió verificación humana", 16),
]


def escribir_salida(resultados, ruta: Path, inicio: datetime, fin: datetime, fuente: str = "web"):
    libro = Workbook()
    hoja = libro.active
    hoja.title = "Resultados RUC"
    azul = PatternFill("solid", fgColor="1F4E78")
    borde = Border(*(Side(style="thin", color="BFBFBF"),) * 4)

    hoja.append([c for c, _ in COLUMNAS])
    for i, (_, ancho) in enumerate(COLUMNAS, 1):
        celda = hoja.cell(row=1, column=i)
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = azul
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        hoja.column_dimensions[get_column_letter(i)].width = ancho

    colores = {"HABIDO": "C6EFCE", "NO HABIDO": "FFC7CE", "NO HALLADO": "FFEB9C"}
    for n, r in enumerate(resultados, 1):
        hoja.append([n, r["ruc"], r["referencia"], r.get("razon_social", "-"),
                     r.get("direccion_fiscal", "-"), r.get("condicion", "-"), r.get("estado", "-"),
                     r.get("fecha_inicio", "-"), r["resultado"], r.get("observacion", ""),
                     "sí" if r.get("verificaciones") else "no"])
        for c in range(1, len(COLUMNAS) + 1):
            celda = hoja.cell(row=n + 1, column=c)
            celda.border = borde
            celda.alignment = Alignment(vertical="top", wrap_text=True)
        hoja.cell(row=n + 1, column=2).number_format = "@"
        color = colores.get(r.get("condicion", ""))
        if color:
            hoja.cell(row=n + 1, column=6).fill = PatternFill("solid", fgColor=color)
        if r["resultado"] != "OK":
            hoja.cell(row=n + 1, column=9).font = Font(bold=True, color="C00000")
    hoja.freeze_panes = "A2"
    hoja.auto_filter.ref = hoja.dimensions

    # Hoja de resumen: evidencia de ejecución para el informe
    res = libro.create_sheet("Resumen")
    ok = sum(1 for r in resultados if r["resultado"] == "OK")
    resumen = [
        ("Ejecución", inicio.strftime("%d/%m/%Y %H:%M:%S")),
        ("Fin", fin.strftime("%d/%m/%Y %H:%M:%S")),
        ("Duración (s)", round((fin - inicio).total_seconds(), 1)),
        ("RUC procesados", len(resultados)),
        ("Consultas exitosas", ok),
        ("Con error / inválidos", len(resultados) - ok),
        ("HABIDO", sum(1 for r in resultados if r.get("condicion") == "HABIDO")),
        ("NO HABIDO / NO HALLADO", sum(1 for r in resultados if r.get("condicion") in ("NO HABIDO", "NO HALLADO"))),
        ("Tiempo promedio por RUC (s)", round((fin - inicio).total_seconds() / max(len(resultados), 1), 1)),
        ("Verificaciones humanas realizadas", sum(r.get("verificaciones", 0) for r in resultados)),
        ("Fuente", URL_API if fuente == "api" else URL_CONSULTA),
    ]
    if fuente == "api":
        resumen.append(("Fuente de datos", "API pública (contingencia por Cloudflare)"))
    for fila in resumen:
        res.append(fila)
        res.cell(row=res.max_row, column=1).font = Font(bold=True)
    res.column_dimensions["A"].width = 30
    res.column_dimensions["B"].width = 70
    libro.save(ruta)


# ---------------------------------------------------------------------------
# 5. Orquestación principal
# ---------------------------------------------------------------------------
def _procesar(filas, consultar, pausa, resultados):
    """Valida y consulta cada RUC (con reintentos) usando la función `consultar` de la fuente elegida."""
    for i, (ruc, referencia) in enumerate(filas, 1):
        registro = {"ruc": ruc, "referencia": referencia, "verificaciones": 0}
        valido, motivo = validar_ruc(ruc)
        if not valido:
            log.warning(f"[{i}/{len(filas)}] {ruc or '(vacío)'} -> INVÁLIDO: {motivo}")
            registro.update(resultado="INVÁLIDO", observacion=motivo)
            resultados.append(registro)
            continue

        for intento in range(1, REINTENTOS + 2):
            try:
                datos = consultar(ruc, registro)
                registro.update(datos, resultado="OK", observacion="")
                log.info(f"[{i}/{len(filas)}] {ruc} -> {datos['razon_social']} | {datos['condicion']}")
                break
            except Bloqueado:
                log.warning(f"[{i}/{len(filas)}] {ruc} -> ERROR: Bloqueado por verificación anti-bot")
                registro.update(resultado="ERROR", observacion="Bloqueado por verificación anti-bot")
                break
            except (PlaywrightTimeout, ValueError) as e:
                msg = str(e).splitlines()[0][:120]
                log.warning(f"[{i}/{len(filas)}] {ruc} intento {intento} falló: {msg}")
                registro.update(resultado="ERROR", observacion=msg)
                if "no existe" in msg:
                    break
                time.sleep(3)
        resultados.append(registro)
        time.sleep(pausa)


def main():
    ap = argparse.ArgumentParser(description="Bot RPA de Consulta RUC - SUNAT")
    ap.add_argument("--entrada", default="rucs_entrada.xlsx")
    ap.add_argument("--salida", default=None)
    ap.add_argument("--headless", action="store_true", help="Ejecutar sin ventana visible")
    ap.add_argument("--canal", default=None, help="'chrome' o 'msedge' para usar el navegador instalado")
    ap.add_argument("--fuente", choices=["web", "api"], default="web",
                    help="web = Consulta RUC de SUNAT con navegador (por defecto); api = API pública sin navegador")
    args = ap.parse_args()
    if args.headless and args.fuente == "web":
        log.warning("SUNAT bloquea el modo sin ventana (Cloudflare): usa el modo con ventana para poder verificar.")

    entrada = (CARPETA / args.entrada) if not Path(args.entrada).is_absolute() else Path(args.entrada)
    marca = datetime.now().strftime("%Y%m%d_%H%M")
    salida = Path(args.salida) if args.salida else CARPETA / f"resultados_ruc_{marca}.xlsx"
    capturas = CARPETA / "evidencias" / marca
    if args.fuente == "web":
        capturas.mkdir(parents=True, exist_ok=True)

    filas = leer_entrada(entrada)
    log.info(f"Se leyeron {len(filas)} RUC desde {entrada.name}")
    inicio = datetime.now()
    resultados = []

    if args.fuente == "api":
        log.info("Fuente: API pública (contingencia por Cloudflare), sin navegador")
        _procesar(filas, lambda ruc, registro: consultar_ruc_api(ruc), PAUSA_API_S, resultados)
    else:
        with sync_playwright() as p:
            # Perfil persistente: la cookie de verificación se conserva entre RUC y entre ejecuciones
            contexto = p.chromium.launch_persistent_context(
                user_data_dir=CARPETA / ".perfil_navegador", channel=args.canal, headless=args.headless,
                slow_mo=150, locale="es-PE", viewport={"width": 1280, "height": 900})

            # Preparación (bot asistido): la persona hace la verificación de Cloudflare una vez
            previa = contexto.new_page()
            previa.goto(URL_CONSULTA, wait_until="domcontentloaded", timeout=TIEMPO_ESPERA_MS)
            _pausar("Si aparece la verificación de Cloudflare, complétala en la ventana. "
                    "Cuando veas el formulario de Consulta RUC, presiona ENTER aquí")
            previa.close()

            _procesar(filas, lambda ruc, registro: consultar_ruc(contexto, ruc, capturas, registro),
                      PAUSA_ENTRE_CONSULTAS_S, resultados)

            contexto.close()   # cierre de sesión del navegador

    fin = datetime.now()
    escribir_salida(resultados, salida, inicio, fin, args.fuente)
    ok = sum(1 for r in resultados if r["resultado"] == "OK")
    log.info(f"Terminado: {ok}/{len(resultados)} consultas OK en {(fin - inicio).total_seconds():.0f}s")
    log.info(f"Excel: {salida}")
    if args.fuente == "web":
        log.info(f"Capturas: {capturas}")


if __name__ == "__main__":
    main()
