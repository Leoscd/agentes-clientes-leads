import asyncio
import base64
import os
import pickle
from datetime import datetime, timezone, timedelta
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.database import get_emails, get_leads, update_lead_estado

# Rutas de archivos de autenticación — se guardan en la raíz del proyecto
_ROOT = Path(__file__).parent.parent
CREDENTIALS_PATH = _ROOT / "core" / "credentials.json"
TOKEN_PATH = _ROOT / "core" / "token.json"

SCOPES = [
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.readonly",
]

LIMITE_DIARIO = 30


# ---------------------------------------------------------------------------
# Helpers de DB que no están expuestos directamente en core/database.py
# ---------------------------------------------------------------------------

import aiosqlite
from core.database import DB_PATH


async def _get_lead_by_id(lead_id: int) -> dict | None:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None


async def _marcar_email_enviado(email_id: int, message_id: str):
    now_iso = datetime.now(timezone.utc).isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE emails SET enviado = 1, enviado_en = ? WHERE id = ?",
            (now_iso, email_id),
        )
        await db.commit()


async def _contar_enviados_hoy() -> int:
    """Cuenta los emails marcados como enviados cuyo enviado_en es de hoy (UTC)."""
    hoy = datetime.now(timezone.utc).date().isoformat()
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT COUNT(*) FROM emails WHERE enviado = 1 AND enviado_en LIKE ?",
            (f"{hoy}%",),
        ) as cur:
            row = await cur.fetchone()
            return row[0] if row else 0


# ---------------------------------------------------------------------------
# Agente
# ---------------------------------------------------------------------------


class SenderAgent(BaseAgent):
    name = "sender"

    # ------------------------------------------------------------------
    # Autenticación Gmail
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
    # Construcción del mensaje MIME
    # ------------------------------------------------------------------

    def _crear_mensaje(self, destinatario: str, asunto: str, cuerpo: str) -> dict:
        msg = MIMEText(cuerpo, "plain", "utf-8")
        msg["to"] = destinatario
        msg["from"] = os.getenv("GMAIL_USER", "")
        msg["subject"] = asunto
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        return {"raw": raw}

    # ------------------------------------------------------------------
    # Envío de un email individual
    # ------------------------------------------------------------------

    async def _enviar(self, email: dict) -> bool:
        """Intenta enviar el email dado. Actualiza DB en caso de éxito."""
        lead = await _get_lead_by_id(email["lead_id"])

        if not lead or not lead.get("email"):
            await self.log(
                f"● lead_id={email['lead_id']} no tiene email — saltando",
                "warn",
            )
            return False

        destinatario = lead["email"]
        nombre_lead = f"{lead.get('nombre', '')} ({lead.get('empresa', '')})"
        await self.log(f"● enviando a {destinatario} ({nombre_lead})...")

        mensaje = self._crear_mensaje(destinatario, email["asunto"], email["cuerpo"])
        loop = asyncio.get_event_loop()

        async def _intentar_envio() -> dict:
            service = await loop.run_in_executor(None, self._get_gmail_service)
            return await loop.run_in_executor(
                None,
                lambda: service.users()
                .messages()
                .send(userId="me", body=mensaje)
                .execute(),
            )

        # Primer intento
        try:
            resultado = await _intentar_envio()
        except Exception as e:
            err_str = str(e)

            # Error de autenticación — no reintentar
            if "401" in err_str or "403" in err_str or "invalid_grant" in err_str:
                await self.log(
                    f"✗ error de auth al enviar a {destinatario}: {err_str}", "err"
                )
                return False

            # Rate limit — esperar 60 s y reintentar una vez
            if "429" in err_str:
                await self.log(
                    "⚠ rate limit de Gmail (429) — esperando 60 s...", "warn"
                )
                await asyncio.sleep(60)
                try:
                    resultado = await _intentar_envio()
                except Exception as e2:
                    await self.log(
                        f"✗ falló tras rate-limit retry ({destinatario}): {e2}", "err"
                    )
                    return False
            else:
                # Error de red — reintentar una vez después de 3 s
                await self.log(
                    f"⚠ error de red, reintentando en 3 s... ({err_str})", "warn"
                )
                await asyncio.sleep(3)
                try:
                    resultado = await _intentar_envio()
                except Exception as e2:
                    await self.log(
                        f"✗ error de conexión con la API de Gmail después de 2 intentos ({destinatario}): {e2}",
                        "err",
                    )
                    return False

        message_id = resultado.get("id", "?")
        await self.log(f"✓ enviado — message_id: {message_id}", "ok")

        # Actualizar DB
        await _marcar_email_enviado(email["id"], message_id)
        await update_lead_estado(email["lead_id"], "contactado")

        return True

    # ------------------------------------------------------------------
    # Método principal
    # ------------------------------------------------------------------

    async def run(self, command: AgentCommand) -> AgentResult:
        await self.set_active()

        try:
            email_ids: list[int] | None = command.params.get("email_ids")

            # Obtener emails a enviar
            if email_ids:
                todos = await get_emails()
                emails_a_enviar = [e for e in todos if e["id"] in email_ids]
            else:
                emails_a_enviar = await get_emails(enviado=False)

            if not emails_a_enviar:
                await self.log("● no hay emails pendientes de envío", "info")
                await self.set_inactive()
                return AgentResult(
                    success=True,
                    intent="sender",
                    message="No hay emails pendientes de envío.",
                    data={"enviados": 0, "total": 0},
                )

            # Verificar límite diario
            enviados_hoy = await _contar_enviados_hoy()
            disponibles = LIMITE_DIARIO - enviados_hoy

            if disponibles <= 0:
                msg = (
                    f"Límite diario de {LIMITE_DIARIO} emails alcanzado. "
                    "Próximo envío disponible mañana."
                )
                await self.log(f"✗ {msg}", "warn")
                await self.set_inactive()
                return AgentResult(
                    success=False,
                    intent="sender",
                    message=msg,
                    data={"enviados": 0, "total": len(emails_a_enviar)},
                )

            # Recortar al límite disponible
            if len(emails_a_enviar) > disponibles:
                await self.log(
                    f"⚠ se enviarán solo {disponibles} de {len(emails_a_enviar)} "
                    f"(límite diario: {LIMITE_DIARIO})",
                    "warn",
                )
                emails_a_enviar = emails_a_enviar[:disponibles]

            total = len(emails_a_enviar)
            await self.log(f"● iniciando envío de {total} emails...")

            enviados = 0
            for email in emails_a_enviar:
                ok = await self._enviar(email)
                if ok:
                    enviados += 1

            resumen = f"✓ {enviados}/{total} emails enviados correctamente"
            nivel = "ok" if enviados == total else "warn"
            await self.log(resumen, nivel)

            await self.set_inactive()
            return AgentResult(
                success=True,
                intent="sender",
                message=resumen,
                data={"enviados": enviados, "total": total},
            )

        except FileNotFoundError as e:
            await self.log(f"✗ {e}", "err")
            await self.set_error(str(e))
            return AgentResult(
                success=False,
                intent="sender",
                message=str(e),
                data={},
            )
        except Exception as e:
            await self.log(f"✗ error inesperado: {e}", "err")
            await self.set_error(str(e))
            return AgentResult(
                success=False,
                intent="sender",
                message=f"Error inesperado: {e}",
                data={},
            )

    # ------------------------------------------------------------------
    # Leer respuestas del inbox
    # ------------------------------------------------------------------

    async def leer_respuestas(self) -> list:
        """
        Busca en el inbox mensajes de las últimas 24 h que provengan de
        leads conocidos, actualiza su estado a 'respondio' y devuelve
        una lista de dicts con la información.
        """
        loop = asyncio.get_event_loop()

        try:
            service = await loop.run_in_executor(None, self._get_gmail_service)
        except FileNotFoundError as e:
            await self.log(f"✗ {e}", "err")
            return []

        # Obtener lista de mensajes recientes
        try:
            response = await loop.run_in_executor(
                None,
                lambda: service.users()
                .messages()
                .list(userId="me", q="newer_than:1d", maxResults=50)
                .execute(),
            )
        except Exception as e:
            await self.log(f"✗ error al listar inbox: {e}", "err")
            return []

        mensajes_raw = response.get("messages", [])
        if not mensajes_raw:
            await self.log("● inbox: sin mensajes nuevos en las últimas 24 h", "info")
            return []

        # Cargar todos los leads para hacer matching por email
        todos_leads = await get_leads()
        leads_por_email = {
            lead["email"].lower(): lead
            for lead in todos_leads
            if lead.get("email")
        }

        respuestas = []

        for msg_ref in mensajes_raw:
            try:
                msg = await loop.run_in_executor(
                    None,
                    lambda mid=msg_ref["id"]: service.users()
                    .messages()
                    .get(userId="me", id=mid, format="metadata",
                         metadataHeaders=["From", "Subject"])
                    .execute(),
                )
            except Exception as e:
                await self.log(f"⚠ no se pudo leer mensaje {msg_ref['id']}: {e}", "warn")
                continue

            headers = {
                h["name"]: h["value"]
                for h in msg.get("payload", {}).get("headers", [])
            }
            from_header = headers.get("From", "")
            snippet = msg.get("snippet", "")

            # Extraer la dirección limpia del campo From
            from_email = from_header
            if "<" in from_header:
                from_email = from_header.split("<")[-1].rstrip(">").strip()
            from_email_lower = from_email.lower()

            if from_email_lower not in leads_por_email:
                continue

            lead = leads_por_email[from_email_lower]

            # Actualizar estado solo si no estaba ya en 'respondio'
            if lead.get("estado") != "respondio":
                await update_lead_estado(lead["id"], "respondio")
                await self.chat(f"Nueva respuesta de {lead.get('nombre', from_email)}")
                await self.log(
                    f"✓ respuesta de {lead.get('nombre')} ({from_email}) — estado → respondio",
                    "ok",
                )

            respuestas.append(
                {
                    "lead_id": lead["id"],
                    "from_email": from_email,
                    "snippet": snippet,
                    "clasificacion": "pendiente",
                }
            )

        return respuestas

    # ------------------------------------------------------------------
    # Test de conexión (no envía nada)
    # ------------------------------------------------------------------

    async def _test_connection(self):
        """Verifica la autenticación con Gmail sin enviar ningún email."""
        await self.log("● verificando conexión con Gmail...", "info")
        loop = asyncio.get_event_loop()
        try:
            service = await loop.run_in_executor(None, self._get_gmail_service)
            profile = await loop.run_in_executor(
                None,
                lambda: service.users().getProfile(userId="me").execute(),
            )
            email_cuenta = profile.get("emailAddress", "desconocido")
            await self.log(f"✓ autenticación OK — cuenta: {email_cuenta}", "ok")
            print(f"[sender] ✓ conectado como {email_cuenta}")
        except FileNotFoundError as e:
            await self.log(f"✗ {e}", "err")
            print(f"[sender] ✗ {e}")
        except Exception as e:
            await self.log(f"✗ error de autenticación: {e}", "err")
            print(f"[sender] ✗ error de autenticación: {e}")


# ---------------------------------------------------------------------------
# Entrypoint de prueba
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    agent = SenderAgent()
    # Solo testea la conexión, no envía nada
    asyncio.run(agent._test_connection())
