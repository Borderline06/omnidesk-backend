"""Nodo IoT simulado: publica la temperatura de cada servidor del data center por MQTT.

- Publica en iot/omnidesk/servidores/temperatura un JSON por servidor cada INTERVALO_SEGUNDOS.
- Escucha iot/omnidesk/servidores/control: la sede VR (gemelo digital) puede ordenar
  {"servidor": "SRV-03", "accion": "falla"} o {"accion": "normalizar"} y la temperatura
  de ese servidor sube o baja de verdad en todo el sistema (BD, Streamlit, Grafana, tickets).
"""
import json
import logging
import threading
import time
from datetime import datetime

import paho.mqtt.client as mqtt

from core.iot_modelo import ServidorSimulado, parsear_control
from core.mqtt_config import (
    INTERVALO_SEGUNDOS, MQTT_HOST, MQTT_PORT, MQTT_TOPIC, MQTT_TOPIC_CONTROL, SERVIDORES,
)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - IoT_SENSOR - %(levelname)s - %(message)s')

servidores = {nombre: ServidorSimulado(nombre) for nombre in SERVIDORES}
candado = threading.Lock()   # on_message corre en el hilo de paho; el bucle principal, en otro


def on_connect(client, userdata, flags, rc):
    if rc == 0:
        logging.info(f"Conectado al broker MQTT {MQTT_HOST}:{MQTT_PORT}")
        client.subscribe(MQTT_TOPIC_CONTROL, qos=1)   # también se restablece al reconectar
        logging.info(f"Escuchando órdenes en {MQTT_TOPIC_CONTROL}")
    else:
        logging.error(f"Conexión MQTT rechazada (rc={rc})")


def on_disconnect(client, userdata, rc):
    if rc != 0:
        logging.warning("Conexión MQTT perdida; paho reintentará automáticamente.")


def on_message(client, userdata, msg):
    orden = parsear_control(msg.payload)
    if orden is None:
        logging.warning(f"Orden de control ignorada: {msg.payload!r}")
        return
    nombre, accion = orden
    with candado:
        destino = servidores.values() if nombre == "TODOS" else [servidores.get(nombre)]
        for servidor in destino:
            if servidor is None:
                logging.warning(f"Servidor desconocido en la orden: {nombre}")
                return
            servidor.fijar_falla(accion == "falla")
    logging.info(f"Orden recibida: {accion} en {nombre}")


def publicar_lecturas(client):
    with candado:
        lecturas = [(s.nombre, s.siguiente_lectura(), s.en_falla) for s in servidores.values()]
    for nombre, temp, en_falla in lecturas:
        payload = json.dumps({
            "servidor": nombre,
            "temperatura": temp,
            "falla": en_falla,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        })
        client.publish(MQTT_TOPIC, payload, qos=1)
    logging.info("Publicado: " + ", ".join(f"{n}={t}°C{'*' if f else ''}" for n, t, f in lecturas))


def monitor_temperatura():
    logging.info(f"Iniciando nodo IoT simulado ({len(servidores)} servidores)...")
    client = mqtt.Client(client_id="omnidesk-iot-simulator")
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    # Reintenta hasta que el broker (EMQX) esté disponible
    while True:
        try:
            client.connect(MQTT_HOST, MQTT_PORT, keepalive=60)
            break
        except OSError as e:
            logging.warning(f"Broker no disponible ({e}); reintentando en 5 s...")
            time.sleep(5)

    client.loop_start()
    try:
        while True:
            publicar_lecturas(client)
            time.sleep(INTERVALO_SEGUNDOS)
    except KeyboardInterrupt:
        logging.info("Monitoreo IoT detenido.")
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    monitor_temperatura()
