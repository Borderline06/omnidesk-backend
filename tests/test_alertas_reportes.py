from datetime import datetime, timedelta

import pytest

from core import db, iot_alertas, planificador, reportes


@pytest.fixture
def base(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    correos = []

    def falso_enviar(destinatario, asunto, texto, html=None, adjuntos=None):
        correos.append({"to": destinatario, "asunto": asunto, "texto": texto, "adjuntos": adjuntos})
        return True, f"Enviado a {destinatario}"

    monkeypatch.setattr(iot_alertas, "enviar_email", falso_enviar)
    monkeypatch.setattr(reportes, "enviar_email", falso_enviar)
    monkeypatch.setenv("EMAIL_GERENTE", "gerente@empresa.com")
    return correos


def test_alerta_crea_ticket_y_avisa_al_gerente(base):
    ticket_id = iot_alertas.procesar_alerta_temperatura("SRV-01", 35.0, en_segundo_plano=False)
    assert ticket_id is not None
    conn = db.get_connection()
    fila = conn.execute("SELECT username, categoria, urgencia, estado FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    conn.close()
    assert fila == ("IoT SRV-01", "Hardware", "Alta", "Abierto")
    assert len(base) == 1 and base[0]["to"] == "gerente@empresa.com"


def test_no_duplica_ticket_mientras_siga_abierto_o_en_cooldown(base):
    assert iot_alertas.procesar_alerta_temperatura("SRV-01", 35.0, en_segundo_plano=False)
    assert iot_alertas.procesar_alerta_temperatura("SRV-01", 35.0, en_segundo_plano=False) is None
    db.actualizar_estado_ticket(1, "Resuelto")  # resuelto, pero dentro del cooldown
    assert iot_alertas.procesar_alerta_temperatura("SRV-01", 35.0, en_segundo_plano=False) is None
    assert len(base) == 1


def test_alerta_nueva_pasado_el_cooldown(base):
    iot_alertas.procesar_alerta_temperatura("SRV-01", 35.0, en_segundo_plano=False)
    db.actualizar_estado_ticket(1, "Resuelto")
    viejo = (datetime.now() - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    conn = db.get_connection()
    conn.execute("UPDATE tickets SET fecha = ? WHERE id = 1", (viejo,))
    conn.commit()
    conn.close()
    assert iot_alertas.procesar_alerta_temperatura("SRV-01", 34.5, en_segundo_plano=False) == 2


def test_reporte_incluye_tickets_e_iot(base):
    db.crear_ticket("1", "@ana", "no prende mi pc", "Hardware", "Media", "Esperando decisión")
    iot_alertas.procesar_alerta_temperatura("SRV-01", 35.0, en_segundo_plano=False)
    db.registrar_metrica_iot("SRV-01", 35.0, True)
    ok, detalle = reportes.enviar_reporte("manual")
    assert ok and "2 tickets" in detalle
    correo = base[-1]
    assert "Tickets del periodo: 2" in correo["texto"] and "SRV-01" in correo["texto"]
    assert correo["adjuntos"][0][0].endswith(".csv")
    assert db.ultimo_reporte_log("manual")[1] is True


def test_manual_se_envia_y_se_limpia_la_peticion(base):
    db.guardar_config("reporte_manual_pendiente", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    planificador._revisar_manual()
    assert len(base) == 1
    assert db.obtener_config("reporte_manual_pendiente") == ""
    planificador._revisar_manual()
    assert len(base) == 1


def test_manual_viejo_se_descarta(base):
    viejo = (datetime.now() - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M:%S")
    db.guardar_config("reporte_manual_pendiente", viejo)
    planificador._revisar_manual()
    assert base == []


def test_automatico_respeta_modo_hora_y_un_envio_por_dia(base):
    planificador._revisar_automatico()          # modo manual por defecto
    assert base == []
    db.guardar_config("reporte_auto", "1")
    db.guardar_config("reporte_hora", "23:59" if datetime.now().strftime("%H:%M") < "23:59" else "00:00")
    if datetime.now().strftime("%H:%M") < "23:59":
        planificador._revisar_automatico()      # todavía no es la hora
        assert base == []
    db.guardar_config("reporte_hora", "00:00")
    planificador._revisar_automatico()          # ya pasó la hora
    planificador._revisar_automatico()          # no debe repetir en el mismo día
    assert len(base) == 1
