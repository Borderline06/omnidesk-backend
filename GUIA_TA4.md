# Guía TA4 – OmniDesk (bot RPA + agente n8n)

Archivos nuevos o modificados en este repositorio:

| Ruta | Qué es |
|---|---|
| `rpa_sunat/bot_consulta_ruc.py` | Bot RPA de Consulta RUC (Python + Playwright) |
| `rpa_sunat/rucs_entrada.xlsx` | 20 RUC de empresas peruanas a consultar |
| `rpa_sunat/rucs_prueba_errores.xlsx` | 6 casos para probar las validaciones |
| `rpa_sunat/requirements.txt` | Dependencias del bot (playwright, openpyxl) |
| `n8n/omnidesk_agente_faq.json` | Flujo listo para importar en n8n |
| `n8n/generar_flujo.py` | Script que genera el JSON (tabla FAQ y prompt editables) |
| `docker-compose.yml` | + servicios `n8n` y `cloudflared` |
| `.env.example` | + variable `N8N_WEBHOOK_URL` |

Agrega a `.gitignore`:
```
rpa_sunat/evidencias/
rpa_sunat/resultados_ruc_*.xlsx
rpa_sunat/*.log
```

---

## Parte 1 · Bot RPA (Windows, Git Bash o PowerShell, desde VS Code)

```bash
cd rpa_sunat
py -m venv venv
source venv/Scripts/activate          # PowerShell: venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium

python bot_consulta_ruc.py                                   # 20 RUC, con navegador visible
python bot_consulta_ruc.py --entrada rucs_prueba_errores.xlsx  # prueba de validaciones
```

- Si la descarga de Chromium falla, usa tu Chrome instalado: `python bot_consulta_ruc.py --canal chrome`.
- Si SUNAT muestra un captcha, el bot se pausa: resuélvelo en la ventana y presiona ENTER en la terminal.
- Salidas: `resultados_ruc_AAAAMMDD_HHMM.xlsx` (hojas *Resultados RUC* y *Resumen*), `evidencias/<fecha>/<ruc>.png` y `bot_consulta_ruc.log`.
- **Si alguna fila sale ERROR "No se encontró la ficha"**: SUNAT cambió el HTML. Abre una captura de `evidencias/` y avísame; los selectores están todos en `consultar_ruc()` y `JS_PARES_ETIQUETA_VALOR`.
- **Verifica 3 RUC a mano** en la web de SUNAT y compara con el Excel (caso RPA-07 del informe).

## Parte 2 · Agente n8n en Telegram

1. **Crear un bot NUEVO en BotFather** (`/newbot`), distinto del bot de soporte de la TA3: Telegram solo permite webhook *o* polling por bot, y el bot de la TA3 usa polling. Guarda el token.
2. Levantar el túnel y leer su URL:
   ```bash
   docker compose up -d cloudflared
   docker compose logs cloudflared | grep trycloudflare      # PowerShell: | findstr trycloudflare
   ```
3. Copiar la URL en `.env` **sin barra final**: `N8N_WEBHOOK_URL=https://xxxx.trycloudflare.com`
4. Levantar n8n: `docker compose up -d n8n` y abrir http://localhost:5678 (crea la cuenta de owner local).
5. **Credenciales** (menú *Credentials → Add*):
   - *Telegram API*: nombre `Telegram OmniDesk FAQ`, token del bot nuevo.
   - *Google Gemini (PaLM) API*: la misma `GEMINI_API_KEY` del backend.
6. **Importar el flujo**: *Workflows → Import from file* → `n8n/omnidesk_agente_faq.json`. Abre cada nodo con advertencia roja y selecciona la credencial (los 5 nodos Telegram, el trigger y Gemini).
7. En el nodo **🧠 Modelo Google Gemini**, si el modelo `gemini-3.6-flash` no aparece en la lista, elige el mismo modelo que usan en `GEMINI_MODEL`.
8. **Activar** el flujo (interruptor *Active*). n8n registra el webhook en Telegram automáticamente.
9. Probar en Telegram: `/start`, `💰 Precios`, `¿Dónde están ubicados?`, `Tengo 60 empleados y necesito soporte los sábados, ¿qué plan me conviene y cuánto cuesta?`, `¿Quién ganó el partido de ayer?`, un sticker.

Problemas frecuentes:
- *"Bad Request: bad webhook: HTTPS url must be provided"* → `N8N_WEBHOOK_URL` vacío o n8n no se reinició después de editarlo (`docker compose up -d n8n`).
- Si reinicias `cloudflared`, la URL cambia: actualiza `.env`, reinicia n8n y desactiva/activa el flujo.
- Si el teclado de botones no aparece, revisa en el nodo Telegram → *Reply Markup = Reply Keyboard*.

---

## Capturas para el informe (recuadros amarillos del Word)

Reemplaza cada recuadro: clic dentro del recuadro → selecciona la tabla → suprimir → *Insertar → Imágenes*. Deja la leyenda que está debajo.

| Código | Título en el Word | Qué debe verse |
|---|---|---|
| C1 | Estructura del bot RPA en VS Code (funciones validar_ruc y extraer_ficha) | VS Code con bot_consulta_ruc.py abierto mostrando validar_ruc() y el inicio de extraer_ficha(); explorador lateral con la carpeta rpa_sunat visible. |
| C2 | Excel de entrada con los 20 RUC a consultar | rucs_entrada.xlsx abierto en Excel con las 20 filas visibles. |
| C3 | Bot en ejecución consultando la página de SUNAT | Ventana de Chromium controlada por el bot con la ficha de un RUC cargada + terminal de VS Code a un lado mostrando el log [n/20]. |
| C4 | Log de la terminal al finalizar la ejecución | Últimas líneas de la terminal: «Terminado: 20/20 consultas OK en …s» y la ruta del Excel generado. |
| C5 | Excel de resultados generado por el bot | resultados_ruc_*.xlsx, hoja «Resultados RUC» con las 20 filas y la columna Condición coloreada. Ajusta el zoom para que se lean todas las columnas. |
| C6 | Hoja Resumen con métricas de la ejecución | Hoja «Resumen» del Excel de resultados (duración, consultas OK, HABIDO / NO HABIDO, tiempo promedio). |
| C7 | Carpeta de evidencias con una captura por RUC | Explorador de Windows en rpa_sunat/evidencias/<fecha> mostrando los 20 PNG en vista de iconos medianos. |
| C8 | Excel de resultados de la prueba con datos incorrectos | Resultado de ejecutar el bot con --entrada rucs_prueba_errores.xlsx: filas en rojo con la columna Observación explicando cada error. |
| C9 | Contenedores de OmniDesk y n8n en ejecución | Docker Desktop (o terminal con «docker compose ps») mostrando omnidesk-n8n y omnidesk-tunnel en estado Running junto a los servicios de la TA3. |
| C10 | Flujo implementado en el editor de n8n | Lienzo completo del flujo «OmniDesk – Agente FAQ Telegram (TA4)» con las notas de colores visibles (zoom para encajar todo). Tómala con el flujo activo. |
| C11 | Configuración del nodo AI Agent con el prompt de sistema | Nodo «🤖 Agente IA OmniDesk (Gemini)» abierto mostrando el System Message, y al lado los sub-nodos de Gemini y memoria conectados. |
| C12 | Creación del bot con BotFather | Chat con @BotFather mostrando /newbot y el mensaje de confirmación (tapa el token con un recuadro negro antes de pegarla). |
| C13 | Túnel HTTPS y credencial de Telegram en n8n | Logs de cloudflared con la URL https://….trycloudflare.com y, al lado, la credencial «Telegram OmniDesk FAQ» guardada en n8n (sin mostrar el token). |
| C14 | Bienvenida y respuesta directa desde la tabla FAQ | Chat: /start → bienvenida con menú; luego «💰 Precios» → respuesta de la tabla + mensaje de cierre. |
| C15 | Respuesta personalizada generada por la IA | Chat: «Tengo 60 empleados y necesito soporte los sábados, ¿qué plan me conviene y cuánto cuesta?» → recomendación del plan Profesional. |
| C16 | Respuesta predeterminada ante preguntas fuera de contexto | Chat: «¿Quién ganó el partido de ayer?» y un sticker → mensaje predeterminado con el menú. |
| C17 | Historial de ejecuciones del flujo en n8n | Pestaña Executions de n8n con varias ejecuciones exitosas (verde) y una abierta mostrando el recorrido por el Switch. |

Consejos: Windows + Shift + S para recortar; tapa tokens y claves; usa tema claro en VS Code para que se lea bien impreso.

## Antes de entregar

1. Buscar en el Word los textos **resaltados en amarillo** y reemplazarlos por los valores reales (tiempo medido, 20/20 OK, resultados de pruebas, enlace del video). Quitar el resaltado.
2. Revisar la tabla «Distribución de actividades» y ajustarla a lo que hizo cada uno.
3. Actualizar el índice: clic derecho sobre el índice → *Actualizar campo* → *Actualizar toda la tabla* (también Ctrl+A y F9 para la numeración de ilustraciones).
4. Exportar a PDF como **Proyecto_RPA_1_Grupo1.pdf** y comprimir en `Grupo1/` con el PDF, `resultados_ruc_*.xlsx`, `omnidesk_agente_faq.json` y el video.
