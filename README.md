# OmniDesk AI

Prototipo de mesa de ayuda omnicanal integrada con Telegram.

## Instalación y ejecución

1. Clona el repositorio y abre la carpeta en **VS Code**.
2. Crea `.env` en la raíz:

```env
TELEGRAM_TOKEN=aqui_va_el_token
```

3. En **Git Bash**, ejecuta:

```bash
py -m venv venv
source venv/Scripts/activate
pip install -r requirements.txt
py -m bot.main
```

4. Si aparece el mensaje de que el bot está escuchando, abre Telegram y envía:

```text
/start
```

**Requisitos:** Python instalado y Git Bash.

## IoT (MQTT + EMQX)

```
docker compose up -d --build     # emqx + bot + simulador IoT
```

- Broker EMQX: MQTT `1883`, WebSocket `8083`, dashboard `http://localhost:18083` (admin / public).
- El simulador publica cada 10 s la temperatura de 8 servidores (`SRV-01` a `SRV-08`, uno por rack de la sede VR) en `iot/omnidesk/servidores/temperatura`. En operación normal rondan 27 °C; ante una falla de ventilación suben hasta ~38 °C.
- **Gemelo digital:** el simulador escucha `iot/omnidesk/servidores/control`. La sede VR (o cualquier cliente MQTT) publica `{"servidor": "SRV-03", "accion": "falla"}` o `"normalizar"` (`"servidor": "TODOS"` afecta a todos). Ejemplo manual: `docker exec omnidesk-emqx emqx ctl publish -t iot/omnidesk/servidores/control -m '{"servidor":"SRV-03","accion":"falla"}'`.
- El bot se suscribe a ese tópico y guarda las lecturas en la tabla `iot_metrics` (SQLite).
- Sin Docker: `python -m core.iot_simulator` y `python -m bot.main` con `MQTT_HOST=localhost`.
- Tests: `pytest tests`.

## Alertas IoT y reportes al gerente

- Si la temperatura supera `TEMP_ALERTA` (32 °C por defecto, el mismo umbral que Grafana, Streamlit y la sede VR) se crea un ticket de urgencia Alta (`Abierto`) y se envía un correo a `EMAIL_GERENTE`. No se repite mientras el ticket siga abierto ni durante `IOT_COOLDOWN_MIN` minutos.
- Reporte al gerente (tickets del día + telemetría IoT + CSV adjunto): se activa como **automático diario** (a la hora elegida) o **manual** con el botón, desde el módulo *Reportes* del dashboard (solo admin).
- Variables nuevas en `.env`: `EMAIL_GERENTE`, `REPORTE_HORA` (opcional), `IOT_COOLDOWN_MIN` (opcional).
- Tests: `pytest tests/test_alertas_reportes.py`.

## Grafana como código

`grafana/provisioning/` aprovisiona el datasource SQLite y el dashboard **OmniDesk · Gemelo digital del data center** (carpeta *OmniDesk*): temperatura por servidor con umbral, última lectura por rack, alertas de la última hora y tickets IoT abiertos. Se carga solo al ejecutar `docker compose up`.

## CI/CD (GitHub Actions)

`.github/workflows/main.yml` se ejecuta en cada push o pull request a `main`:

1. **calidad**: flake8 + pruebas unitarias (`pytest tests`).
2. **integracion**: levanta EMQX como contenedor de servicio y prueba el flujo real simulador → MQTT → suscriptor → SQLite → ticket automático, incluida la orden de falla que envía la sede VR.
3. **imagen**: si todo pasa, construye la imagen Docker y la publica en `ghcr.io/borderline06/omnidesk-backend` (etiquetas `latest` y el SHA del commit).

Desplegar en otra PC sin compilar: `docker compose pull bot iot-simulator && docker compose up -d --no-build`.

## Evaluación de la IA

`python -m tests.eval_clasificacion_ia` clasifica 24 incidentes etiquetados con Gemini y compara la exactitud contra el modo sin IA (reglas + guardarraíl). Requiere `GEMINI_API_KEY`; genera `tests/resultados_eval_ia.csv`.
