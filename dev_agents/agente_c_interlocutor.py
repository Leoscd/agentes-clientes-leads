"""
agente_c_interlocutor.py
Cerebro operativo del sistema SoyLeo AI.
Orquesta los agentes de producción según los comandos del usuario.

Puede ser instanciado directamente o ejecutado como script para pruebas:
    python dev_agents/agente_c_interlocutor.py "buscá estudios en Argentina"
"""

import os
import sys
import asyncio
import importlib
from pathlib import Path
from typing import Optional

import google.generativeai as genai
from dotenv import load_dotenv

# Agregar el root al path para que funcionen los imports del proyecto
ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.state_manager import state_manager, FlowState


# Intents reconocidos por el sistema
INTENTS = [
    "BUSCAR_LEADS",
    "ENRIQUECER",
    "GENERAR_EMAILS",
    "ENVIAR_EMAILS",
    "FILTRAR",
    "VER_STATS",
    "EXPORTAR_CSV",
    "CONTESTAR_RESPUESTAS",
    "DESCONOCIDO",
]

# Chips sugeridos según el intent ejecutado
CHIPS_POST_ACCION = {
    "BUSCAR_LEADS": ["generar emails", "filtrar por país", "exportar CSV"],
    "GENERAR_EMAILS": ["enviar todos", "revisar uno a uno", "cancelar"],
    "FILTRAR": ["generar emails", "exportar CSV"],
    "ENRIQUECER": ["generar emails", "ver stats"],
    "ENVIAR_EMAILS": ["ver stats", "exportar CSV"],
    "EXPORTAR_CSV": ["ver stats"],
    "VER_STATS": ["exportar CSV", "buscar más leads"],
    "CONTESTAR_RESPUESTAS": ["ver stats"],
}

# Mapa de intent → módulo y clase del agente de producción
# Se completa a medida que los agentes se implementan
AGENT_MAP = {
    "BUSCAR_LEADS": ("agents.scraper", "ScraperAgent"),
    "ENRIQUECER": ("agents.enricher", "EnricherAgent"),
    "GENERAR_EMAILS": ("agents.redactor", "RedactorAgent"),
    "ENVIAR_EMAILS": ("agents.sender", "SenderAgent"),
    "CONTESTAR_RESPUESTAS": ("agents.reply_handler", "ReplyHandlerAgent"),
}

# Descripción de capacidades para el mensaje de respuesta a intents DESCONOCIDO
CAPABILITIES_DESCRIPTION = """Puedo ayudarte con las siguientes acciones:
• Buscar leads — encontrar estudios de arquitectura en Argentina, Chile, Uruguay, Paraguay o España
• Enriquecer leads — completar datos de contacto (email, Instagram, web)
• Generar emails — redactar emails de contacto personalizados
• Enviar emails — enviar la campaña de emails por Gmail
• Filtrar — filtrar leads por país, estado o score
• Ver stats — ver estadísticas de la campaña
• Exportar CSV — exportar los leads a un archivo CSV
• Contestar respuestas — revisar y gestionar respuestas recibidas

Podés escribirme en lenguaje natural, por ejemplo:
  "buscá 20 estudios en Chile"
  "generá emails para los leads nuevos"
  "exportá todo a CSV"
"""


class InterlocutorAgent(BaseAgent):
    name = "interlocutor"
    # Usar el modelo más rápido/barato para clasificación de intent
    model_name = "gemini-1.5-flash"

    def __init__(self):
        super().__init__()
        # Modelo rápido para clasificación
        self.classifier = genai.GenerativeModel("gemini-1.5-flash")

    async def classify_intent(self, text: str) -> dict:
        """
        Clasifica la intención del texto y extrae parámetros.
        Retorna dict con: intent, pais, lead_ids, estrategia.
        """
        prompt = f"""Analizá el siguiente mensaje de un usuario de un sistema SDR de ventas.

MENSAJE: "{text}"

INTENTS POSIBLES (elegí exactamente uno):
{chr(10).join(f"- {i}" for i in INTENTS)}

PAÍSES VÁLIDOS: AR (Argentina), CL (Chile), UY (Uruguay), PY (Paraguay), ES (España)
ESTRATEGIAS VÁLIDAS: clase_gratis, diagnostico, ver_web

Respondé SOLO con un JSON válido en este formato exacto, sin texto adicional:
{{
  "intent": "NOMBRE_DEL_INTENT",
  "pais": "AR" o null,
  "lead_ids": [] o [1, 2, 3],
  "estrategia": "clase_gratis" o null,
  "razon": "una línea explicando por qué este intent"
}}

Si no podés determinar el país, dejá null.
Si no se mencionan IDs específicos de leads, dejá [].
Si no se menciona estrategia, dejá null.
"""

        try:
            response = self.classifier.generate_content(prompt)
            raw = response.text.strip()

            # Limpiar bloques ```json si los hay
            import re
            raw = re.sub(r"^```json\s*\n?", "", raw)
            raw = re.sub(r"\n?```\s*$", "", raw)

            import json
            data = json.loads(raw)

            # Validar que el intent sea uno de los conocidos
            if data.get("intent") not in INTENTS:
                data["intent"] = "DESCONOCIDO"

            return data

        except Exception as e:
            await self.log(f"Error al clasificar intent: {e}", "warn")
            return {
                "intent": "DESCONOCIDO",
                "pais": None,
                "lead_ids": [],
                "estrategia": None,
                "razon": f"Error de parsing: {e}",
            }

    def load_agent(self, module_path: str, class_name: str) -> Optional[BaseAgent]:
        """Carga dinámicamente un agente de producción por módulo y clase."""
        try:
            module = importlib.import_module(module_path)
            cls = getattr(module, class_name)
            return cls()
        except (ImportError, AttributeError) as e:
            return None

    async def dispatch(self, intent: str, command: AgentCommand, classified: dict) -> AgentResult:
        """Despacha al agente correcto según el intent clasificado."""
        if intent not in AGENT_MAP:
            return AgentResult(
                success=False,
                intent=intent,
                message=f"No hay agente implementado para el intent: {intent}",
                data={},
            )

        module_path, class_name = AGENT_MAP[intent]
        agent = self.load_agent(module_path, class_name)

        if agent is None:
            return AgentResult(
                success=False,
                intent=intent,
                message=f"Agente '{class_name}' no disponible todavía. Módulo: {module_path}",
                data={"module": module_path, "class": class_name},
            )

        # Enriquecer el comando con los params extraídos por el clasificador
        enriched_params = dict(command.params)
        if classified.get("pais"):
            enriched_params["pais"] = classified["pais"]
        if classified.get("estrategia"):
            enriched_params["estrategia"] = classified["estrategia"]
        if classified.get("lead_ids"):
            enriched_command = AgentCommand(
                text=command.text,
                selected_leads=classified["lead_ids"] or command.selected_leads,
                params=enriched_params,
            )
        else:
            enriched_command = AgentCommand(
                text=command.text,
                selected_leads=command.selected_leads,
                params=enriched_params,
            )

        return await agent.run(enriched_command)

    async def update_flow_state(self, intent: str):
        """Actualiza el estado del flujo según el intent."""
        state_map = {
            "BUSCAR_LEADS": FlowState.BUSCANDO,
            "ENRIQUECER": FlowState.BUSCANDO,
            "GENERAR_EMAILS": FlowState.GENERANDO,
            "ENVIAR_EMAILS": FlowState.ENVIANDO,
        }
        if intent in state_map:
            state_manager.set_flow(state_map[intent])

    async def update_flow_state_post(self, intent: str, result: AgentResult):
        """Actualiza el estado del flujo tras completar la acción."""
        if not result.success:
            return
        state_map = {
            "BUSCAR_LEADS": FlowState.LEADS_LISTOS,
            "ENRIQUECER": FlowState.LEADS_LISTOS,
            "GENERAR_EMAILS": FlowState.EMAILS_LISTOS,
            "ENVIAR_EMAILS": FlowState.DONE,
            "EXPORTAR_CSV": FlowState.DONE,
        }
        if intent in state_map:
            state_manager.set_flow(state_map[intent])

    async def handle(self, command: AgentCommand) -> AgentResult:
        """
        Método principal del interlocutor.
        Recibe un AgentCommand, clasifica el intent, despacha y gestiona el flujo.
        """
        await self.set_active()
        await self.log(f"Procesando: '{command.text}'")

        # 1. Clasificar intent
        await self.ws.send_log("Analizando tu solicitud...", "info")
        classified = await self.classify_intent(command.text)
        intent = classified["intent"]

        await self.log(f"Intent detectado: {intent} | País: {classified.get('pais')} | Razón: {classified.get('razon')}", "info")

        # 2. Manejar intent DESCONOCIDO con respuesta conversacional
        if intent == "DESCONOCIDO":
            await self.chat(
                f"No entendí bien qué querés hacer. {CAPABILITIES_DESCRIPTION}"
            )
            await self.set_inactive()
            return AgentResult(
                success=True,
                intent=intent,
                message="Intent no reconocido — se envió ayuda al usuario",
                data={"classified": classified},
            )

        # 3. Actualizar estado del flujo (inicio)
        await self.update_flow_state(intent)
        await self.ws.send_stats({"flow": state_manager.flow, "intent": intent})

        # 4. Emitir evento de inicio
        await self.chat(f"Entendido. Ejecutando: {intent.replace('_', ' ').lower()}...")

        # 5. Despachar al agente correcto
        result = await self.dispatch(intent, command, classified)

        # 6. Actualizar estado del flujo (post ejecución)
        await self.update_flow_state_post(intent, result)

        # 7. Emitir resultado por WebSocket
        if result.success:
            await self.log(f"Completado: {result.message}", "ok")
            await self.chat(result.message)
        else:
            await self.log(f"Error en ejecución: {result.message}", "err")
            await self.chat(f"Hubo un problema: {result.message}")

        # 8. Emitir chips sugeridos según el intent ejecutado
        chips = CHIPS_POST_ACCION.get(intent, [])
        if chips and result.success:
            await self.ws.send_chips(chips)

        await self.set_inactive()
        return result

    # Alias para compatibilidad con BaseAgent
    async def run(self, command: AgentCommand) -> AgentResult:
        return await self.handle(command)


if __name__ == "__main__":
    async def test():
        if len(sys.argv) < 2:
            print("Uso: python dev_agents/agente_c_interlocutor.py \"tu mensaje aquí\"")
            sys.exit(1)

        text = " ".join(sys.argv[1:])
        agent = InterlocutorAgent()
        command = AgentCommand(text=text)
        result = await agent.handle(command)
        print(f"\nResultado: success={result.success} intent={result.intent}")
        print(f"Mensaje: {result.message}")

    asyncio.run(test())
