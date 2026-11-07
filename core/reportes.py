import csv
import html
import io
from collections import Counter
from datetime import datetime

from core.db import ESTADOS_ACTIVOS, get_connection, registrar_reporte_log
from core.mqtt_config import TEMP_ALERTA
from core.notificaciones import correo_gerente, enviar_email

FORMATO_FECHA = "%Y-%m-%d %H:%M:%S"


def _resumen(contador):
    return " · ".join(f"{clave}: {n}" for clave, n in contador.most_common()) or "Sin datos"


def generar_reporte(desde=None):
    """Arma el reporte del día (por defecto desde las 00:00). Devuelve asunto, texto, html y el CSV adjunto."""
    ahora = datetime.now()
    desde = desde or ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    corte = desde.strftime(FORMATO_FECHA)

    conn = get_connection()
    try:
        tickets = conn.execute(
            "SELECT id, fecha, username, categoria, urgencia, estado, descripcion "
            "FROM tickets WHERE fecha >= ? ORDER BY id", (corte,)
        ).fetchall()
        marcas = ",".join("?" * len(ESTADOS_ACTIVOS))
        pendientes = conn.execute(
            f"SELECT COUNT(*) FROM tickets WHERE estado IN ({marcas})", ESTADOS_ACTIVOS
        ).fetchone()[0]
        iot = conn.execute(
            "SELECT servidor, ROUND(AVG(temperatura), 1), MAX(temperatura), MIN(temperatura), "
            "SUM(alerta), COUNT(*) FROM iot_metrics WHERE fecha >= ? GROUP BY servidor ORDER BY servidor",
            (corte,),
        ).fetchall()
    finally:
        conn.close()

    por_categoria = Counter(t[3] or "Sin categoría" for t in tickets)
    por_urgencia = Counter(t[4] or "Sin urgencia" for t in tickets)
    resueltos = sum(1 for t in tickets if t[5] == "Resuelto")
    por_iot = sum(1 for t in tickets if str(t[2] or "").startswith("IoT "))
    criticos = [t for t in tickets if t[4] == "Alta"][:10]

    lineas = [
        "REPORTE DIARIO · OMNIDESK AI",
        f"Periodo: {corte} a {ahora.strftime(FORMATO_FECHA)}",
        "",
        f"Tickets del periodo: {len(tickets)} (resueltos: {resueltos})",
        f"Pendientes actuales (todos los días): {pendientes}",
        f"Generados por alertas IoT: {por_iot}",
        f"Por categoría: {_resumen(por_categoria)}",
        f"Por urgencia: {_resumen(por_urgencia)}",
        "",
        f"TELEMETRÍA IoT (umbral de alerta {TEMP_ALERTA:.1f} °C)",
    ]
    if iot:
        for servidor, prom, maximo, minimo, alertas, lecturas in iot:
            lineas.append(
                f"- {servidor}: prom {prom} °C, máx {maximo} °C, mín {minimo} °C, "
                f"{int(alertas or 0)} alertas en {lecturas} lecturas"
            )
    else:
        lineas.append("- Sin lecturas en el periodo")
    if criticos:
        lineas += ["", "TICKETS DE URGENCIA ALTA (máx. 10)"]
        lineas += [f"- #{t[0]} [{t[5]}] {' '.join((t[6] or '').split())[:100]}" for t in criticos]
    lineas += ["", "Se adjunta el detalle completo en CSV."]
    texto = "\n".join(lineas)

    def esc(valor):
        return html.escape(str(valor))

    filas_iot = "".join(
        f"<tr><td>{esc(s)}</td><td>{p}</td><td>{mx}</td><td>{mn}</td><td>{int(a or 0)}</td><td>{n}</td></tr>"
        for s, p, mx, mn, a, n in iot
    ) or "<tr><td colspan='6'>Sin lecturas en el periodo</td></tr>"
    items_criticos = "".join(
        f"<li>#{t[0]} [{esc(t[5])}] {esc(' '.join((t[6] or '').split())[:100])}</li>" for t in criticos
    ) or "<li>Ninguno</li>"
    cuerpo_html = f"""
    <h2>📊 Reporte diario · OmniDesk AI</h2>
    <p><b>Periodo:</b> {esc(corte)} a {esc(ahora.strftime(FORMATO_FECHA))}</p>
    <ul>
      <li><b>Tickets del periodo:</b> {len(tickets)} (resueltos: {resueltos})</li>
      <li><b>Pendientes actuales:</b> {pendientes}</li>
      <li><b>Generados por alertas IoT:</b> {por_iot}</li>
      <li><b>Por categoría:</b> {esc(_resumen(por_categoria))}</li>
      <li><b>Por urgencia:</b> {esc(_resumen(por_urgencia))}</li>
    </ul>
    <h3>🌡️ Telemetría IoT (umbral {TEMP_ALERTA:.1f} °C)</h3>
    <table border="1" cellpadding="6" cellspacing="0">
      <tr><th>Servidor</th><th>Prom °C</th><th>Máx °C</th><th>Mín °C</th><th>Alertas</th><th>Lecturas</th></tr>
      {filas_iot}
    </table>
    <h3>🚨 Tickets de urgencia Alta (máx. 10)</h3>
    <ul>{items_criticos}</ul>
    <p>Se adjunta el detalle completo en CSV.</p>
    """

    buffer = io.StringIO()
    escritor = csv.writer(buffer)
    escritor.writerow(["ID Ticket", "Fecha", "Usuario", "Categoría", "Urgencia", "Estado", "Problema"])
    escritor.writerows(tickets)

    return {
        "asunto": f"📊 Reporte diario OmniDesk AI — {ahora:%d/%m/%Y}",
        "texto": texto,
        "html": cuerpo_html,
        "nombre_csv": f"reporte_omnidesk_{ahora:%Y%m%d}.csv",
        "csv": buffer.getvalue().encode("utf-8-sig"),  # utf-8-sig: Excel muestra bien las tildes
        "total": len(tickets),
    }


def enviar_reporte(origen):
    """Genera y envía el reporte al gerente. origen: 'auto' o 'manual'. Registra el resultado en reportes_log."""
    destinatario = correo_gerente()
    try:
        reporte = generar_reporte()
        ok, detalle = enviar_email(
            destinatario, reporte["asunto"], reporte["texto"], reporte["html"],
            [(reporte["nombre_csv"], reporte["csv"])],
        )
        if ok:
            detalle = f"{detalle} · {reporte['total']} tickets en el reporte"
    except Exception as e:
        ok, detalle = False, f"Error generando el reporte: {e}"
    registrar_reporte_log(origen, destinatario, ok, detalle)
    return ok, detalle
