"""
agente_c_interlocutor.py
Cerebro operativo del sistema SoyLeo AI.
Orquesta los agentes de producción según los comandos del usuario.

Puede ser instanciado directamente o ejecutado como script para pruebas:
    python dev_agents/agente_c_interlocutor.py "buscá estudios en Argentina"
"""

import sys
import asyncio
import importlib
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

# Agregar el root al path para que funcionen los imports del proyecto
ROOT = Path(__file__).parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv()

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.state_manager import state_manager, FlowState


# Intents reconocidos por el sistema
INTENTS = [
    "BUSCAR_LEADS",
    "VER_LEADS",
    "ENRIQUECER",
    "GENERAR_EMAILS",
    "ENVIAR_EMAILS",
    "FILTRAR",
    "VER_STATS",
    "EXPORTAR_CSV",
    "CONTESTAR_RESPUESTAS",
    "LIMPIAR_LEADS",
    "EDITAR_EMAIL",
    "DESCONOCIDO",
]

# Chips sugeridos según el intent ejecutado
CHIPS_POST_ACCION = {
    "BUSCAR_LEADS": ["mostrar leads", "generar emails", "exportar CSV"],
    "VER_LEADS": ["generar emails", "enriquecer leads", "exportar CSV"],
    "GENERAR_EMAILS": ["enviar todos", "revisar uno a uno", "cancelar"],
    "FILTRAR": ["generar emails", "ver stats", "exportar CSV"],
    "ENRIQUECER": ["generar emails", "ver stats"],
    "ENVIAR_EMAILS": ["ver stats", "exportar CSV"],
    "EXPORTAR_CSV": ["ver stats"],
    "VER_STATS": ["exportar CSV", "buscar más leads"],
    "CONTESTAR_RESPUESTAS": ["ver stats"],
    "LIMPIAR_LEADS": ["buscar leads Argentina", "buscar leads España"],
    "EDITAR_EMAIL":  ["enviar emails", "ver leads"],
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
• Buscar leads — encontrar estudios, colegios de arquitectura, asociaciones o federaciones en Argentina, Chile, Uruguay, Paraguay o España
• Enriquecer leads — completar datos de contacto (email, Instagram, web)
• Generar emails — redactar emails de contacto personalizados
• Enviar emails — enviar la campaña de emails por Gmail
• Filtrar — filtrar leads por país, estado o score
• Ver stats — ver estadísticas de la campaña
• Exportar CSV — exportar los leads a un archivo CSV
• Contestar respuestas — revisar y gestionar respuestas recibidas

Podés escribirme en lenguaje natural, por ejemplo:
  "buscá estudios de arquitectura en Chile"
  "encontrá colegios de arquitectura en Argentina"
  "buscá asociaciones de arquitectos en España"
  "generá emails para los leads nuevos"
  "exportá todo a CSV"
"""


class InterlocutorAgent(BaseAgent):
    name = "interlocutor"
    # Modelo rápido de Groq para clasificación de intent
    model_name = "llama-3.1-8b-instant"

    def __init__(self):
        super().__init__()

    async def classify_intent(self, text: str) -> dict:
        """
        Clasifica la intención del texto y extrae parámetros.
        Retorna dict con: intent, pais, lead_ids, estrategia.
        """
        prompt = f"""Analizá el siguiente mensaje de un usuario de un sistema SDR de ventas B2B de arquitectura.

MENSAJE: "{text}"

INTENTS POSIBLES (elegí exactamente uno):
- BUSCAR_LEADS: buscar/encontrar/scrapear estudios, colegios, asociaciones, federaciones, consejos, universidades u otras instituciones de arquitectura. Ejemplos: "buscá estudios en Argentina", "encontrá colegios de arquitectura en Chile", "quiero ver asociaciones de arquitectos en España"
- VER_LEADS: mostrar/listar/ver los leads ya guardados en la base de datos. Ejemplos: "mostramelos", "qué leads tengo", "ver leads"
- ENRIQUECER: completar datos de contacto de los leads. Ejemplos: "enriquecé los leads", "completá emails"
- GENERAR_EMAILS: redactar emails personalizados para los leads. Ejemplos: "generá emails", "redactá los mensajes"
- ENVIAR_EMAILS: enviar los emails generados. Ejemplos: "enviá los emails", "mandá la campaña"
- FILTRAR: filtrar leads por criterio de país o estado. Ejemplos: "filtrá por país", "solo los nuevos", "mostrá los contactados", "los de Argentina", "filtrá los descartados"
- VER_STATS: ver estadísticas y métricas. Ejemplos: "ver stats", "cuántos respondieron", "dame un resumen"
- EXPORTAR_CSV: exportar a CSV. Ejemplos: "exportá a CSV", "descargá los datos"
- CONTESTAR_RESPUESTAS: revisar y gestionar respuestas recibidas. Ejemplos: "contestar respuestas", "revisar inbox"
- LIMPIAR_LEADS: borrar/eliminar leads de la base de datos. Ejemplos: "borrá todos los leads", "limpiá la base", "eliminá los descartados"
- EDITAR_EMAIL: modificar o reescribir el email que el usuario está viendo. Ejemplos: "hacelo más corto", "cambiá el tono", "agregá urgencia", "reescribilo más formal"
- DESCONOCIDO: no encaja en ninguna de las anteriores

PAÍSES VÁLIDOS: AR (Argentina), CL (Chile), UY (Uruguay), PY (Paraguay), ES (España)
TIPOS DE OBJETIVO VÁLIDOS: "estudio" (estudios/oficinas de arquitectura), "colegio" (colegios/consejos profesionales de arquitectos), "asociacion" (asociaciones/federaciones/gremios), "universidad" (facultades/departamentos de arquitectura)
ESTRATEGIAS VÁLIDAS: clase_gratis, diagnostico, ver_web
ESTADOS VÁLIDOS: nuevo, contactado, respondio, descartado

Respondé SOLO con un JSON válido en este formato exacto, sin texto adicional:
{{
  "intent": "NOMBRE_DEL_INTENT",
  "pais": "AR" o null,
  "tipo": "estudio" o "colegio" o "asociacion" o "universidad" o null,
  "lead_ids": [] o [1, 2, 3],
  "estrategia": "clase_gratis" o null,
  "estado": "nuevo" o "contactado" o "respondio" o "descartado" o null,
  "razon": "una línea explicando por qué este intent"
}}

IMPORTANTE: Si el mensaje menciona "contactados", "nuevos", "respondieron", "descartados" → extraé el estado correspondiente (contactado, nuevo, respondio, descartado).

Si no podés determinar el país, dejá null.
Si no se mencionan IDs específicos de leads, dejá [].
Si no se menciona estrategia, dejá null.
Si no se especifica tipo de objetivo, dejá null (por defecto busca estudios).
"""

        try:
            # call_llm routes Groq-first with the "intent" token budget (200 tokens)
            raw = (await self.call_llm(prompt, task_type="intent")).strip()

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

    # Mensajes de inicio naturales por intent
    _START_MESSAGES = {
        "BUSCAR_LEADS":        "Arranco la búsqueda...",
        "VER_LEADS":           "Un momento, traigo los leads...",
        "ENRIQUECER":          "Enriqueciendo los datos de contacto...",
        "GENERAR_EMAILS":      "Generando los emails personalizados...",
        "ENVIAR_EMAILS":       "Enviando los emails por Gmail...",
        "FILTRAR":             "Filtrando leads...",
        "VER_STATS":           "Calculando estadísticas...",
        "EXPORTAR_CSV":        "Generando el archivo CSV...",
        "CONTESTAR_RESPUESTAS":"Revisando las respuestas recibidas...",
        "LIMPIAR_LEADS":       "Borrando leads...",
        "EDITAR_EMAIL":        "Reescribiendo el email...",
    }

    async def _handle_ver_stats(self) -> AgentResult:
        from core.database import get_leads, get_emails
        leads = await get_leads()
        emails = await get_emails()

        total = len(leads)
        por_estado: dict = {}
        por_pais: dict = {}
        for lead in leads:
            por_estado[lead.get("estado", "?")] = por_estado.get(lead.get("estado", "?"), 0) + 1
            por_pais[lead.get("pais", "?")] = por_pais.get(lead.get("pais", "?"), 0) + 1

        enviados = sum(1 for e in emails if e.get("enviado"))
        respondieron = por_estado.get("respondio", 0)

        estado_str = " | ".join(f"{k}: {v}" for k, v in por_estado.items())
        pais_str = " | ".join(f"{k}: {v}" for k, v in por_pais.items())

        msg = (
            f"Campaña: {total} leads totales\n"
            f"Estados — {estado_str}\n"
            f"Países — {pais_str}\n"
            f"Emails enviados: {enviados} | Respondieron: {respondieron}"
        )
        await self.chat(msg)
        return AgentResult(success=True, intent="VER_STATS", message=msg, data={"total": total, "por_estado": por_estado, "por_pais": por_pais})

    async def _handle_filtrar(self, classified: dict) -> AgentResult:
        from core.database import get_leads
        pais = classified.get("pais")
        estado = classified.get("estado")

        leads = await get_leads(pais=pais, estado=estado)
        await self.ws.send_leads_update(leads)

        filtros = []
        if pais:
            filtros.append(f"país {pais}")
        if estado:
            filtros.append(f"estado '{estado}'")
        filtro_str = " y ".join(filtros) if filtros else "todos"

        msg = (
            f"Mostrando {len(leads)} leads ({filtro_str})."
            if leads else
            f"No encontré leads con {filtro_str}."
        )
        await self.chat(msg)
        return AgentResult(success=True, intent="FILTRAR", message=msg, data={"total": len(leads)})

    async def _handle_limpiar_leads(self, classified: dict) -> AgentResult:
        from core.database import delete_leads
        lead_ids = classified.get("lead_ids") or []

        if lead_ids:
            await delete_leads(lead_ids)
            msg = f"Eliminé {len(lead_ids)} lead(s) de la base de datos."
        else:
            await delete_leads(None)
            msg = "Base de datos limpiada. Todos los leads fueron eliminados."

        await self.ws.send_leads_update([])
        await self.chat(msg)
        return AgentResult(success=True, intent="LIMPIAR_LEADS", message=msg, data={})

    async def _handle_editar_email(self, command: AgentCommand) -> AgentResult:
        email_id = command.active_email_id
        if not email_id:
            msg = "No sé qué email editar. Abrí el preview del email desde el panel y luego pedí el cambio."
            await self.chat(msg)
            return AgentResult(success=False, intent="EDITAR_EMAIL", message=msg, data={})

        from agents.redactor import RedactorAgent
        agent = RedactorAgent()
        ok = await agent.reescribir_email(email_id, command.text)

        if ok:
            msg = "Email actualizado. Lo ves en el preview."
        else:
            msg = "No pude reescribir el email. Intentá de nuevo."
        await self.chat(msg)
        return AgentResult(success=ok, intent="EDITAR_EMAIL", message=msg, data={"email_id": email_id})

    async def _handle_ver_leads(self, classified: dict) -> AgentResult:
        """Muestra los leads actuales de la DB sin ejecutar ningún agente."""
        from core.database import get_leads
        pais = classified.get("pais")
        estado = classified.get("estado")
        leads = await get_leads(pais=pais, estado=estado)
        await self.ws.send_leads_update(leads)

        if not leads:
            msg = "No hay leads en la base de datos todavía. ¿Busco algunos?"
        else:
            filtro = f" en {pais}" if pais else ""
            msg = f"Acá están los {len(leads)} leads{filtro}. Los ves en el panel de la derecha. ¿Qué hacemos con ellos?"

        await self.chat(msg)
        return AgentResult(success=True, intent="VER_LEADS", message=msg, data={"total": len(leads), "leads": leads})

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
        if intent == "VER_LEADS":
            return await self._handle_ver_leads(classified)
        if intent == "VER_STATS":
            return await self._handle_ver_stats()
        if intent == "FILTRAR":
            return await self._handle_filtrar(classified)
        if intent == "LIMPIAR_LEADS":
            return await self._handle_limpiar_leads(classified)
        if intent == "EDITAR_EMAIL":
            return await self._handle_editar_email(command)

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
        if classified.get("tipo"):
            enriched_params["tipo"] = classified["tipo"]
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

        # 4. Mensaje de inicio natural por intent
        start_msg = self._START_MESSAGES.get(intent, "Procesando...")
        await self.chat(start_msg)

        # 4b. Lógica especial para GENERAR_EMAILS: respetar selección del usuario
        if intent == "GENERAR_EMAILS":
            selected_from_ui = command.selected_leads or []
            leads_ids_from_llm = classified.get("lead_ids") or []
            texto_lower = command.text.lower()

            if selected_from_ui:
                # Hay leads tildados en el UI → usar esos
                command = AgentCommand(
                    text=command.text,
                    selected_leads=selected_from_ui,
                    params={**command.params, "lead_ids": selected_from_ui},
                )
                await self.chat(f"Generando emails para {len(selected_from_ui)} lead(s) seleccionado(s)...")
            elif leads_ids_from_llm:
                # El LLM extrajo IDs específicos del texto → seguir normalmente
                pass
            elif "todos" in texto_lower or "all" in texto_lower:
                # El usuario pidió explícitamente todos → dejar que el redactor lo maneje
                pass
            else:
                # No hay selección ni IDs → preguntar al usuario
                from core.database import get_leads as _get_leads
                leads_disp = await _get_leads(estado="nuevo")
                total = len(leads_disp)
                if total == 0:
                    await self.chat("No hay leads disponibles. Buscá leads primero.")
                    await self.set_inactive()
                    return AgentResult(success=True, intent=intent, message="Sin leads disponibles", data={})
                await self.chat(
                    f"Tenés {total} leads disponibles.\n"
                    f"• Tildá los que querés en el panel y pedilo de nuevo\n"
                    f"• O escribí \"todos\" para generar emails a los {total} leads"
                )
                await self.ws.send_chips(["todos los leads", "seleccionar manualmente"])
                await self.set_inactive()
                return AgentResult(success=True, intent=intent, message="Esperando selección del usuario", data={})

        # 5. Despachar al agente correcto
        result = await self.dispatch(intent, command, classified)

        # 6. Actualizar estado del flujo (post ejecución)
        await self.update_flow_state_post(intent, result)

        # 7. Emitir resultado por WebSocket
        if result.success:
            await self.log(f"Completado: {result.message}", "ok")
            # VER_LEADS ya emite su propio chat en _handle_ver_leads
            if intent != "VER_LEADS":
                await self.chat(result.message)
            # Después de buscar leads, mostrarlos automáticamente en el panel
            if intent == "BUSCAR_LEADS" and result.data.get("total", 0) > 0:
                from core.database import get_leads
                leads = await get_leads()
                await self.ws.send_leads_update(leads)
                await self.chat(f"Los ves en el panel. ¿Querés que genere los emails?")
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
