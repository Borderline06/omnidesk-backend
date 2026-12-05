"""Modelo térmico de los servidores simulados (sin dependencias de MQTT, para poder probarlo).

Cada servidor tiene una temperatura que vuelve gradualmente a su valor normal (~27 °C) con un
poco de ruido. Cuando entra en "falla" (ventilador detenido), la temperatura sube paso a paso
hacia ~38 °C, cruza el umbral de alerta y el backend crea el ticket. La falla puede ordenarla
la sede VR por MQTT, aparecer de forma espontánea o terminar sola tras unos minutos.
"""
import json
import random
import time

from core.mqtt_config import (
    DURACION_FALLA_MIN, PROB_FALLA, TEMP_BASE, TEMP_FALLA, TEMP_MAX, TEMP_MIN,
)

FACTOR_APROXIMACION = 0.35   # fracción de la distancia al objetivo que se recorre en cada lectura
RUIDO = 0.4                  # amplitud del ruido del sensor (°C)
ACCIONES = ("falla", "normalizar")


class ServidorSimulado:
    def __init__(self, nombre, temperatura=None, rng=None):
        self.nombre = nombre
        self.rng = rng or random.Random()
        self.temperatura = temperatura if temperatura is not None else TEMP_BASE + self.rng.uniform(-1, 1)
        self.en_falla = False
        self.inicio_falla = None

    def fijar_falla(self, activa, ahora=None):
        self.en_falla = activa
        self.inicio_falla = (ahora if ahora is not None else time.time()) if activa else None

    def siguiente_lectura(self, ahora=None):
        ahora = ahora if ahora is not None else time.time()
        if self.en_falla and ahora - self.inicio_falla > DURACION_FALLA_MIN * 60:
            self.fijar_falla(False)
        elif not self.en_falla and self.rng.random() < PROB_FALLA:
            self.fijar_falla(True, ahora)

        objetivo = TEMP_FALLA if self.en_falla else TEMP_BASE
        self.temperatura += (objetivo - self.temperatura) * FACTOR_APROXIMACION
        self.temperatura += self.rng.uniform(-RUIDO, RUIDO)
        self.temperatura = min(max(self.temperatura, TEMP_MIN), TEMP_MAX)
        return round(self.temperatura, 1)


def parsear_control(payload):
    """Valida una orden del tópico de control. Devuelve (servidor, accion) o None."""
    try:
        datos = json.loads(payload.decode("utf-8", errors="replace") if isinstance(payload, bytes) else payload)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(datos, dict):
        return None
    servidor = str(datos.get("servidor", "")).strip().upper()
    accion = str(datos.get("accion", "")).strip().lower()
    if not servidor or accion not in ACCIONES:
        return None
    return servidor, accion
