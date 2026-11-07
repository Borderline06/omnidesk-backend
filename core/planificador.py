import logging
import os
import threading
import time
from datetime import datetime, timedelta

from core.db import guardar_config, obtener_config, ultimo_reporte_log
from core.reportes import enviar_reporte

logger = logging.getLogger(__name__)

INTERVALO_SEGUNDOS = 5     # cada cuánto revisa si hay algo que hacer
REINTENTO_MINUTOS = 10     # espera tras un envío automático fallido
CADUCIDAD_MANUAL_MIN = 5   # una petición manual más vieja que esto se descarta (backend estuvo apagado)
FORMATO_FECHA = "%Y-%m-%d %H:%M:%S"


def _hora_configurada():
    hora = obtener_config("reporte_hora", os.getenv("REPORTE_HORA", "18:00"))
    try:
        datetime.strptime(hora, "%H:%M")
        return hora
    except ValueError:
        return "18:00"


def _revisar_manual():
    solicitud = obtener_config("reporte_manual_pendiente", "")
    if not solicitud:
        return
    guardar_config("reporte_manual_pendiente", "")  # se limpia antes de enviar para no repetirlo
    try:
        antiguedad = datetime.now() - datetime.strptime(solicitud, FORMATO_FECHA)
    except ValueError:
        return
    if antiguedad > timedelta(minutes=CADUCIDAD_MANUAL_MIN):
        logger.warning("Petición manual de reporte descartada por antigua.")
        return
    ok, detalle = enviar_reporte("manual")
    logger.info(f"Reporte manual: {'OK' if ok else 'ERROR'} - {detalle}")


def _revisar_automatico():
    if obtener_config("reporte_auto", "0") != "1":
        return
    ahora = datetime.now()
    if ahora.strftime("%H:%M") < _hora_configurada():
        return
    ultimo = ultimo_reporte_log("auto")  # (fecha, ok) o None
    if ultimo:
        try:
            fecha = datetime.strptime(ultimo[0], FORMATO_FECHA)
        except ValueError:
            fecha = None
        if fecha and fecha.date() == ahora.date():
            if ultimo[1]:
                return  # ya se envió hoy
            if ahora - fecha < timedelta(minutes=REINTENTO_MINUTOS):
                return  # falló hace poco: esperar antes de reintentar
    ok, detalle = enviar_reporte("auto")
    logger.info(f"Reporte automático: {'OK' if ok else 'ERROR'} - {detalle}")


def _bucle():
    while True:
        try:
            _revisar_manual()
            _revisar_automatico()
        except Exception as e:
            logger.error(f"Error en el planificador de reportes: {e}")
        time.sleep(INTERVALO_SEGUNDOS)


def iniciar_planificador():
    hilo = threading.Thread(target=_bucle, name="planificador-reportes", daemon=True)
    hilo.start()
    return hilo
