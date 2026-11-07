"""Genera omnidesk_agente_faq.json (flujo importable en n8n).

Se mantiene como script para que la base de conocimiento y el prompt
estén versionados en Git y sean fáciles de revisar.
    python n8n/generar_flujo.py
"""
import json
import uuid
from pathlib import Path

N_NORMALIZAR = "Normalizar mensaje"
N_FAQ = "Filtrar palabras clave y buscar en tabla FAQ"
N_SWITCH = "Enrutar por intención"

# ---------------------------------------------------------------------------
# Base de conocimiento (tabla de datos dentro de n8n)
# ---------------------------------------------------------------------------
TABLA_FAQ = [
    {
        "intencion": "horarios",
        "palabras_clave": ["horario", "hora", "atienden", "abren", "cierran", "dias", "sabado", "domingo", "feriado", "24/7", "24x7"],
        "respuesta": (
            "🕘 Horarios de OmniDesk Solutions\n"
            "• Atención comercial: lunes a viernes de 8:00 a 18:00 y sábados de 9:00 a 13:00.\n"
            "• Soporte técnico: según tu plan → Básico 8x5, Profesional 12x6 y Empresarial 24x7 (incluye feriados).\n"
            "• El bot de reportes de incidencias funciona las 24 horas."
        ),
    },
    {
        "intencion": "precios",
        "palabras_clave": ["precio", "costo", "cuesta", "cuanto", "plan", "planes", "tarifa", "mensualidad", "pagar", "pago", "cotizacion", "presupuesto"],
        "respuesta": (
            "💰 Planes mensuales (precios incluyen IGV)\n"
            "• Básico – S/ 490: hasta 25 usuarios, tickets por Telegram, soporte 8x5.\n"
            "• Profesional – S/ 1,290: hasta 100 usuarios, notas de voz con IA, dashboard Streamlit, 5 sensores IoT, soporte 12x6.\n"
            "• Empresarial – desde S/ 2,990: usuarios ilimitados, IoT ilimitado con Grafana, SLA de 1 hora, soporte 24x7.\n"
            "Implementación única: S/ 800 (gratis en el plan Empresarial). Aceptamos transferencia, tarjeta y factura a 30 días."
        ),
    },
    {
        "intencion": "ubicacion",
        "palabras_clave": ["ubicacion", "ubicados", "direccion", "donde", "oficina", "local", "llegar", "mapa", "sede"],
        "respuesta": (
            "📍 Nuestra oficina\n"
            "Av. Ejemplo Empresarial 1250, piso 7, San Isidro, Lima (dirección ficticia del caso académico).\n"
            "Atendemos de forma remota a todo el Perú y hacemos visitas técnicas en Lima Metropolitana."
        ),
    },
    {
        "intencion": "servicios",
        "palabras_clave": ["servicio", "servicios", "ofrecen", "hacen", "incluye", "funciona", "producto", "iot", "sensor", "telegram", "dashboard", "grafana", "ia"],
        "respuesta": (
            "🛠️ Servicios de OmniDesk\n"
            "1. Mesa de ayuda omnicanal: tus empleados reportan incidencias por Telegram (texto o voz).\n"
            "2. Clasificación automática con IA (categoría y urgencia) y guardarraíl de seguridad ante humo o fuego.\n"
            "3. Dashboard para técnicos (Streamlit) con KPIs, chat y reportes CSV.\n"
            "4. Monitoreo IoT de temperatura de servidores (MQTT + Grafana) con alertas por correo.\n"
            "5. Reporte diario automático para gerencia."
        ),
    },
    {
        "intencion": "sla",
        "palabras_clave": ["sla", "demora", "tiempo de respuesta", "rapido", "urgente", "garantia", "tardan"],
        "respuesta": (
            "⏱️ Tiempos de respuesta (SLA)\n"
            "• Urgencia Alta: 1 h (Empresarial), 2 h (Profesional), 4 h (Básico).\n"
            "• Urgencia Media: 8 h hábiles.  • Urgencia Baja: 24 h hábiles.\n"
            "Las emergencias físicas (humo, fuego) se escalan de inmediato en todos los planes."
        ),
    },
    {
        "intencion": "demo",
        "palabras_clave": ["demo", "prueba", "gratis", "agendar", "cita", "reunion", "asesor", "contratar", "contacto", "telefono", "correo", "whatsapp"],
        "respuesta": (
            "📅 Agenda una demo gratuita\n"
            "Ofrecemos 14 días de prueba sin costo. Escríbenos a ventas@omnidesk-demo.pe o llama al (01) 000-0000 "
            "(datos ficticios) indicando tu empresa, número de usuarios y un horario. Un asesor te confirmará en menos de 24 h."
        ),
    },
]

PALABRAS_SALUDO = ["/start", "hola", "buenas", "buenos dias", "buenas tardes", "buenas noches", "menu", "inicio", "hey"]

CODIGO_NORMALIZAR = r"""
// Extrae los datos útiles del update de Telegram y normaliza el texto
const msg = $json.message ?? {};
const texto = (msg.text ?? '').trim();
const normalizado = texto
  .toLowerCase()
  .normalize('NFD').replace(/[̀-ͯ]/g, '')   // quita tildes
  .replace(/[¿?¡!.,;:]/g, ' ')
  .replace(/\s+/g, ' ')
  .trim();

return [{
  json: {
    chatId: msg.chat?.id,
    nombre: msg.from?.first_name ?? 'cliente',
    texto,
    normalizado,
    esTexto: texto.length > 0,          // false si envió voz, foto, sticker, etc.
  }
}];
"""

CODIGO_FAQ = (
    "// Tabla de datos del negocio (FAQ). Cada fila: intención, palabras clave y respuesta oficial.\n"
    f"const TABLA_FAQ = {json.dumps(TABLA_FAQ, ensure_ascii=False, indent=2)};\n"
    f"const SALUDOS = {json.dumps(PALABRAS_SALUDO, ensure_ascii=False)};\n"
    r"""
const t = $json.normalizado;
let tipo = 'ia';            // por defecto la consulta se deriva al agente de IA
let intencion = null;
let respuesta = null;
let puntaje = 0;

if (!$json.esTexto) {
  tipo = 'vacio';           // voz, foto, sticker o mensaje vacío
} else if (SALUDOS.some(s => t === s || t.startsWith(s + ' ')) && t.split(' ').length <= 4) {
  tipo = 'saludo';
} else {
  // a) Filtrar palabras clave: se cuenta cuántas palabras de cada fila aparecen en el mensaje
  //    (una palabra coincide si el término del usuario empieza con ella: "plan" → "planes")
  const tokens = t.split(' ');
  for (const fila of TABLA_FAQ) {
    const aciertos = fila.palabras_clave.filter(p =>
      p.includes(' ') ? t.includes(p) : tokens.some(w => w.startsWith(p))
    ).length;
    if (aciertos > puntaje) { puntaje = aciertos; intencion = fila.intencion; respuesta = fila.respuesta; }
  }
  // b) Un mensaje corto con coincidencia se responde con la tabla; uno largo o
  //    con varias preguntas se deriva a la IA para una respuesta personalizada.
  const palabras = t.split(' ').length;
  const esSeguimiento = /^(y|entonces|pero|y si)\s/.test(t);   // "¿y el plan…?" usa la memoria de la IA
  if (puntaje >= 1 && palabras <= 8 && !esSeguimiento) tipo = 'faq';
}

// Contexto completo para el agente de IA (se le pasa la misma tabla para que no invente datos)
const contexto = TABLA_FAQ.map(f => `[${f.intencion.toUpperCase()}]\n${f.respuesta}`).join('\n\n');

return [{ json: { ...$json, tipo, intencion, respuesta, puntaje, contexto } }];
"""
)

PROMPT_SISTEMA = """Eres "Omni", el asistente virtual comercial de OmniDesk Solutions S.A.C., empresa peruana (caso académico) que ofrece una mesa de ayuda TI omnicanal con IA y monitoreo IoT para empresas.

OBJETIVO: responder dudas de potenciales clientes sobre horarios, precios y planes, ubicación, servicios, tiempos de respuesta (SLA) y cómo agendar una demo.

REGLAS:
1. Responde SOLO con la información de la BASE DE CONOCIMIENTO. No inventes precios, direcciones, descuentos ni funcionalidades.
2. Si el usuario pregunta varias cosas, responde cada una de forma ordenada.
3. Si te piden recomendar un plan, pregunta o usa el número de usuarios y el horario que necesitan, y justifica con los datos de la base.
4. Tono: profesional, cercano y en español peruano neutro. Tutea al usuario y usa su nombre: {{ $('Normalizar mensaje').item.json.nombre }}.
5. Máximo 120 palabras. Texto plano con viñetas "•" y como mucho 2 emojis. No uses Markdown (*, #, _).
6. Si el usuario reporta una falla técnica de su empresa (no puedo entrar, se cayó la red, etc.), indícale que la reporte en el bot de soporte de OmniDesk, donde se genera su ticket.
7. Si la pregunta no tiene relación con OmniDesk (por ejemplo deportes, tareas, política) o no se entiende, responde EXACTAMENTE con la palabra: NO_ENTIENDO

BASE DE CONOCIMIENTO:
{{ $('""" + N_FAQ + """').item.json.contexto }}"""

MSG_BIENVENIDA = (
    "={{ '👋 ¡Hola, ' + $json.nombre + '! Soy Omni, el asistente virtual de OmniDesk Solutions.' }}\n"
    "Puedo ayudarte con:\n"
    "🕘 Horarios   💰 Precios y planes\n"
    "📍 Ubicación   🛠️ Servicios\n"
    "⏱️ Tiempos de respuesta   📅 Agendar una demo\n\n"
    "Escríbeme tu pregunta con tus palabras, por ejemplo: \"¿Qué plan me conviene para 60 empleados?\""
)
MSG_NO_ENTIENDO = (
    "🤔 Disculpa, no logré entender tu consulta o no está relacionada con OmniDesk.\n"
    "Por ahora solo leo mensajes de texto. Prueba con: horarios, precios, ubicación, servicios, SLA o demo."
)
MSG_CIERRE = (
    "¿Deseas agendar una demo gratuita? 📅 ¿Puedo ayudarte con otra consulta?\n"
    "Si tienes una incidencia técnica en tu empresa, repórtala en nuestro bot de soporte OmniDesk."
)


def _id():
    return str(uuid.uuid4())


def telegram_send(nombre, texto, pos, chat_expr, con_teclado=False):
    params = {
        "chatId": chat_expr,
        "text": texto,
        "additionalFields": {"appendAttribution": False},
    }
    if con_teclado:
        params["replyMarkup"] = "replyKeyboard"
        params["replyKeyboard"] = {"rows": [
            {"row": {"buttons": [{"text": "🕘 Horarios"}, {"text": "💰 Precios"}]}},
            {"row": {"buttons": [{"text": "📍 Ubicación"}, {"text": "🛠️ Servicios"}]}},
            {"row": {"buttons": [{"text": "📅 Agendar demo"}]}},
        ]}
        params["replyKeyboardOptions"] = {"resize_keyboard": True}
    return {
        "parameters": params, "id": _id(), "name": nombre,
        "type": "n8n-nodes-base.telegram", "typeVersion": 1.2, "position": pos,
        "credentials": {"telegramApi": {"id": "", "name": "Telegram OmniDesk FAQ"}},
    }


def condicion(valor_izq, operacion, valor_der=""):
    op = {"type": "string", "operation": operacion}
    if operacion in ("empty", "notEmpty"):
        op["singleValue"] = True
    return {
        "options": {"caseSensitive": False, "leftValue": "", "typeValidation": "loose"},
        "conditions": [{"id": _id(), "leftValue": valor_izq, "rightValue": valor_der, "operator": op}],
        "combinator": "and",
    }


def regla(salida, valor):
    return {"conditions": condicion("={{ $json.tipo }}", "equals", valor), "renameOutput": True, "outputKey": salida}


CHAT = "={{ $('" + N_NORMALIZAR + "').item.json.chatId }}"

nodos = [
    {
        "parameters": {"updates": ["message"], "additionalFields": {}},
        "id": _id(), "name": "Telegram: recibir mensaje", "type": "n8n-nodes-base.telegramTrigger",
        "typeVersion": 1.2, "position": [0, 300], "webhookId": _id(),
        "credentials": {"telegramApi": {"id": "", "name": "Telegram OmniDesk FAQ"}},
    },
    {
        "parameters": {"jsCode": CODIGO_NORMALIZAR.strip()},
        "id": _id(), "name": N_NORMALIZAR, "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [220, 300],
    },
    {
        "parameters": {"jsCode": CODIGO_FAQ.strip()},
        "id": _id(), "name": N_FAQ, "type": "n8n-nodes-base.code", "typeVersion": 2, "position": [440, 300],
    },
    {
        "parameters": {
            "rules": {"values": [regla("Saludo", "saludo"), regla("FAQ directa", "faq"), regla("No es texto", "vacio")]},
            "options": {"fallbackOutput": "extra", "renameFallbackOutput": "Consulta abierta → IA"},
        },
        "id": _id(), "name": N_SWITCH, "type": "n8n-nodes-base.switch", "typeVersion": 3.2, "position": [680, 300],
    },
    telegram_send("Enviar bienvenida y menú", MSG_BIENVENIDA, [960, 0], CHAT, con_teclado=True),
    telegram_send("Enviar respuesta de la tabla FAQ", "={{ $json.respuesta }}", [960, 180], CHAT),
    telegram_send("Enviar mensaje predeterminado", MSG_NO_ENTIENDO, [1500, 380], CHAT, con_teclado=True),
    {
        "parameters": {
            "promptType": "define",
            "text": "={{ $json.texto }}",
            "options": {"systemMessage": "=" + PROMPT_SISTEMA},
        },
        "id": _id(), "name": "Agente IA OmniDesk (Gemini)", "type": "@n8n/n8n-nodes-langchain.agent",
        "typeVersion": 1.7, "position": [960, 560],
    },
    {
        "parameters": {"modelName": "models/gemini-3.6-flash", "options": {"temperature": 0.3, "maxOutputTokens": 2048}},
        "id": _id(), "name": "Modelo Google Gemini", "type": "@n8n/n8n-nodes-langchain.lmChatGoogleGemini",
        "typeVersion": 1, "position": [900, 780],
        "credentials": {"googlePalmApi": {"id": "", "name": "Google Gemini (PaLM) API"}},
    },
    {
        "parameters": {"sessionIdType": "customKey", "sessionKey": CHAT, "contextWindowLength": 6},
        "id": _id(), "name": "Memoria de conversación", "type": "@n8n/n8n-nodes-langchain.memoryBufferWindow",
        "typeVersion": 1.3, "position": [1060, 780],
    },
    {
        "parameters": {"conditions": condicion("={{ $json.output }}", "contains", "NO_ENTIENDO"), "options": {}},
        "id": _id(), "name": "¿La IA no entendió?", "type": "n8n-nodes-base.if", "typeVersion": 2.2, "position": [1260, 560],
    },
    telegram_send("Enviar respuesta de la IA", "={{ $json.output }}", [1500, 640], CHAT),
    telegram_send("Enviar mensaje de cierre", MSG_CIERRE, [1760, 300], CHAT, con_teclado=True),
]

notas = [
    ("## 1. Entrada\nEl **Telegram Trigger** registra el webhook en Telegram (BotFather token) y recibe cada mensaje. "
     "Luego se normaliza el texto: minúsculas, sin tildes ni signos.", [-60, 60], 460, 200),
    ("## 2. Filtro de palabras clave + tabla FAQ\nLa tabla de datos (6 intenciones) vive dentro del nodo Code. "
     "Se cuenta cuántas palabras clave coinciden. Mensaje corto con coincidencia → respuesta oficial de la tabla (sin costo de IA).",
     [400, 60], 460, 200),
    ("## 3. Agente de IA\nConsultas abiertas o complejas van al **AI Agent** con Gemini. El prompt de sistema contiene "
     "la misma tabla como base de conocimiento, para que no invente datos. La memoria guarda los últimos 6 mensajes por chat.",
     [880, 880], 520, 200),
    ("## 4. Respuesta predeterminada y cierre\nSi el mensaje no es texto o la IA devuelve NO_ENTIENDO se envía un mensaje "
     "predeterminado con el menú. Toda respuesta válida termina con el mensaje de cierre.", [1460, 60], 480, 200),
]
for i, (texto, pos, ancho, alto) in enumerate(notas):
    nodos.append({
        "parameters": {"content": texto, "height": alto, "width": ancho, "color": i + 3},
        "id": _id(), "name": f"Nota {i + 1}", "type": "n8n-nodes-base.stickyNote", "typeVersion": 1, "position": pos,
    })


def a(destino, idx=0):
    return {"node": destino, "type": "main", "index": idx}


conexiones = {
    "Telegram: recibir mensaje": {"main": [[a(N_NORMALIZAR)]]},
    N_NORMALIZAR: {"main": [[a(N_FAQ)]]},
    N_FAQ: {"main": [[a(N_SWITCH)]]},
    N_SWITCH: {"main": [
        [a("Enviar bienvenida y menú")],
        [a("Enviar respuesta de la tabla FAQ")],
        [a("Enviar mensaje predeterminado")],
        [a("Agente IA OmniDesk (Gemini)")],
    ]},
    "Enviar respuesta de la tabla FAQ": {"main": [[a("Enviar mensaje de cierre")]]},
    "Agente IA OmniDesk (Gemini)": {"main": [[a("¿La IA no entendió?")]]},
    "¿La IA no entendió?": {"main": [[a("Enviar mensaje predeterminado")], [a("Enviar respuesta de la IA")]]},
    "Enviar respuesta de la IA": {"main": [[a("Enviar mensaje de cierre")]]},
    "Modelo Google Gemini": {"ai_languageModel": [[{"node": "Agente IA OmniDesk (Gemini)", "type": "ai_languageModel", "index": 0}]]},
    "Memoria de conversación": {"ai_memory": [[{"node": "Agente IA OmniDesk (Gemini)", "type": "ai_memory", "index": 0}]]},
}

flujo = {
    "name": "OmniDesk – Agente FAQ Telegram (TA4)",
    "nodes": nodos,
    "connections": conexiones,
    "active": False,
    "settings": {"executionOrder": "v1", "timezone": "America/Lima"},
    "pinData": {},
    "tags": [],
}

if __name__ == "__main__":
    salida = Path(__file__).with_name("omnidesk_agente_faq.json")
    salida.write_text(json.dumps(flujo, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Flujo generado: {salida}")
