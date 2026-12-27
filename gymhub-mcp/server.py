"""GymHub MCP Server — exposes 43 tools (35 read + 8 write) over stdio."""

import functools
import inspect
from typing import Annotated, Optional

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from pydantic import Field

import card_tools
import read_tools
import settings
import write_tools
from card_tools import PLAN_DAY_SCHEMA

load_dotenv()

TOKEN: str = settings.gymhub_token()

mcp = FastMCP("gymhub-mcp")


def _tool(module):
    """Register the decorated declaration as a tool served by the function of ``module`` with its name.

    A declaration is only what the model reads (signature and docstring): every argument reaches the tool
    function in ``args``, and write tools also get the user's token.
    """
    def register(declaration):
        signature = inspect.signature(declaration)

        @functools.wraps(declaration)
        def forward(*args, **kwargs):
            bound = signature.bind(*args, **kwargs)
            bound.apply_defaults()
            extra = (TOKEN,) if module is write_tools else ()
            return getattr(module, declaration.__name__)(dict(bound.arguments), *extra)

        return mcp.tool()(forward)

    return register


# ---------------------------------------------------------------------------
# Card tools (read-only: they build the data of a chat card; the user's click is the only write)
# ---------------------------------------------------------------------------


@_tool(card_tools)
def show_chart(
    chart_id: str, days: int = 90, title: Optional[str] = None, alt: Optional[str] = None,
    exercise_name: Optional[str] = None,
) -> dict:
    """Muestra al usuario un gráfico de sus datos en el chat (ya queda en pantalla: coméntalo en una o dos frases).

    chart_id: volume_trend (volumen por sesión), muscle_balance (volumen por músculo y semana),
    workout_frequency (entrenamientos por semana), session_duration (duración de las sesiones) o
    weight_progress (progresión en un ejercicio).
    exercise_name: solo para weight_progress; nombre exacto del ejercicio, en español o inglés.
    days: ventana hacia atrás (1–365).
    title: título corto del gráfico, en el idioma del usuario.
    alt: una frase en el idioma del usuario que diga qué muestra el gráfico (tipo y periodo), sin cifras que no hayas visto.
    Los números salen del backend, nunca de ti. Devuelve un resumen con los datos clave para comentarlo.
    """


@_tool(card_tools)
def propose_weekly_plan(
    title: str,
    start_date: str,
    days: Annotated[list[dict], Field(json_schema_extra={"items": PLAN_DAY_SCHEMA})],
    notes: Optional[str] = None,
) -> dict:
    """Propone al usuario un plan semanal como tarjeta en el chat. No escribe nada: lo añade él con el botón.

    Llámala en el mismo turno en que te piden el plan, sin escribirlo antes en texto ni pedir confirmación: la
    tarjeta es la propuesta. Pregunta antes solo si falta algo imprescindible que no dan la petición ni su
    historial. Al hablar del botón de la tarjeta, no cites su texto.

    title: nombre del plan, en el idioma del usuario.
    start_date: el lunes de la semana, YYYY-MM-DD.
    days: de 1 a 7 sesiones {weekday (0 = lunes … 6 = domingo), start_time "HH:MM", duration_min, title,
    exercises: [{exercise_name (nombre exacto del catálogo), sets: [{reps, weight_kg, duration_s, distance_m}]}]}.
    Máximo 12 ejercicios por sesión y 10 series por ejercicio. sets es una lista con un objeto por serie, no un número.
    Cada serie lleva solo los campos del tipo del ejercicio (lo da list_exercises), como números sin unidad ni rangos:
    weight_reps: reps y weight_kg; reps: reps (weight_kg opcional); duration: duration_s;
    weight_duration: weight_kg y duration_s; cardio: duration_s y/o distance_m.
    Si la rechaza, corrige todos los problemas que liste y envíala una sola vez más.
    notes: indicaciones generales, opcional.
    Salvo que el usuario pida menos, la semana cubre también los grupos finos: pierna por cuádriceps, femoral,
    glúteos y gemelos, y aductores, abductores y antebrazo cuando encajen. Músculos y ejercicios, solo los del
    catálogo (list_muscles, list_exercises).
    """


@_tool(card_tools)
def show_pr(exercise_name: str) -> dict:
    """Muestra al usuario su récord en un ejercicio como tarjeta (ya queda en pantalla).

    exercise_name: nombre exacto del ejercicio, en español o inglés.
    """


@_tool(card_tools)
def show_workout_summary(workout_id: Optional[str] = None, last: bool = False) -> dict:
    """Muestra al usuario el resumen de un entrenamiento como tarjeta (ya queda en pantalla).

    workout_id: el id (sale de get_workouts); o last: true para el último entrenamiento hecho.
    """


@_tool(card_tools)
def suggest_replies(items: list[dict]) -> dict:
    """Ofrece respuestas rápidas que el usuario puede tocar. Solo cuando haya un siguiente paso natural.

    items: de 1 a 4 {label (máx. 40 caracteres), message (máx. 200)}, en el idioma del usuario.
    Al tocar una, message se envía como mensaje suyo.
    """


# ---------------------------------------------------------------------------
# Read tools (all via backend REST — no DB access)
# ---------------------------------------------------------------------------


@_tool(read_tools)
def get_workouts(days: int = 30, limit: int = 20) -> dict:
    """Lista los entrenamientos recientes del usuario con ejercicios, series y datos de salud (Google Health).

    Devuelve título, fecha, duración, ejercicios agrupados con sus series y métricas de salud
    (calorías, FC media, zonas AZM). Útil para responder preguntas sobre sesiones recientes.
    status: "done" (hecho) o "planned" (planificado y sin hacer, futuro o saltado); no presentes uno
    "planned" como entrenado.
    """


@_tool(read_tools)
def get_exercise_prs(exercise_name: Optional[str] = None) -> dict:
    """Devuelve los récords personales del usuario por ejercicio: el máximo de los últimos 60 días
    o, si no hay registros en ese periodo, el máximo histórico.

    Si se especifica exercise_name se filtra por ese ejercicio (nombre exacto, en español o inglés).
    Incluye músculo trabajado, valor máximo, unidad y fecha del récord.
    """


@_tool(read_tools)
def get_analytics_summary(days: int = 30) -> dict:
    """Resumen de KPIs del periodo actual vs periodo anterior: entrenamientos, volumen, duración media y PRs.

    Permite detectar tendencias de mejora o bajada en el rendimiento.
    El campo 'previous' contiene los mismos KPIs del periodo equivalente anterior.
    """


@_tool(read_tools)
def get_exercise_frequency(days: int = 90, muscle_name: Optional[str] = None) -> dict:
    """Ejercicios más realizados en el periodo, con número de sesiones distintas.

    Opcionalmente filtrado por grupo muscular (búsqueda parcial por nombre).
    Útil para identificar qué ejercicios se entrenan más o menos.
    """


@_tool(read_tools)
def get_exercise_history(exercise_name: str, days: int = 90) -> dict:
    """Serie temporal de todos los sets de un ejercicio concreto, agrupados por sesión.

    Devuelve cada sesión con su fecha y sus series ordenadas (set_number), una por fila, con los campos
    que tenga cada una: reps, weight_kg (kg), duration_s (segundos) y/o distance_m (metros). Las series
    antiguas sin esos campos traen value + measurement. También devuelve metric y unit: la medida que
    resume el ejercicio (p. ej. weight_kg/kg, reps/reps, duration_s/s).
    El nombre debe ser exacto (español o inglés). Si es ambiguo devuelve los candidatos; si no existe, un error: usa list_exercises.
    """


@_tool(read_tools)
def get_weight_progress(exercise_name: str, days: int = 60) -> dict:
    """Tendencia del peso máximo diario para un ejercicio específico.

    Devuelve una serie de puntos {date, max_value} ordenados cronológicamente.
    Útil para visualizar progresión de fuerza o detectar estancamientos.
    """


@_tool(read_tools)
def get_daily_health(days: int = 14) -> dict:
    """Datos diarios de actividad (Google Health): pasos, calorías, FC en reposo, pisos y minutos activos.

    Incluye promedios de pasos y calorías del periodo.
    Útil para responder preguntas sobre actividad general o comparar días.
    """


@_tool(read_tools)
def get_pending_cardio() -> dict:
    """Lista los cardios que YA están en GymHub pero AÚN NO subidos a Google Calendar.

    Solo lectura: muestra qué entrenamientos de cardio están pendientes de subir al calendario
    (nombre, fecha, duración, distancia, calorías) sin crear nada — la misma lista que muestra
    el modal de subida de cardio de la app. Úsalo antes de sync_pending_cardio para enseñar al
    usuario qué se subiría, o cuando pregunte qué cardio tiene pendiente de subir al calendario.
    """


@_tool(read_tools)
def get_sleep_logs(days: int = 14) -> dict:
    """Registros de sueño (Google Health): duración, eficiencia y etapas (deep, REM, light, awake).

    Solo incluye el sueño principal de cada noche (is_main_sleep=True).
    Devuelve también promedios de duración y eficiencia del periodo.
    """


@_tool(read_tools)
def get_muscle_balance(days: int = 90) -> dict:
    """Volumen de entrenamiento (kg) por grupo muscular y semana ISO.

    Permite detectar desequilibrios musculares (e.g. mucho pecho, poca espalda).
    Incluye totales acumulados por músculo en el periodo completo.
    """


@_tool(read_tools)
def get_workout_count_in_period(start_date: str, end_date: str) -> dict:
    """Cuenta el número exacto de entrenamientos entre dos fechas (inclusivo).

    start_date / end_date: formato YYYY-MM-DD.
    Devuelve {count, start_date, end_date}.
    count son solo los hechos; planned_count, los planificados sin hacer.
    """


@_tool(read_tools)
def get_workouts_in_period(start_date: str, end_date: str) -> list | dict:
    """Devuelve los entrenamientos completos con ejercicios y series entre dos fechas.

    start_date / end_date: formato YYYY-MM-DD.
    Cada workout incluye id, título, fecha, duración en minutos y ejercicios agrupados con sus series.
    status: "done" (hecho) o "planned" (planificado y sin hacer, futuro o saltado); no presentes uno
    "planned" como entrenado.
    """


@_tool(read_tools)
def get_user_profile() -> dict:
    """Devuelve el perfil del usuario: nombre, altura y último registro de peso y % grasa.

    Útil para contextualizar recomendaciones de carga, IMC o progreso corporal.
    """


@_tool(read_tools)
def get_weight_logs(days: int = 90) -> dict:
    """Historial de peso corporal y porcentaje de grasa del usuario.

    Devuelve una lista de entradas con fecha, peso (kg) y % grasa (si se registró),
    más los valores más recientes como campos de acceso rápido.
    """


@_tool(read_tools)
def get_workout_frequency(days: int = 90) -> dict:
    """Número de entrenamientos por semana ISO (con semanas a cero), total y media semanal.

    Úsalo para hablar de constancia: cuántas veces entrena por semana y si es regular.
    days: ventana hacia atrás (1–3650).
    """


@_tool(read_tools)
def get_volume_trend(days: int = 90) -> dict:
    """Volumen total (kg) de cada sesión en orden cronológico, con total y sesión de mayor volumen.

    Úsalo para ver si la carga de trabajo sube o baja con el tiempo.
    days: ventana hacia atrás (1–3650).
    """


@_tool(read_tools)
def get_session_durations(days: int = 90) -> dict:
    """Duración en minutos de cada sesión, con media, mínima y máxima.

    Úsalo para responder cuánto suele durar el entrenamiento del usuario.
    days: ventana hacia atrás (1–3650).
    """


@_tool(read_tools)
def get_workout_detail(workout_id: str) -> dict:
    """Detalle completo de un entrenamiento concreto: ejercicios, series, duración y datos de salud.

    workout_id: id obtenido de get_workouts o get_workouts_in_period. Devuelve error si no existe
    o no pertenece al usuario.
    status: "done" (hecho) o "planned" (planificado y sin hacer, futuro o saltado); no presentes uno
    "planned" como entrenado.
    """


@_tool(read_tools)
def list_muscles(lang: Optional[str] = None) -> dict:
    """Lista los grupos musculares disponibles en GymHub, con el nombre en el idioma del usuario.

    lang: 'es' o 'en' para forzar el idioma de los nombres; sin él se usa el idioma del perfil.
    """


@_tool(read_tools)
def list_exercises(muscle_name: Optional[str] = None, lang: Optional[str] = None) -> dict:
    """Catálogo de ejercicios de GymHub agrupado por músculo y, dentro, por tipo de seguimiento
    (weight_reps, reps, duration, weight_duration, cardio).

    muscle_name: filtro opcional por nombre de músculo (búsqueda parcial, sin distinguir mayúsculas; vale en español o inglés).
    lang: 'es' o 'en' para forzar el idioma de los nombres; sin él se usa el idioma del perfil.
    Úsalo antes de recomendar o registrar ejercicios, para usar solo nombres que existen.
    """


@_tool(read_tools)
def search_exercises(
    query: Optional[str] = None,
    muscle: Optional[str] = None,
    equipment: Optional[str] = None,
    lang: Optional[str] = None,
) -> dict:
    """Busca ejercicios del catálogo por nombre o alias (español o inglés, sin acentos ni mayúsculas).

    query: palabras del nombre ('press banca', 'curl', 'sentadilla'); deben aparecer todas.
    muscle: nombre o id del músculo principal para acotar. equipment: código de material, e.g. 'barbell', 'dumbbell'.
    lang: 'es' o 'en' para forzar el idioma de los nombres; sin él se usa el idioma del perfil.
    Devuelve 'matches' (máximo 20, con músculo, tipo de seguimiento y el alias que coincidió) y 'total_matches';
    si 'more_available' es true, afina la búsqueda. Úsalo cuando el usuario no recuerda el nombre exacto o pide ideas.
    """


@_tool(read_tools)
def get_exercise_detail(exercise_name: str, lang: Optional[str] = None) -> dict:
    """Ficha de un ejercicio: tipo de seguimiento, músculos (primario/secundario), datos y pasos de ejecución.

    exercise_name: nombre exacto (español o inglés). Si es ambiguo devuelve los candidatos; si no existe, un error.
    lang: 'es' o 'en' para forzar el idioma; sin él se usa el idioma del perfil.
    tracking_type dice qué se registra en cada serie (weight_reps, reps, duration, weight_duration, cardio).
    instructions_locale indica el idioma real de los pasos (inglés si no hay traducción).
    Para el vídeo o la imagen usa get_exercise_media.
    """


@_tool(read_tools)
def get_exercise_media(exercise_name: str) -> dict:
    """Vídeos tutoriales (YouTube) e imagen de un ejercicio, para enseñar la técnica.

    exercise_name: nombre exacto (español o inglés). Si es ambiguo devuelve los candidatos; si no existe, un error.
    """


@_tool(read_tools)
def get_my_exercise_requests() -> dict:
    """Estado de los ejercicios o músculos que el usuario ha pedido añadir al catálogo.

    Cada petición indica estado (pending/approved/rejected) y el motivo si fue rechazada.
    """


# ---------------------------------------------------------------------------
# Write tools (sync — via backend_client)
# ---------------------------------------------------------------------------


@_tool(write_tools)
def create_workout(
    title: str,
    start_time: str,
    end_time: str,
    exercises: Optional[list] = None,
) -> dict:
    """Crea un nuevo workout en GymHub con ejercicios y series.

    Los nombres de ejercicio se resuelven en el backend (nombre exacto, español o inglés). Si uno es ambiguo
    se devuelven los candidatos y no se crea nada: pregunta al usuario cuál es.
    El workout se sincroniza con Google Calendar automáticamente tras la creación.

    exercises: lista de {exercise_name, sets: [...]}. Cada elemento de sets es UNA serie con
    estos campos, según el tipo de seguimiento del ejercicio (el backend lo valida y, si la
    serie no encaja, devuelve el error indicando qué falta o sobra):
      - weight_reps (press, sentadilla...): {reps, weight_kg}
      - reps (dominadas, flexiones...): {reps}; weight_kg opcional si lleva lastre
      - duration (plancha...): {duration_s}
      - weight_duration (peso mantenido): {weight_kg, duration_s}
      - cardio: {duration_s} y/o {distance_m}, al menos uno
    Unidades: reps = repeticiones (entero), weight_kg = kilos, duration_s = SEGUNDOS
    (30 min = 1800), distance_m = METROS (5 km = 5000). Una fila por serie: tres series
    iguales son tres elementos. Formato antiguo aún válido: {value, measurement}; no lo mezcles
    con los campos nuevos en una misma serie.
    start_time / end_time: formato ISO 8601, e.g. '2025-03-15T18:30:00'
    """


@_tool(write_tools)
def add_set_to_workout(
    workout_id: str,
    exercise_name: str,
    reps: Optional[int] = None,
    weight_kg: Optional[float] = None,
    duration_s: Optional[float] = None,
    distance_m: Optional[float] = None,
    value: Optional[str] = None,
    measurement: Optional[str] = None,
) -> dict:
    """Añade UNA serie a un workout existente sin eliminar las series actuales.

    Lee el workout del backend, añade la nueva serie al final y envía el PUT al backend.
    El backend re-sincroniza Calendar y los datos de salud automáticamente.

    Campos de la serie según el tipo de seguimiento del ejercicio (el backend lo valida y, si
    no encaja, devuelve el error indicando qué falta o sobra):
      - weight_reps (press, sentadilla...): reps y weight_kg
      - reps (dominadas, flexiones...): reps; weight_kg opcional si lleva lastre
      - duration (plancha...): duration_s
      - weight_duration (peso mantenido): weight_kg y duration_s
      - cardio: duration_s y/o distance_m, al menos uno
    Unidades: reps = repeticiones (entero), weight_kg = kilos, duration_s = SEGUNDOS
    (30 min = 1800), distance_m = METROS (5 km = 5000).
    Formato antiguo aún válido: value ('80') + measurement ('kg', 'reps', 's', 'min'); no lo
    mezcles con los campos nuevos.
    """


@_tool(write_tools)
def sync_pending_cardio() -> dict:
    """Sube al calendario de Google los cardios de GymHub que aún no están en él.

    Toma la lista de cardios pendientes (la misma que get_pending_cardio) y los sube todos al
    Google Calendar del usuario. Devuelve cuántos se subieron.
    """


@_tool(write_tools)
def sync_health_to_workout(workout_id: str) -> dict:
    """Asocia los datos de salud de Google Health (calorías, FC media, zonas AZM) a un workout específico.

    El backend busca la actividad de Google Health más cercana en tiempo y la vincula al workout.
    Devuelve calorías, FC media y duración tras la sincronización.
    """


@_tool(write_tools)
def save_memory(key: str, value: str) -> dict:
    """Propone guardar un hecho sobre el usuario en memoria. NO lo guarda: la app le pide confirmación.

    Llámala solo después de que el usuario haya dicho claramente que sí quiere que lo recuerdes
    (objetivos, lesiones, preferencias...). Nunca digas que ya está guardado: se guarda únicamente
    cuando el usuario lo acepta en pantalla. Si ya existe una memoria con esa clave, al aceptar se
    actualiza con el nuevo valor.

    key: etiqueta corta (máx. 100), e.g. 'objetivo', 'lesion_hombro', 'dias_entrenamiento'
    value: descripción (máx. 500), e.g. 'ganar masa muscular', 'lesión en hombro izquierdo'
    """


@_tool(write_tools)
def get_memories() -> dict:
    """Recupera todos los recuerdos guardados del usuario.

    Devuelve una lista de memorias con su clave, valor y fecha de creación.
    """


@_tool(write_tools)
def log_weight(date: str, weight_kg: float, body_fat_pct: Optional[float] = None) -> dict:
    """Registra o actualiza el peso corporal y el % de grasa de una fecha concreta.

    Si ya existe un registro para esa fecha, lo sobreescribe (upsert).
    date: formato YYYY-MM-DD (e.g. '2025-06-06')
    weight_kg: peso en kilogramos
    body_fat_pct: porcentaje de grasa corporal (opcional, 1–70)
    """


@_tool(write_tools)
def delete_weight_log(date: str) -> dict:
    """Elimina el registro de peso de una fecha concreta (para corregir errores).

    date: formato YYYY-MM-DD
    """


@_tool(write_tools)
def request_exercise(exercise_name: str, muscle_name: str) -> dict:
    """Pide a los administradores que añadan un ejercicio nuevo al catálogo (queda pendiente de revisión).

    Escritura: confirma con el usuario el nombre y el músculo antes de llamarla. Si el ejercicio
    ya existe en el catálogo no crea nada y lo indica. Si el músculo no existe se solicita
    también el músculo. No añade el ejercicio al instante: un admin debe aprobarlo
    (consulta el estado con get_my_exercise_requests si está disponible).

    exercise_name: nombre del ejercicio (máx. 100 caracteres)
    muscle_name: músculo principal, e.g. 'pecho'
    """


# ---------------------------------------------------------------------------
# Advanced analysis tools (via REST data)
# ---------------------------------------------------------------------------


@_tool(read_tools)
def analyze_performance_correlation(metric1: str, metric2: str, days: int = 60) -> dict:
    """Correlación de Pearson entre dos métricas de salud/rendimiento.

    Métricas disponibles: sleep_duration, sleep_efficiency, resting_hr, steps,
    workout_volume, weight.
    Devuelve el coeficiente r, tamaño de muestra e interpretación en español.
    """


@_tool(read_tools)
def predict_performance_trend(exercise_name: str, days: int = 30) -> dict:
    """Predice la tendencia de rendimiento para un ejercicio mediante regresión lineal.

    Devuelve la pendiente semanal, el valor máximo actual, la proyección futura
    y la dirección de la tendencia (mejorando/estable/bajando).
    """


@_tool(read_tools)
def suggest_recovery_protocol(reason: str = "") -> dict:
    """Evalúa señales de recuperación y sugiere un protocolo de recuperación.

    Analiza últimos 3 entrenamientos (volumen + duración), sueño (7 días) y
    frecuencia cardíaca en reposo para detectar fatiga acumulada.

    reason: lo que cuenta el usuario (lesión, mal sueño, agujetas, cansancio). Elige el foco
    y los consejos devueltos (injury, sleep, soreness, fatigue); vacío o desconocido = general.
    """


@_tool(read_tools)
def generate_workout_plan(
    duration_weeks: int,
    focus_muscle_groups: list,
    goal: str,
    intensity_level: str = "moderate",
) -> dict:
    """Genera un plan de entrenamiento personalizado basado en datos reales del usuario.

    Consulta ejercicios disponibles por grupo muscular, PRs del usuario y
    equilibrio muscular. Devuelve datos estructurados para que el LLM construya el plan.

    duration_weeks: duración del plan en semanas, entero entre 1 y 52. Se devuelve en el
    resultado para que el plan tenga exactamente esa duración.
    """


@_tool(read_tools)
def get_overtraining_risk_assessment(days: int = 14) -> dict:
    """Evalúa el riesgo de sobreentrenamiento del usuario.

    Analiza tendencias de volumen de entrenamiento, FC en reposo y eficiencia de sueño.
    Devuelve nivel de riesgo (bajo/moderado/alto), factores detectados y recomendaciones.
    """


if __name__ == "__main__":
    mcp.run()
