import random

from core import iot_modelo
from core.iot_modelo import ServidorSimulado, parsear_control
from core.mqtt_config import TEMP_ALERTA


def _servidor(monkeypatch):
    monkeypatch.setattr(iot_modelo, "PROB_FALLA", 0.0)  # sin fallas espontáneas en las pruebas
    return ServidorSimulado("SRV-01", temperatura=27.0, rng=random.Random(42))


def test_en_operacion_normal_no_supera_el_umbral(monkeypatch):
    srv = _servidor(monkeypatch)
    lecturas = [srv.siguiente_lectura(ahora=i * 10) for i in range(500)]
    assert max(lecturas) < TEMP_ALERTA
    assert 25 < sum(lecturas) / len(lecturas) < 29


def test_una_falla_cruza_el_umbral_en_menos_de_un_minuto(monkeypatch):
    srv = _servidor(monkeypatch)
    srv.fijar_falla(True, ahora=0)
    lecturas = [srv.siguiente_lectura(ahora=10 * (i + 1)) for i in range(6)]  # 6 lecturas = 60 s
    assert any(t > TEMP_ALERTA for t in lecturas)


def test_normalizar_vuelve_bajo_el_umbral(monkeypatch):
    srv = _servidor(monkeypatch)
    srv.fijar_falla(True, ahora=0)
    for i in range(10):
        srv.siguiente_lectura(ahora=10 * i)
    srv.fijar_falla(False)
    lecturas = [srv.siguiente_lectura(ahora=100 + 10 * i) for i in range(10)]
    assert lecturas[-1] < TEMP_ALERTA


def test_la_falla_termina_sola(monkeypatch):
    monkeypatch.setattr(iot_modelo, "DURACION_FALLA_MIN", 1)
    srv = _servidor(monkeypatch)
    srv.fijar_falla(True, ahora=0)
    srv.siguiente_lectura(ahora=30)
    assert srv.en_falla
    srv.siguiente_lectura(ahora=61)
    assert not srv.en_falla


def test_parsear_control_valido_e_invalido():
    assert parsear_control(b'{"servidor": "srv-03", "accion": "FALLA"}') == ("SRV-03", "falla")
    assert parsear_control(b'{"servidor": "TODOS", "accion": "normalizar"}') == ("TODOS", "normalizar")
    assert parsear_control(b'{"servidor": "SRV-03", "accion": "apagar"}') is None
    assert parsear_control(b'{"accion": "falla"}') is None
    assert parsear_control(b'no es json') is None
    assert parsear_control(b'[1, 2]') is None
