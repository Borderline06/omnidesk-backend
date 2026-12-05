"""Prueba de integración de extremo a extremo con un broker MQTT real (EMQX).

Flujo verificado: simulador IoT → EMQX → suscriptor del backend → SQLite → ticket automático,
incluida la orden de "falla" que envía la sede VR por el tópico de control.

Solo se ejecuta si existe la variable MQTT_INTEGRACION=1 (el pipeline de GitHub Actions la
define y levanta EMQX como contenedor de servicio). En local:
    docker compose up -d emqx
    MQTT_INTEGRACION=1 MQTT_HOST=localhost pytest tests/test_integracion_mqtt.py -v
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.getenv("MQTT_INTEGRACION") != "1", reason="requiere un broker MQTT real")

RAIZ = Path(__file__).resolve().parents[1]


def _esperar(condicion, segundos=60):
    limite = time.time() + segundos
    while time.time() < limite:
        resultado = condicion()
        if resultado:
            return resultado
        time.sleep(1)
    return None


def _consultar(db, sql, params=()):
    if not db.exists():
        return []
    conn = sqlite3.connect(db, timeout=10)
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []   # la tabla aún no existe
    finally:
        conn.close()


@pytest.fixture
def servicios(tmp_path):
    db = tmp_path / "omnidesk_ci.db"
    entorno = {
        **os.environ, "DB_PATH": str(db), "IOT_INTERVALO": "1", "IOT_PROB_FALLA": "0",
        "IOT_SERVIDORES": "SRV-01,SRV-02", "TEMP_ALERTA": "32", "PYTHONUNBUFFERED": "1",
    }
    procesos = [
        subprocess.Popen([sys.executable, "-m", "core.mqtt_subscriber"], cwd=RAIZ, env=entorno),
        subprocess.Popen([sys.executable, "-m", "core.iot_simulator"], cwd=RAIZ, env=entorno),
    ]
    yield db
    for proceso in procesos:
        proceso.terminate()
        proceso.wait(timeout=10)


def _publicar_orden(servidor, accion):
    import paho.mqtt.client as mqtt
    from core.mqtt_config import MQTT_HOST, MQTT_PORT, MQTT_TOPIC_CONTROL
    cliente = mqtt.Client(client_id="omnidesk-ci-vr")
    cliente.connect(MQTT_HOST, MQTT_PORT)
    cliente.loop_start()
    info = cliente.publish(MQTT_TOPIC_CONTROL, json.dumps({"servidor": servidor, "accion": accion}), qos=1)
    info.wait_for_publish(timeout=10)
    cliente.loop_stop()
    cliente.disconnect()


def test_telemetria_llega_a_la_base_de_datos(servicios):
    filas = _esperar(lambda: _consultar(servicios, "SELECT DISTINCT servidor FROM iot_metrics"))
    assert filas, "el suscriptor no guardó ninguna lectura del simulador"
    assert {f[0] for f in filas} <= {"SRV-01", "SRV-02"}
    normales = _consultar(servicios, "SELECT max(temperatura) FROM iot_metrics")[0][0]
    assert normales < 32, "en operación normal no debería haber alertas"


def test_orden_de_falla_desde_vr_genera_ticket(servicios):
    assert _esperar(lambda: _consultar(servicios, "SELECT 1 FROM iot_metrics LIMIT 1")), "sin telemetría"
    _publicar_orden("SRV-02", "falla")
    ticket = _esperar(lambda: _consultar(
        servicios, "SELECT username, categoria, urgencia, estado FROM tickets WHERE user_id = 'iot:SRV-02'"
    ))
    assert ticket, "la falla no generó un ticket automático"
    assert ticket[0] == ("IoT SRV-02", "Hardware", "Alta", "Abierto")
    assert _consultar(servicios, "SELECT count(*) FROM iot_metrics WHERE servidor = 'SRV-02' AND alerta = 1")[0][0] > 0
