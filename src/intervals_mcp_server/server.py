import asyncio
import base64
import json
import logging
import os
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

import httpx
from mcp.server import Server
from mcp.types import Resource, TextContent, Tool
from pydantic import AnyUrl

# Configuración de logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("intervals-mcp-server")

# Cargar configuración de atletas
ATHLETES_CONFIG_PATH = Path(__file__).parent.parent.parent / "athletes.json"

def load_athletes_config():
    """Carga la configuración de atletas desde athletes.json"""
    try:
        with open(ATHLETES_CONFIG_PATH, 'r', encoding='utf-8') as f:
            config = json.load(f)
            logger.info(f"Configuración de atletas cargada: {len(config['athletes'])} deportistas")
            return config['athletes']
    except FileNotFoundError:
        logger.warning(f"No se encontró {ATHLETES_CONFIG_PATH}, usando variables de entorno")
        # Fallback a variables de entorno para compatibilidad
        athlete_id = os.getenv("ATHLETE_ID")
        api_key = os.getenv("API_KEY")
        if athlete_id and api_key:
            return {
                "default": {
                    "athlete_id": athlete_id,
                    "api_key": api_key,
                    "name": "Atleta Principal"
                }
            }
        return {}
    except json.JSONDecodeError as e:
        logger.error(f"Error al parsear athletes.json: {e}")
        return {}

# Cargar configuración al inicio
ATHLETES = load_athletes_config()

# Configuración base de la API
API_BASE_URL = os.getenv("INTERVALS_API_BASE_URL", "https://intervals.icu/api/v1")

# Inicializar servidor MCP
server = Server("intervals-mcp-server")


def get_athlete_config(athlete_name: str) -> dict:
    """Obtiene la configuración de un atleta por su nombre"""
    if athlete_name not in ATHLETES:
        available = ", ".join(ATHLETES.keys())
        raise ValueError(
            f"Atleta '{athlete_name}' no encontrado. "
            f"Atletas disponibles: {available}"
        )
    return ATHLETES[athlete_name]


def list_available_athletes() -> str:
    """Retorna una lista formateada de atletas disponibles"""
    if not ATHLETES:
        return "No hay atletas configurados en athletes.json"
    
    result = "Atletas disponibles:\n\n"
    for key, athlete in ATHLETES.items():
        result += f"• {key}: {athlete['name']}"
        if 'description' in athlete:
            result += f" - {athlete['description']}"
        result += f" (ID: {athlete['athlete_id']})\n"
    return result


@server.list_tools()
async def list_tools() -> list[Tool]:
    """Lista todas las herramientas disponibles"""
    return [
        Tool(
            name="list_athletes",
            description="Lista todos los atletas configurados en el sistema",
            inputSchema={
                "type": "object",
                "properties": {},
                "required": []
            }
        ),
        Tool(
            name="get_activities",
            description=(
                "Obtiene una lista de actividades de un atleta desde Intervals.icu. "
                "Puedes filtrar por rango de fechas y limitar el número de resultados."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta (ej: 'juan', 'maria'). Si solo hay un atleta configurado, es opcional."
                    },
                    "start_date": {
                        "type": "string",
                        "description": "Fecha de inicio en formato YYYY-MM-DD"
                    },
                    "end_date": {
                        "type": "string",
                        "description": "Fecha de fin en formato YYYY-MM-DD"
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Número máximo de actividades a retornar (default: 10)"
                    },
                    "include_unnamed": {
                        "type": "boolean",
                        "description": "Incluir actividades sin nombre (default: false)"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="get_activity_details",
            description="Obtiene información detallada de una actividad específica",
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "activity_id": {
                        "type": "string",
                        "description": "ID de la actividad"
                    }
                },
                "required": ["activity_id"]
            }
        ),
        Tool(
            name="get_activity_intervals",
            description="Obtiene datos detallados de intervalos de una actividad",
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "activity_id": {
                        "type": "string",
                        "description": "ID de la actividad"
                    }
                },
                "required": ["activity_id"]
            }
        ),
        Tool(
            name="get_wellness_data",
            description="Obtiene datos de bienestar (wellness) de un atleta",
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "start_date": {
                        "type": "string",
                        "description": "Fecha de inicio en formato YYYY-MM-DD"
                    },
                    "end_date": {
                        "type": "string",
                        "description": "Fecha de fin en formato YYYY-MM-DD"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="get_events",
            description="Obtiene eventos (entrenamientos, carreras, etc.) de un atleta",
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "start_date": {
                        "type": "string",
                        "description": "Fecha de inicio en formato YYYY-MM-DD"
                    },
                    "end_date": {
                        "type": "string",
                        "description": "Fecha de fin en formato YYYY-MM-DD"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="get_event_by_id",
            description="Obtiene detalles de un evento específico",
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "event_id": {
                        "type": "string",
                        "description": "ID del evento"
                    }
                },
                "required": ["event_id"]
            }
        ),
        # ========== NUEVAS FUNCIONALIDADES - FASE 1 ==========
        Tool(
            name="get_athlete_summary",
            description=(
                "Obtiene un resumen completo del estado de fitness del atleta incluyendo "
                "CTL (Chronic Training Load/Forma), ATL (Acute Training Load/Fatiga), "
                "TSB (Training Stress Balance), forma física actual y tendencias."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "start_date": {
                        "type": "string",
                        "description": "Fecha de inicio en formato YYYY-MM-DD (default: hace 90 días)"
                    },
                    "end_date": {
                        "type": "string",
                        "description": "Fecha de fin en formato YYYY-MM-DD (default: hoy)"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="update_wellness_data",
            description=(
                "Actualiza o registra datos de wellness/bienestar para un atleta. "
                "Puedes registrar peso, HRV, sueño, estado de ánimo, fatiga, etc. "
                "Útil para seguimiento diario automatizado."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "date": {
                        "type": "string",
                        "description": "Fecha en formato YYYY-MM-DD (default: hoy)"
                    },
                    "weight": {
                        "type": "number",
                        "description": "Peso en kilogramos (ej: 72.5)"
                    },
                    "restingHR": {
                        "type": "integer",
                        "description": "Frecuencia cardíaca en reposo (bpm)"
                    },
                    "hrv": {
                        "type": "number",
                        "description": "HRV rMSSD en milisegundos"
                    },
                    "sleepSecs": {
                        "type": "integer",
                        "description": "Segundos de sueño (ej: 28800 para 8 horas)"
                    },
                    "sleepQuality": {
                        "type": "number",
                        "description": "Calidad del sueño (1-5, donde 5 es excelente)"
                    },
                    "fatigue": {
                        "type": "number",
                        "description": "Nivel de fatiga (1-5, donde 1 es descansado y 5 muy fatigado)"
                    },
                    "mood": {
                        "type": "number",
                        "description": "Estado de ánimo (1-5, donde 5 es excelente)"
                    },
                    "motivation": {
                        "type": "number",
                        "description": "Nivel de motivación (1-5, donde 5 es máxima motivación)"
                    },
                    "stress": {
                        "type": "number",
                        "description": "Nivel de estrés (1-5, donde 5 es muy estresado)"
                    },
                    "soreness": {
                        "type": "number",
                        "description": "Nivel de agujetas (1-5, donde 5 es muy dolorido)"
                    },
                    "notes": {
                        "type": "string",
                        "description": "Notas o comentarios adicionales"
                    }
                },
                "required": []
            }
        ),
        Tool(
            name="create_workout",
            description=(
                "Crea un entrenamiento planificado en el calendario del atleta. "
                "Puedes especificar tipo de deporte, duración, carga de entrenamiento y descripción."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    },
                    "date": {
                        "type": "string",
                        "description": "Fecha del entrenamiento en formato YYYY-MM-DD"
                    },
                    "type": {
                        "type": "string",
                        "description": "Tipo de deporte: 'Ride' (ciclismo), 'Run' (carrera), 'Swim' (natación), etc.",
                        "enum": ["Ride", "Run", "Swim", "Walk", "Hike", "VirtualRide", "Other"]
                    },
                    "name": {
                        "type": "string",
                        "description": "Nombre del entrenamiento (ej: '4x8min Z4 intervals')"
                    },
                    "description": {
                        "type": "string",
                        "description": "Descripción detallada del entrenamiento"
                    },
                    "moving_time": {
                        "type": "integer",
                        "description": "Duración en segundos (ej: 3600 para 1 hora)"
                    },
                    "training_load": {
                        "type": "integer",
                        "description": "Carga de entrenamiento esperada (TSS/load)"
                    }
                },
                "required": ["date", "type"]
            }
        ),
        Tool(
            name="get_power_curve",
            description=(
                "Obtiene la curva de potencia, pace y frecuencia cardíaca del atleta, "
                "mostrando los mejores esfuerzos para diferentes duraciones (desde 1 seg hasta 4 horas). "
                "Útil para analizar progreso y establecer zonas de entrenamiento."
            ),
            inputSchema={
                "type": "object",
                "properties": {
                    "athlete_name": {
                        "type": "string",
                        "description": "Nombre del atleta"
                    }
                },
                "required": []
            }
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> Sequence[TextContent]:
    """Ejecuta una herramienta específica"""
    
    if name == "list_athletes":
        return [TextContent(
            type="text",
            text=list_available_athletes()
        )]
    
    # Para todas las demás herramientas, necesitamos athlete_name
    athlete_name = arguments.get("athlete_name")
    
    # Si solo hay un atleta configurado, usar ese por defecto
    if not athlete_name and len(ATHLETES) == 1:
        athlete_name = list(ATHLETES.keys())[0]
        logger.info(f"Usando atleta por defecto: {athlete_name}")
    
    if not athlete_name:
        return [TextContent(
            type="text",
            text=f"Error: Se requiere el parámetro 'athlete_name'. Atletas disponibles: {', '.join(ATHLETES.keys())}"
        )]
    
    try:
        athlete_config = get_athlete_config(athlete_name)
        athlete_id = athlete_config["athlete_id"]
        api_key = athlete_config["api_key"]
    except ValueError as e:
        return [TextContent(type="text", text=str(e))]
    
    # Headers para la API - Basic Auth con username "API_KEY" y password api_key
    credentials = base64.b64encode(f"API_KEY:{api_key}".encode()).decode()
    headers = {
        "Authorization": f"Basic {credentials}",
        "Accept": "application/json"
    }
    
    try:
        async with httpx.AsyncClient() as client:
            
            if name == "get_activities":
                # Configurar fechas por defecto
                end_date = arguments.get("end_date") or datetime.now().strftime("%Y-%m-%d")
                start_date = arguments.get("start_date") or (
                    datetime.now() - timedelta(days=30)
                ).strftime("%Y-%m-%d")
                limit = arguments.get("limit", 10)
                include_unnamed = arguments.get("include_unnamed", False)
                
                url = f"{API_BASE_URL}/athlete/{athlete_id}/activities"
                params = {
                    "oldest": start_date,
                    "newest": end_date
                }
                
                response = await client.get(url, headers=headers, params=params)
                response.raise_for_status()
                activities = response.json()
                
                # Filtrar actividades sin nombre si es necesario
                if not include_unnamed:
                    activities = [a for a in activities if a.get("name")]
                
                # Limitar resultados
                activities = activities[:limit]
                
                result = f"Actividades de {athlete_config['name']} ({start_date} a {end_date}):\n\n"
                result += f"Total de actividades: {len(activities)}\n\n"
                
                for activity in activities:
                    result += f"ID: {activity.get('id')}\n"
                    result += f"Nombre: {activity.get('name', 'Sin nombre')}\n"
                    result += f"Tipo: {activity.get('type', 'N/A')}\n"
                    result += f"Fecha: {activity.get('start_date_local', 'N/A')}\n"
                    if activity.get('distance'):
                        result += f"Distancia: {activity.get('distance')/1000:.2f} km\n"
                    if activity.get('moving_time'):
                        result += f"Tiempo: {activity.get('moving_time')//60} min\n"
                    if activity.get('icu_training_load'):
                        result += f"Carga de entrenamiento: {activity.get('icu_training_load')}\n"
                    result += "\n"
                
                return [TextContent(type="text", text=result)]
            
            elif name == "get_activity_details":
                activity_id = arguments.get("activity_id")
                url = f"{API_BASE_URL}/activity/{activity_id}"
                
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                activity = response.json()
                
                result = f"Detalles de la actividad de {athlete_config['name']}:\n\n"
                result += json.dumps(activity, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            elif name == "get_activity_intervals":
                activity_id = arguments.get("activity_id")
                url = f"{API_BASE_URL}/activity/{activity_id}/intervals"
                
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                intervals = response.json()
                
                result = f"Intervalos de la actividad de {athlete_config['name']}:\n\n"
                result += json.dumps(intervals, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            elif name == "get_wellness_data":
                end_date = arguments.get("end_date") or datetime.now().strftime("%Y-%m-%d")
                start_date = arguments.get("start_date") or (
                    datetime.now() - timedelta(days=30)
                ).strftime("%Y-%m-%d")
                
                url = f"{API_BASE_URL}/athlete/{athlete_id}/wellness"
                params = {
                    "oldest": start_date,
                    "newest": end_date
                }
                
                response = await client.get(url, headers=headers, params=params)
                response.raise_for_status()
                wellness = response.json()
                
                result = f"Datos de wellness de {athlete_config['name']} ({start_date} a {end_date}):\n\n"
                result += json.dumps(wellness, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            elif name == "get_events":
                end_date = arguments.get("end_date") or (
                    datetime.now() + timedelta(days=30)
                ).strftime("%Y-%m-%d")
                start_date = arguments.get("start_date") or datetime.now().strftime("%Y-%m-%d")
                
                url = f"{API_BASE_URL}/athlete/{athlete_id}/events"
                params = {
                    "oldest": start_date,
                    "newest": end_date
                }
                
                response = await client.get(url, headers=headers, params=params)
                response.raise_for_status()
                events = response.json()
                
                result = f"Eventos de {athlete_config['name']} ({start_date} a {end_date}):\n\n"
                result += json.dumps(events, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            elif name == "get_event_by_id":
                event_id = arguments.get("event_id")
                url = f"{API_BASE_URL}/athlete/{athlete_id}/events/{event_id}"
                
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                event = response.json()
                
                result = f"Detalles del evento de {athlete_config['name']}:\n\n"
                result += json.dumps(event, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            # ========== NUEVAS FUNCIONALIDADES - FASE 1 ==========
            
            elif name == "get_athlete_summary":
                end_date = arguments.get("end_date") or datetime.now().strftime("%Y-%m-%d")
                start_date = arguments.get("start_date") or (
                    datetime.now() - timedelta(days=90)
                ).strftime("%Y-%m-%d")
                
                url = f"{API_BASE_URL}/athlete/{athlete_id}/athlete-summary"
                params = {
                    "start": start_date,
                    "end": end_date
                }
                
                response = await client.get(url, headers=headers, params=params)
                response.raise_for_status()
                summary = response.json()
                
                result = f"Resumen de Fitness de {athlete_config['name']} ({start_date} a {end_date}):\n\n"
                
                # CTL, ATL, TSB
                if 'ctl' in summary:
                    result += f"CTL (Forma/Chronic Training Load): {summary['ctl']:.1f}\n"
                if 'atl' in summary:
                    result += f"ATL (Fatiga/Acute Training Load): {summary['atl']:.1f}\n"
                if 'tsb' in summary:
                    tsb = summary['tsb']
                    result += f"TSB (Balance): {tsb:.1f}"
                    if tsb > 25:
                        result += " - Posible pérdida de forma"
                    elif tsb > 5:
                        result += " - Buena forma, listo para competir"
                    elif tsb > -10:
                        result += " - Forma óptima"
                    elif tsb > -30:
                        result += " - Carga moderada"
                    else:
                        result += " - Alta fatiga, riesgo de sobreentrenamiento"
                    result += "\n"
                
                result += "\n"
                
                # FTP / Umbrales
                if 'ftp' in summary:
                    result += f"FTP: {summary['ftp']} W\n"
                if 'ftpWkg' in summary:
                    result += f"FTP/kg: {summary['ftpWkg']:.2f} W/kg\n"
                if 'threshold_pace' in summary:
                    result += f"Pace umbral: {summary['threshold_pace']}\n"
                
                result += "\n" + json.dumps(summary, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            elif name == "update_wellness_data":
                date = arguments.get("date") or datetime.now().strftime("%Y-%m-%d")
                
                # Construir el payload solo con los campos proporcionados
                wellness_data = {"id": date}
                
                # Mapear campos opcionales
                field_mapping = {
                    "weight": "weight",
                    "restingHR": "restingHR",
                    "hrv": "hrv",
                    "sleepSecs": "sleepSecs",
                    "sleepQuality": "sleepQuality",
                    "fatigue": "fatigue",
                    "mood": "mood",
                    "motivation": "motivation",
                    "stress": "stress",
                    "soreness": "soreness",
                    "notes": "notes"
                }
                
                for arg_key, api_key in field_mapping.items():
                    if arg_key in arguments and arguments[arg_key] is not None:
                        wellness_data[api_key] = arguments[arg_key]
                
                if len(wellness_data) == 1:  # Solo tiene el id
                    return [TextContent(
                        type="text",
                        text="Error: Debes proporcionar al menos un campo de wellness para actualizar"
                    )]
                
                url = f"{API_BASE_URL}/athlete/{athlete_id}/wellness-bulk"
                
                response = await client.put(
                    url, 
                    headers={**headers, "Content-Type": "application/json"},
                    json=[wellness_data]
                )
                response.raise_for_status()
                
                result = f"Datos de wellness actualizados para {athlete_config['name']} ({date}):\n\n"
                for key, value in wellness_data.items():
                    if key != "id":
                        result += f"• {key}: {value}\n"
                
                return [TextContent(type="text", text=result)]
            
            elif name == "create_workout":
                date = arguments.get("date")
                workout_type = arguments.get("type", "Ride")
                name = arguments.get("name", "Entrenamiento")
                description = arguments.get("description", "")
                moving_time = arguments.get("moving_time")
                training_load = arguments.get("training_load")
                
                if not date:
                    return [TextContent(
                        type="text",
                        text="Error: Se requiere la fecha del entrenamiento (formato YYYY-MM-DD)"
                    )]
                
                # Construir el payload del workout
                workout_data = {
                    "start_date_local": f"{date}T00:00:00",
                    "category": "WORKOUT",
                    "type": workout_type,
                    "name": name
                }
                
                if description:
                    workout_data["description"] = description
                if moving_time:
                    workout_data["moving_time"] = moving_time
                if training_load:
                    workout_data["icu_training_load"] = training_load
                
                url = f"{API_BASE_URL}/athlete/{athlete_id}/events"
                
                response = await client.post(
                    url,
                    headers={**headers, "Content-Type": "application/json"},
                    json=workout_data
                )
                response.raise_for_status()
                created_event = response.json()
                
                result = f"Entrenamiento creado para {athlete_config['name']}:\n\n"
                result += f"Fecha: {date}\n"
                result += f"Tipo: {workout_type}\n"
                result += f"Nombre: {name}\n"
                if description:
                    result += f"Descripción: {description}\n"
                if moving_time:
                    result += f"Duración: {moving_time // 60} minutos\n"
                if training_load:
                    result += f"Carga planificada: {training_load}\n"
                result += f"\nID del evento: {created_event.get('id')}\n"
                
                return [TextContent(type="text", text=result)]
            
            elif name == "get_power_curve":
                # Endpoint correcto: /power-curves (sin extensión)
                url = f"{API_BASE_URL}/athlete/{athlete_id}/power-curves"
                
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                curves_data = response.json()
                
                result = f"Curva de Potencia de {athlete_config['name']}:\n\n"
                
                # Duraciones clave en segundos - Curva completa
                key_durations = [
                    (1, "1 seg"),
                    (2, "2 seg"),
                    (3, "3 seg"),
                    (5, "5 seg"),
                    (10, "10 seg"),
                    (15, "15 seg"),
                    (20, "20 seg"),
                    (30, "30 seg"),
                    (60, "1 min"),
                    (90, "1.5 min"),
                    (120, "2 min"),
                    (180, "3 min"),
                    (240, "4 min"),
                    (300, "5 min"),
                    (360, "6 min"),
                    (420, "7 min"),
                    (480, "8 min"),
                    (600, "10 min"),
                    (720, "12 min"),
                    (900, "15 min"),
                    (1200, "20 min"),
                    (1800, "30 min"),
                    (2400, "40 min"),
                    (3000, "50 min"),
                    (3600, "1 hora"),
                    (5400, "1.5 horas"),
                    (7200, "2 horas"),
                    (10800, "3 horas"),
                    (14400, "4 horas")
                ]
                
                # Procesar la respuesta
                if isinstance(curves_data, dict):
                    if 'watts' in curves_data and curves_data['watts']:
                        result += "POTENCIA (Watts):\n"
                        watts = curves_data['watts']
                        
                        for seconds, label in key_durations:
                            if str(seconds) in watts and watts[str(seconds)] is not None:
                                result += f"  • {label}: {watts[str(seconds)]} W\n"
                    
                    if 'wattsKg' in curves_data and curves_data['wattsKg']:
                        result += "\nPOTENCIA por KG (W/kg):\n"
                        watts_kg = curves_data['wattsKg']
                        
                        for seconds, label in key_durations:
                            if str(seconds) in watts_kg and watts_kg[str(seconds)] is not None:
                                result += f"  • {label}: {watts_kg[str(seconds)]:.2f} W/kg\n"
                    
                    if 'hr' in curves_data and curves_data['hr']:
                        result += "\nFRECUENCIA CARDIACA (bpm):\n"
                        hr = curves_data['hr']
                        
                        for seconds, label in key_durations:
                            if str(seconds) in hr and hr[str(seconds)] is not None:
                                result += f"  • {label}: {hr[str(seconds)]} bpm\n"
                    
                    if 'pace' in curves_data and curves_data['pace']:
                        result += "\nPACE (seg/km):\n"
                        pace = curves_data['pace']
                        
                        for seconds, label in key_durations:
                            if str(seconds) in pace and pace[str(seconds)] is not None:
                                pace_seconds = pace[str(seconds)]
                                pace_min = int(pace_seconds // 60)
                                pace_sec = int(pace_seconds % 60)
                                result += f"  • {label}: {pace_min}:{pace_sec:02d} min/km\n"
                
                else:
                    result += "Formato de respuesta inesperado.\n"
                    result += json.dumps(curves_data, indent=2, ensure_ascii=False)
                
                return [TextContent(type="text", text=result)]
            
            else:
                return [TextContent(
                    type="text",
                    text=f"Herramienta desconocida: {name}"
                )]
                
    except httpx.HTTPError as e:
        logger.error(f"Error HTTP: {e}")
        return [TextContent(
            type="text",
            text=f"Error al conectar con Intervals.icu: {str(e)}"
        )]
    except Exception as e:
        logger.error(f"Error inesperado: {e}")
        return [TextContent(
            type="text",
            text=f"Error: {str(e)}"
        )]


async def main():
    """Punto de entrada principal del servidor"""
    from mcp.server.stdio import stdio_server
    
    async with stdio_server() as (read_stream, write_stream):
        logger.info("Servidor Intervals.icu MCP iniciado")
        logger.info(f"Atletas configurados: {len(ATHLETES)}")
        logger.info("Funcionalidades disponibles: Fase 1 completa (4 nuevas herramientas)")
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options()
        )


if __name__ == "__main__":
    asyncio.run(main())