import asyncio
import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.database import get_leads, update_lead_estado

# ---------------------------------------------------------------------------
# Rutas de archivos de autenticación — mismas que sender.py
# ---------------------------------------------------------------------------

_ROOT = Path(__file__).parent.parent
CREDENTIALS_PATH = _ROOT / "core" / "credentials.json"
TOKEN_PATH = _ROOT / "core" / "token.json"
ALERTAS_PATH = _ROOT / "data" / "alertas_pendientes.json"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]

# Categorías que requieren guardar una alerta
_CATEGORIAS_ALERTA = {"INTERESADO", "PIDE_INFO"}

_SYSTEM_CLASIFICADOR = """Sos un clasificador de respuestas de email para un sistema SDR de ventas B2B.
Leo Diaz (arquitecto y ML engineer) envía emails a estudios de arquitectura ofreciendo servicios de IA.

Tu tarea es analizar la respuesta de un lead y:
1. Clasificarla en UNA de estas categorías exactas:
   - INTERESADO: el lead muestra interés en saber más o en agendar algo
   - NO_INTERESADO: el lead rechaza explícitamente o pide no recibir más emails
   - PIDE_INFO: el lead hace una pregunta concreta sobre los servicios o precios
   - FUERA_DE_OFICINA: respuesta automática de ausencia
   - OTRO: no entra en ninguna categoría anterior

2. Extraer la intención principal en UNA oración en español, concisa y directa.

Devolvé ÚNICAMENTE un JSON con dos claves: "clasificacion" y "intencion".
No agregues explicaciones fuera del JSON."""


class ReplyHandlerAgent(BaseAgent):
    name = "reply_handler"
    task_type = "reply"

    # ------------------------------------------------------------------
    # Autenticación Gmail (idéntica a sender.py)
    # ------------------------------------------------------------------

    def _get_gmail_service(self):
        """Construye y devuelve el servicio autenticado de Gmail (síncrono)."""
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        if not CREDENTIALS_PATH.exists():
            raise FileNotFoundError(
                "No se encontró credentials.json. "
                "Descargá credentials.json desde Google Cloud Console y ubicalo en core/credentials.json"
            )

        creds = None

        if TOKEN_PATH.exists():
            creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    str(CREDENTIALS_PATH), SCOPES
                )
                creds = flow.run_local_server(port=0)

            TOKEN_PATH.write_text(creds.to_json())

        return build("gmail", "v1", credentials=creds)

    # ------------------------------------------------------------------
    # Clasificación con Gemini
    # ------------------------------------------------------------------

    async def _clasificar_respuesta(
        self, from_email: str, asunto: str, cuerpo: str
    ) -> dict:
        """Llama al LLM (Groq via call_llm) para clasificar la respuesta y parsea el JSON devuelto."""
        cuerpo_truncado = cuerpo[:2000] if len(cuerpo) > 2000 else cuerpo

        prompt = (
            f"De: {from_email}\n"
            f"Asunto: {asunto}\n\n"
            f"Cuerpo:\n{cuerpo_truncado}"
        )

        try:
            raw = await self.call_llm(prompt, system=_SYSTEM_CLASIFICADOR, task_type="reply")
        except Exception as e:
            await self.log(f"error al llamar al LLM para {from_email}: {e}", "err")
            return {"clasificacion": "OTRO", "intencion": "Error al clasificar con el LLM."}

        return self._parsear_json_clasificacion(raw)

    @staticmethod
    def _parsear_json_clasificacion(raw: str) -> dict:
        """Limpia bloques ```json y parsea el JSON de la respuesta de Gemini."""
        text = raw.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
        try:
            data = json.loads(text)
            return {
                "clasificacion": data.get("clasificacion", "OTRO"),
                "intencion": data.get("intencion", ""),
            }
        except json.JSONDecodeError:
            return {"clasificacion": "OTRO", "intencion": "No se pudo parsear la respuesta del LLM."}

    # ------------------------------------------------------------------
    # Guardar alerta en data/alertas_pendientes.json
    # ------------------------------------------------------------------

    async def _guardar_alerta(self, alerta: dict) -> None:
        """Append de una alerta al archivo JSON de alertas pendientes."""
        ALERTAS_PATH.parent.mkdir(parents=True, exist_ok=True)

        alertas: list = []
        if ALERTAS_PATH.exists():
            try:
                contenido = ALERTAS_PATH.read_text(encoding="utf-8").strip()
                if contenido:
                    alertas = json.loads(contenido)
            except (json.JSONDecodeError, OSError) as e:
                await self.log(f"advertencia al leer alertas existentes: {e}", "warn")
                alertas = []

        alertas.append(alerta)

        try:
            ALERTAS_PATH.write_text(
                json.dumps(alertas, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError as e:
            await self.log(f"error al escribir alertas_pendientes.json: {e}", "err")

    # ------------------------------------------------------------------
    # Extraer cuerpo del mensaje desde el payload de Gmail
    # ------------------------------------------------------------------

    @staticmethod
    def _extraer_cuerpo(payload: dict) -> str:
        """Extrae y decodifica el cuerpo de texto plano de un mensaje de Gmail."""
        body_data = payload.get("body", {}).get("data", "")
        if body_data:
            return base64.urlsafe_b64decode(body_data.encode()).decode("utf-8", errors="replace")

        parts = payload.get("parts", [])
        for part in parts:
            if part.get("mimeType", "") == "text/plain":
                data = part.get("body", {}).get("data", "")
                if data:
                    return base64.urlsafe_b64decode(data.encode()).decode("utf-8", errors="replace")

        # Buscar recursivamente en partes anidadas
        for part in parts:
            for sub in part.get("parts", []):
                if sub.get("mimeType", "") == "text/plain":
                    data = sub.get("body", {}).get("data", "")
                    if data:
                        return base64.urlsafe_b64decode(data.encode()).decode("utf-8", errors="replace")

        return ""

    # ------------------------------------------------------------------
    # Método principal
    # ------------------------------------------------------------------

    async def run(self, command: AgentCommand) -> AgentResult:
        await self.set_active()

        horas_atras: int = command.params.get("horas_atras", 24)
        query = f"is:inbox newer_than:{horas_atras}h"

        loop = asyncio.get_event_loop()

        # Obtener servicio de Gmail
        try:
            service = await loop.run_in_executor(None, self._get_gmail_service)
        except FileNotFoundError as e:
            await self.log(f"credenciales no encontradas: {e}", "err")
            await self.set_error(str(e))
            return AgentResult(
                success=False,
                intent="reply_handler",
                message=str(e),
                data={},
            )
        except Exception as e:
            await self.log(f"error al autenticar Gmail: {e}", "err")
            await self.set_error(str(e))
            return AgentResult(
                success=False,
                intent="reply_handler",
                message=f"Error al autenticar Gmail: {e}",
                data={},
            )

        # Cargar leads con email desde la DB
        try:
            todos_leads = await get_leads()
        except Exception as e:
            await self.log(f"error al cargar leads desde la DB: {e}", "err")
            await self.set_error(str(e))
            return AgentResult(
                success=False,
                intent="reply_handler",
                message=f"Error al cargar leads: {e}",
                data={},
            )

        leads_por_email: dict[str, dict] = {
            lead["email"].lower(): lead
            for lead in todos_leads
            if lead.get("email")
        }

        if not leads_por_email:
            await self.log("no hay leads con email registrado en la DB", "warn")
            await self.set_inactive()
            return AgentResult(
                success=True,
                intent="reply_handler",
                message="No hay leads con email registrado.",
                data={"respuestas": [], "total": 0},
            )

        # Listar mensajes del inbox en la ventana de tiempo indicada
        try:
            response = await loop.run_in_executor(
                None,
                lambda: service.users()
                .messages()
                .list(userId="me", q=query, maxResults=100)
                .execute(),
            )
        except Exception as e:
            await self.log(f"error al listar inbox de Gmail: {e}", "err")
            await self.set_error(str(e))
            return AgentResult(
                success=False,
                intent="reply_handler",
                message=f"Error al listar inbox: {e}",
                data={},
            )

        mensajes_raw = response.get("messages", [])
        if not mensajes_raw:
            await self.log(
                f"inbox: sin mensajes nuevos en las últimas {horas_atras} h", "info"
            )
            await self.set_inactive()
            return AgentResult(
                success=True,
                intent="reply_handler",
                message=f"Sin mensajes nuevos en las últimas {horas_atras} horas.",
                data={"respuestas": [], "total": 0},
            )

        await self.log(
            f"encontrados {len(mensajes_raw)} mensajes en inbox, "
            f"cruzando contra {len(leads_por_email)} leads conocidos..."
        )

        respuestas: list[dict] = []

        # Procesar de más reciente a más antiguo
        for msg_ref in mensajes_raw:
            msg_id = msg_ref["id"]

            try:
                msg = await loop.run_in_executor(
                    None,
                    lambda mid=msg_id: service.users()
                    .messages()
                    .get(userId="me", id=mid, format="full")
                    .execute(),
                )
            except Exception as e:
                await self.log(f"no se pudo leer mensaje {msg_id}: {e}", "warn")
                continue

            headers: dict[str, str] = {
                h["name"]: h["value"]
                for h in msg.get("payload", {}).get("headers", [])
            }
            from_header = headers.get("From", "")
            asunto = headers.get("Subject", "(sin asunto)")

            from_email = from_header
            if "<" in from_header:
                from_email = from_header.split("<")[-1].rstrip(">").strip()
            from_email_lower = from_email.lower()

            if from_email_lower not in leads_por_email:
                continue

            lead = leads_por_email[from_email_lower]
            lead_id = lead["id"]
            nombre_lead = lead.get("nombre", from_email)
            empresa_lead = lead.get("empresa", "")

            await self.log(
                f"respuesta de {nombre_lead} ({empresa_lead}) — asunto: \"{asunto}\""
            )

            cuerpo = self._extraer_cuerpo(msg.get("payload", {}))
            if not cuerpo:
                cuerpo = msg.get("snippet", "")

            try:
                clasificacion_data = await self._clasificar_respuesta(
                    from_email, asunto, cuerpo
                )
            except Exception as e:
                await self.log(f"error inesperado al clasificar {from_email}: {e}", "err")
                clasificacion_data = {"clasificacion": "OTRO", "intencion": "Error inesperado."}

            clasificacion = clasificacion_data.get("clasificacion", "OTRO")
            intencion = clasificacion_data.get("intencion", "")

            await self.log(f"clasificacion={clasificacion} | {intencion}", "ok")

            # Actualizar estado del lead
            if clasificacion == "NO_INTERESADO":
                try:
                    await update_lead_estado(lead_id, "descartado")
                except Exception as e:
                    await self.log(f"error al actualizar lead {lead_id}: {e}", "err")
            else:
                estado_actual = lead.get("estado", "")
                if estado_actual not in ("respondio", "descartado"):
                    try:
                        await update_lead_estado(lead_id, "respondio")
                    except Exception as e:
                        await self.log(f"error al actualizar lead {lead_id}: {e}", "err")

            # Guardar alerta si corresponde
            if clasificacion in _CATEGORIAS_ALERTA:
                alerta = {
                    "lead_id": lead_id,
                    "nombre": nombre_lead,
                    "empresa": empresa_lead,
                    "from_email": from_email,
                    "asunto": asunto,
                    "clasificacion": clasificacion,
                    "intencion": intencion,
                    "gmail_message_id": msg_id,
                    "creado_en": datetime.now(timezone.utc).isoformat(),
                }
                try:
                    await self._guardar_alerta(alerta)
                    await self.chat(
                        f"Alerta: {nombre_lead} ({empresa_lead}) — {clasificacion}: {intencion}"
                    )
                except Exception as e:
                    await self.log(f"error al guardar alerta: {e}", "err")

            respuestas.append({
                "lead_id": lead_id,
                "nombre": nombre_lead,
                "empresa": empresa_lead,
                "from_email": from_email,
                "asunto": asunto,
                "clasificacion": clasificacion,
                "intencion": intencion,
                "gmail_message_id": msg_id,
            })

        total = len(respuestas)
        mensaje = f"{total} respuesta{'s' if total != 1 else ''} procesada{'s' if total != 1 else ''}"
        await self.log(f"finalizado — {mensaje}", "ok")

        await self.set_inactive()
        return AgentResult(
            success=True,
            intent="reply_handler",
            message=mensaje,
            data={"respuestas": respuestas, "total": total},
        )


# ---------------------------------------------------------------------------
# Entrypoint de prueba standalone
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from core.database import init_db

    async def main():
        await init_db()
        agent = ReplyHandlerAgent()
        command = AgentCommand(
            text="leer respuestas",
            params={"horas_atras": 24},
        )
        result = await agent.run(command)
        print(f"\nResultado: {result.message}")
        for r in result.data.get("respuestas", []):
            print(f"  - {r['nombre']} ({r['empresa']}) | {r['clasificacion']} | {r['intencion']}")

    asyncio.run(main())
