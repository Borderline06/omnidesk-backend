import os
from dotenv import load_dotenv

load_dotenv()

MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC = "iot/omnidesk/servidores/temperatura"
# Gemelo digital: la sede VR (y cualquier cliente MQTT) publica aquí órdenes para simular una falla
# de ventilación o normalizar un servidor. Payload: {"servidor": "SRV-03", "accion": "falla"|"normalizar"}
MQTT_TOPIC_CONTROL = "iot/omnidesk/servidores/control"
MQTT_ENABLED = os.getenv("MQTT_ENABLED", "true").lower() == "true"

# Servidores que simula el nodo IoT (uno por rack del data center de la sede VR)
SERVIDORES = [
    s.strip() for s in os.getenv(
        "IOT_SERVIDORES", "SRV-01,SRV-02,SRV-03,SRV-04,SRV-05,SRV-06,SRV-07,SRV-08"
    ).split(",") if s.strip()
]

# Modelo térmico del simulador
TEMP_MIN = 20.0                 # límites físicos de la lectura
TEMP_MAX = 40.0
TEMP_BASE = 27.0                # temperatura normal de un rack refrigerado
TEMP_FALLA = 38.0               # temperatura a la que tiende un rack sin ventilación
INTERVALO_SEGUNDOS = int(os.getenv("IOT_INTERVALO", "10"))
PROB_FALLA = float(os.getenv("IOT_PROB_FALLA", "0.0005"))      # falla espontánea por lectura y servidor
DURACION_FALLA_MIN = float(os.getenv("IOT_DURACION_FALLA_MIN", "5"))  # se normaliza sola pasado este tiempo

# Umbral de alerta: el mismo en backend, Streamlit, Grafana y la sede VR
TEMP_ALERTA = float(os.getenv("TEMP_ALERTA", "32.0"))

# Tras una alerta no se crea otro ticket del mismo servidor hasta pasar estos minutos (ni mientras siga abierto)
IOT_COOLDOWN_MIN = int(os.getenv("IOT_COOLDOWN_MIN", "15"))
