"""Evaluación de la clasificación de incidentes con IA (prompt engineering).

Compara, sobre un conjunto de 24 incidentes etiquetados a mano:
  1) el modo sin IA: reglas locales (_respaldo_local) + guardarraíl determinista, y
  2) el flujo real: Gemini con PROMPT_NIVEL_1 + guardarraíl determinista (analizar_incidente_ia).

Uso (desde la raíz del backend, con GEMINI_API_KEY en .env):
    python -m tests.eval_clasificacion_ia
Genera tests/resultados_eval_ia.csv y muestra un resumen para copiar al informe.
No empieza con test_ para que pytest (y el CI) no llamen a la API.
"""
import asyncio
import csv
import time
from pathlib import Path

from core.ai_service import _respaldo_local, analizar_incidente_ia, clasificar_emergencia


def clasificar_sin_ia(texto):
    """Lo que hace OmniDesk si Gemini no responde: reglas locales + guardarraíl de emergencias."""
    categoria, urgencia, _ = _respaldo_local(texto)
    emergencia = clasificar_emergencia(texto)
    if emergencia:
        return ("Hardware" if emergencia == "peligro" else "Redes"), "Alta"
    return categoria, urgencia

# (mensaje del usuario, categoría esperada, urgencia esperada)
CASOS = [
    ("Hay humo saliendo del CPU de recepción", "Hardware", "Alta"),
    ("Mi laptop huele a quemado y se apagó sola", "Hardware", "Alta"),
    ("Salen chispas del enchufe donde está conectada la impresora", "Hardware", "Alta"),
    ("Se cayó el servidor de archivos y nadie puede abrir las carpetas compartidas", "Redes", "Alta"),
    ("No hay internet en todo el tercer piso desde hace una hora", "Redes", "Alta"),
    ("El wifi de la sala de reuniones se desconecta cada 10 minutos", "Redes", "Media"),
    ("La VPN me conecta pero no carga el sistema contable", "Redes", "Media"),
    ("Mi internet está un poco lento por las tardes", "Redes", "Media"),
    ("La impresora del segundo piso imprime con rayas", "Hardware", "Media"),
    ("El monitor parpadea cuando lo enciendo", "Hardware", "Media"),
    ("Mi teclado tiene la tecla Enter trabada", "Hardware", "Baja"),
    ("El mouse inalámbrico a veces no responde", "Hardware", "Baja"),
    ("Creo que hackearon mi correo, enviaron mensajes que yo no escribí", "Accesos", "Alta"),
    ("Borré por error la carpeta del proyecto y necesito recuperarla urgente", "Soporte General", "Alta"),
    ("Olvidé mi contraseña del sistema de planillas", "Accesos", "Media"),
    ("Mi usuario quedó bloqueado después de tres intentos", "Accesos", "Media"),
    ("Necesito acceso a la carpeta compartida de Finanzas", "Accesos", "Baja"),
    ("¿Cómo cambio mi contraseña del correo corporativo?", "Accesos", "Baja"),
    ("Excel se cierra solo cuando abro archivos grandes", "Soporte General", "Media"),
    ("Outlook no sincroniza mi calendario desde ayer", "Soporte General", "Media"),
    ("¿Cómo instalo Teams en mi celular?", "Soporte General", "Baja"),
    ("Quisiera saber cómo agregar una firma a mis correos", "Soporte General", "Baja"),
    ("Mi PC tarda mucho en encender en las mañanas", "Hardware", "Media"),
    ("¿Pueden instalarme el programa de diseño Canva en mi laptop?", "Soporte General", "Baja"),
]


async def evaluar():
    filas = []
    for texto, cat_esp, urg_esp in CASOS:
        cat_r, urg_r = clasificar_sin_ia(texto)
        inicio = time.perf_counter()
        cat_ia, urg_ia, instruccion = await analizar_incidente_ia(texto)
        segundos = time.perf_counter() - inicio
        filas.append({
            "mensaje": texto, "categoria_esperada": cat_esp, "urgencia_esperada": urg_esp,
            "categoria_reglas": cat_r, "urgencia_reglas": urg_r,
            "categoria_ia": cat_ia, "urgencia_ia": urg_ia,
            "guardarrail": clasificar_emergencia(texto) or "", "segundos": round(segundos, 2),
            "instruccion_ia": instruccion.replace("\n", " "),
        })
        await asyncio.sleep(1)  # no saturar la cuota gratuita de la API
    return filas


def porcentaje(filas, clave_obtenida, clave_esperada):
    return 100 * sum(f[clave_obtenida] == f[clave_esperada] for f in filas) / len(filas)


def main():
    filas = asyncio.run(evaluar())
    salida = Path(__file__).with_name("resultados_eval_ia.csv")
    with salida.open("w", newline="", encoding="utf-8-sig") as archivo:
        writer = csv.DictWriter(archivo, fieldnames=list(filas[0]))
        writer.writeheader()
        writer.writerows(filas)

    altas = [f for f in filas if f["urgencia_esperada"] == "Alta"]
    print(f"\nCasos evaluados: {len(filas)}")
    print(f"{'Métrica':42} {'Reglas':>8} {'IA+guardarraíl':>15}")
    print(f"{'Exactitud de categoría':42} {porcentaje(filas, 'categoria_reglas', 'categoria_esperada'):7.1f}% "
          f"{porcentaje(filas, 'categoria_ia', 'categoria_esperada'):14.1f}%")
    print(f"{'Exactitud de urgencia':42} {porcentaje(filas, 'urgencia_reglas', 'urgencia_esperada'):7.1f}% "
          f"{porcentaje(filas, 'urgencia_ia', 'urgencia_esperada'):14.1f}%")
    print(f"{'Casos de urgencia Alta detectados':42} "
          f"{sum(f['urgencia_reglas'] == 'Alta' for f in altas):>5}/{len(altas)} "
          f"{sum(f['urgencia_ia'] == 'Alta' for f in altas):>11}/{len(altas)}")
    print(f"Tiempo promedio de respuesta de la IA: {sum(f['segundos'] for f in filas) / len(filas):.2f} s")
    print(f"Detalle por caso: {salida}")


if __name__ == "__main__":
    main()
