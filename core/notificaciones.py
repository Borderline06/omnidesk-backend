import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def correo_gerente():
    """Correo del gerente (EMAIL_GERENTE). Si no está definido, usa el remitente para pruebas."""
    return os.getenv("EMAIL_GERENTE") or os.getenv("EMAIL_REMITENTE")


def enviar_email(destinatario, asunto, cuerpo_texto, cuerpo_html=None, adjuntos=None):
    """Envía un correo por Gmail. adjuntos: lista de (nombre_archivo, bytes_csv). Devuelve (ok, detalle)."""
    remitente = os.getenv("EMAIL_REMITENTE")
    password = os.getenv("EMAIL_PASSWORD")
    if not remitente or not password or not destinatario:
        return False, "Faltan EMAIL_REMITENTE, EMAIL_PASSWORD o EMAIL_GERENTE en el archivo .env"

    mensaje = EmailMessage()
    mensaje["From"] = remitente
    mensaje["To"] = destinatario
    mensaje["Subject"] = asunto
    mensaje.set_content(cuerpo_texto)
    if cuerpo_html:
        mensaje.add_alternative(cuerpo_html, subtype="html")
    for nombre, datos in adjuntos or []:
        mensaje.add_attachment(datos, maintype="text", subtype="csv", filename=nombre)

    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as servidor:
            servidor.starttls()
            servidor.login(remitente, password)
            servidor.send_message(mensaje)
        return True, f"Enviado a {destinatario}"
    except Exception as e:
        logger.error(f"Error enviando correo a {destinatario}: {e}")
        return False, f"Error enviando correo: {e}"
