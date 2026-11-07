import logging
import threading
from datetime import datetime, timedelta

from core.db import ESTADOS_ACTIVOS, crear_ticket, get_connection, guardar_mensaje
from core.mqtt_config import IOT_COOLDOWN_MIN, TEMP_ALERTA
from core.notificaciones import correo_gerente, enviar_email

logger = logging.getLogger(__name__)

def _hay_alerta_reciente(user_id):
    """True si ya hay un ticket abierto de este servidor o se creó uno hace menos de IOT_COOLDOWN_MIN."""
    conn = get_connection()
    try:
        fila = conn.execute(
            "SELECT estado, fecha FROM tickets WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,)
        ).fetchone()
    finally:
        conn.close()
    if not fila:
        return False
    estado, fecha = fila
    if estado in ESTADOS_ACTIVOS:
        return True
    try:
        return datetime.now() - datetime.strptime(fecha, "%Y-%m-%d %H:%M:%S") < timedelta(minutes=IOT_COOLDOWN_MIN)
    except ValueError:
        return False


def _notificar_gerente(ticket_id, servidor, temp):
    asunto = f"🚨 Alerta IoT: {servidor} a {temp:.1f} °C [Ticket #{ticket_id}]"
    cuerpo = (
        f"El sensor de {servidor} superó el umbral de temperatura.\n\n"
        f"- Lectura: {temp:.1f} °C\n"
        f"- Umbral de alerta: {TEMP_ALERTA:.1f} °C\n"
        f"- Fecha: {datetime.now():%Y-%m-%d %H:%M:%S}\n"
        f"- Ticket generado automáticamente: #{ticket_id} (urgencia Alta)\n\n"
        "Ingrese al dashboard para asignar un técnico y gestionar la incidencia."
    )
    ok, detalle = enviar_email(correo_gerente(), asunto, cuerpo)
    if ok:
        logger.info(f"Alerta IoT del ticket #{ticket_id} enviada al gerente.")
    else:
        logger.error(f"No se pudo avisar al gerente del ticket #{ticket_id}: {detalle}")


def procesar_alerta_temperatura(servidor, temp, en_segundo_plano=True):
    """Crea un ticket de urgencia Alta y avisa al gerente por correo. Devuelve el id del ticket o None."""
    user_id = f"iot:{servidor}"
    if _hay_alerta_reciente(user_id):
        return None

    descripcion = (
        f"🌡️ Alerta automática IoT: {servidor} registró {temp:.1f} °C "
        f"(umbral {TEMP_ALERTA:.1f} °C). Revisar ventilación/refrigeración del servidor."
    )
    ticket_id = crear_ticket(user_id, f"IoT {servidor}", descripcion, "Hardware", "Alta", "Abierto")
    guardar_mensaje(ticket_id, "sistema", descripcion)
    logger.warning(f"Ticket #{ticket_id} creado por alerta de temperatura en {servidor} ({temp:.1f} °C)")

    if en_segundo_plano:
        # El envío SMTP no debe bloquear el hilo del suscriptor MQTT
        threading.Thread(target=_notificar_gerente, args=(ticket_id, servidor, temp), daemon=True).start()
    else:
        _notificar_gerente(ticket_id, servidor, temp)
    return ticket_id
