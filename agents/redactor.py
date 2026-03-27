import json
import re
import asyncio
from datetime import datetime, timezone
from pathlib import Path

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.database import get_leads, get_emails, insert_email

# Paths
_PROJECT_ROOT = Path(__file__).parent.parent
_SERVICE_PROFILE_PATH = _PROJECT_ROOT / "SERVICE_PROFILE.md"
_EMAILS_DRAFT_DIR = _PROJECT_ROOT / "data" / "emails_draft"

# Países que usan "vos"
_PAISES_VOS = {"AR", "UY"}


class RedactorAgent(BaseAgent):
    name = "redactor"

    def __init__(self):
        super().__init__()
        self._service_profile: str | None = None

    # ------------------------------------------------------------------ #
    #  run                                                                 #
    # ------------------------------------------------------------------ #

    async def run(self, command: AgentCommand) -> AgentResult:
        await self.set_active()

        lead_ids: list[int] | None = command.params.get("lead_ids")
        estrategia: str = command.params.get("estrategia", "clase_gratis")

        # --- Obtener leads ------------------------------------------------
        if lead_ids:
            leads_nuevo = await get_leads(estado="nuevo")
            leads_contactado = await get_leads(estado="contactado")
            todos = {lead["id"]: lead for lead in leads_nuevo + leads_contactado}
            leads = [todos[lid] for lid in lead_ids if lid in todos]
            if not leads:
                # Si los IDs no coinciden con nuevo/contactado, buscar en todos
                from core.database import DB_PATH
                import aiosqlite
                leads = []
                async with aiosqlite.connect(DB_PATH) as db:
                    db.row_factory = aiosqlite.Row
                    placeholders = ",".join("?" for _ in lead_ids)
                    async with db.execute(
                        f"SELECT * FROM leads WHERE id IN ({placeholders})", lead_ids
                    ) as cursor:
                        rows = await cursor.fetchall()
                        leads = [dict(r) for r in rows]
        else:
            leads_nuevo = await get_leads(estado="nuevo")
            leads_contactado = await get_leads(estado="contactado")
            leads = leads_nuevo + leads_contactado

        if not leads:
            await self.log("no hay leads para procesar", "warn")
            await self.set_inactive()
            return AgentResult(
                success=True,
                intent="redactar_emails",
                message="No hay leads en estado nuevo o contactado.",
                data={"emails_generados": 0},
            )

        total = len(leads)
        generados = 0
        omitidos = 0

        _EMAILS_DRAFT_DIR.mkdir(parents=True, exist_ok=True)

        for idx, lead in enumerate(leads, start=1):
            lead_id = lead["id"]
            nombre = lead.get("nombre", "arquitecto")

            # Determinar número de secuencia
            numero_secuencia = await self._numero_secuencia(lead_id)

            if numero_secuencia == 0:
                await self.log(
                    f"● omitiendo {nombre} ({lead.get('empresa', '')}) — secuencia completa",
                    "warn",
                )
                omitidos += 1
                continue

            await self.log(
                f"● generando email {idx}/{total} para {nombre} ({lead.get('empresa', '')})..."
            )

            try:
                email_data = await self._generar_email(lead, estrategia, numero_secuencia)
            except Exception as exc:
                await self.log(f"error generando email para lead {lead_id}: {exc}", "err")
                continue

            # Guardar en DB
            record = {
                "lead_id": lead_id,
                "asunto": email_data["asunto"],
                "cuerpo": email_data["cuerpo"],
                "estrategia": estrategia,
                "numero_secuencia": numero_secuencia,
            }
            await insert_email(record)

            # Guardar borrador en disco
            self._guardar_borrador(lead, email_data, estrategia, numero_secuencia)

            word_count = len(email_data["cuerpo"].split())
            await self.log(
                f'✓ email listo — asunto: "{email_data["asunto"]}" — {word_count} palabras',
                "ok",
            )
            generados += 1

        await self.log(
            f"✓ {generados} emails guardados en data/emails_draft/", "ok"
        )
        await self.set_inactive()

        return AgentResult(
            success=True,
            intent="redactar_emails",
            message=f"{generados} emails generados, {omitidos} omitidos (secuencia completa).",
            data={"emails_generados": generados, "omitidos": omitidos},
        )

    # ------------------------------------------------------------------ #
    #  _generar_email                                                      #
    # ------------------------------------------------------------------ #

    async def _generar_email(
        self, lead: dict, estrategia: str, numero_secuencia: int
    ) -> dict:
        # Cargar SERVICE_PROFILE una sola vez
        if self._service_profile is None:
            self._service_profile = _SERVICE_PROFILE_PATH.read_text(encoding="utf-8")

        pais = lead.get("pais", "AR").upper()
        pronombre = "vos" if pais in _PAISES_VOS else "tú"
        nombre = lead.get("nombre") or ""
        empresa = lead.get("empresa", "")
        ciudad = lead.get("ciudad", "")
        descripcion_breve = lead.get("notas") or ""
        web = lead.get("web") or ""

        # ---- System prompt -----------------------------------------------
        system_prompt = f"""Sos el asistente de escritura de Leo Diaz, arquitecto y ML engineer argentino \
que ayuda a estudios de arquitectura a implementar IA en sus procesos.

VOZ Y TONO:
- Escribís de colega a colega, arquitecto hablando con arquitecto.
- Tono directo, cálido y concreto — sin palabrería corporativa.
- Sin emojis bajo ninguna circunstancia.
- Sin frases de ventas genéricas como "solución integral", "innovación disruptiva", "transformar tu negocio".
- NUNCA mencionar precios ni planes.
- El cuerpo del email NO puede superar 120 palabras. Si lo supera, recortá hasta cumplir el límite.
- Apertura siempre con "Hola {nombre}," si hay nombre, o "Hola," si no hay nombre.
- NUNCA sonar como vendedor de software o startup.

PERSONALIZACIÓN:
- Usá "{pronombre}" como pronombre de segunda persona para este destinatario ({pais}).
- Mencioná el nombre del estudio y/o ciudad si están disponibles.
- Si hay una descripcion_breve del estudio, hacer una referencia específica a su tipo de trabajo.

ESTRUCTURA DEL EMAIL:
- Apertura: una oración que conecte con el trabajo del estudio.
- Desarrollo: en 2-3 oraciones, qué hace Leo y por qué es relevante para estudios de arquitectura.
- Cierre con exactamente 3 opciones de acción (CTA triple), numeradas del 1 al 3.
- Firmar con "Leo" al final.

SECUENCIAS:
- Email 1 (primer contacto): presentación, no mencionar emails anteriores.
- Email 2 (seguimiento, día 5): referencia breve al email anterior, agregar un dato o ejemplo nuevo, brevísimo.
- Email 3 (cierre suave, día 10): última vez que escribe por ahora, dejar la puerta abierta con link a soyleoai.com.

ESTRATEGIAS DE CTA:
- "clase_gratis": las 3 opciones giran en torno a acceso a una clase grabada gratuita de 30 min sobre IA en arquitectura.
- "diagnostico": las 3 opciones son variantes de una llamada de diagnóstico gratuito de 20 min para ver qué automatizar en el estudio.
- "ver_web": las 3 opciones llevan a explorar casos de uso en soyleoai.com o Instagram @soy.leo_ai.

CONTEXTO DE LEO:
{self._service_profile}
"""

        # ---- User prompt -------------------------------------------------
        user_prompt = f"""Generá el email con estos datos:

Estudio: {empresa}
Nombre del contacto: {nombre if nombre else "(sin nombre)"}
Ciudad: {ciudad if ciudad else "(sin datos)"}
País: {pais}
Descripción del estudio: {descripcion_breve if descripcion_breve else "(sin datos)"}
Web del estudio: {web if web else "(sin datos)"}
Estrategia de CTA: {estrategia}
Número de email en la secuencia: {numero_secuencia}

Devolvé ÚNICAMENTE un JSON válido con exactamente tres claves: "asunto", "cuerpo", "cta".
No incluyas ningún texto fuera del JSON."""

        # ---- Llamar a Gemini ---------------------------------------------
        raw = await self.call_gemini(user_prompt, system=system_prompt)
        email_data = self._parsear_json(raw)

        # Validar longitud del cuerpo; si supera 120 palabras, pedir recorte
        word_count = len(email_data.get("cuerpo", "").split())
        if word_count > 120:
            retry_prompt = (
                f"El cuerpo del email que generaste tiene {word_count} palabras. "
                f"Recortalo a máximo 120 palabras manteniendo el mismo tono y estructura. "
                f"Devolvé ÚNICAMENTE el JSON con las claves 'asunto', 'cuerpo', 'cta'.\n\n"
                f"Email original:\n{raw}"
            )
            raw2 = await self.call_gemini(retry_prompt)
            email_data = self._parsear_json(raw2)

        return email_data

    # ------------------------------------------------------------------ #
    #  _numero_secuencia                                                   #
    # ------------------------------------------------------------------ #

    async def _numero_secuencia(self, lead_id: int) -> int:
        """
        Retorna el número del próximo email a generar para este lead.
        0 significa que ya se completaron los 3 emails.
        """
        emails = await get_emails(lead_id=lead_id)

        # Filtrar solo los enviados (o todos los que existen como borradores/registros)
        # Usamos todos los registros en DB como referencia de la secuencia
        if not emails:
            return 1

        # Ordenar por numero_secuencia
        emails_sorted = sorted(emails, key=lambda e: e.get("numero_secuencia", 0))
        enviados_count = len(emails_sorted)

        if enviados_count >= 3:
            return 0

        # Verificar si alguno tuvo respuesta
        for e in emails_sorted:
            if e.get("respuesta_recibida") or e.get("respuesta_recibida") == 1:
                return 0

        ultimo = emails_sorted[-1]
        enviado_en_raw = ultimo.get("enviado_en")

        # Si el último no tiene fecha de envío aún (borrador sin enviar), no avanzar
        if not enviado_en_raw:
            # Ya existe un borrador en la secuencia actual, devolver esa secuencia
            return ultimo.get("numero_secuencia", enviados_count)

        # Calcular días desde el último envío
        try:
            if isinstance(enviado_en_raw, str):
                enviado_en = datetime.fromisoformat(enviado_en_raw.replace("Z", "+00:00"))
            else:
                enviado_en = enviado_en_raw
            # Asegurar timezone-aware
            if enviado_en.tzinfo is None:
                enviado_en = enviado_en.replace(tzinfo=timezone.utc)
            dias = (datetime.now(timezone.utc) - enviado_en).days
        except Exception:
            dias = 0

        next_seq = enviados_count + 1  # 2 o 3

        if next_seq == 2 and dias >= 5:
            return 2
        if next_seq == 3 and dias >= 10:
            return 3

        # Aún no es momento de enviar el siguiente
        # Devolvemos el número de secuencia siguiente de todas formas
        # para que el agente pueda generar el borrador si se lo piden explícitamente
        return next_seq

    # ------------------------------------------------------------------ #
    #  _parsear_json                                                       #
    # ------------------------------------------------------------------ #

    @staticmethod
    def _parsear_json(raw: str) -> dict:
        """Limpia bloques ```json y parsea el JSON de la respuesta de Gemini."""
        text = raw.strip()
        # Remover bloques ```json ... ```
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
        return json.loads(text)

    # ------------------------------------------------------------------ #
    #  _guardar_borrador                                                   #
    # ------------------------------------------------------------------ #

    def _guardar_borrador(
        self,
        lead: dict,
        email_data: dict,
        estrategia: str,
        numero_secuencia: int,
    ) -> None:
        lead_id = lead["id"]
        nombre = lead.get("nombre", "")
        empresa = lead.get("empresa", "")
        pais = lead.get("pais", "")

        separador = "─" * 37

        contenido = (
            f"LEAD: {nombre} — {empresa} ({pais})\n"
            f"ESTRATEGIA: {estrategia}\n"
            f"SECUENCIA: {numero_secuencia}\n"
            f"{separador}\n"
            f"ASUNTO: {email_data.get('asunto', '')}\n"
            f"{separador}\n"
            f"{email_data.get('cuerpo', '')}\n"
            f"\nLeo\n"
            f"{separador}\n"
        )

        path = _EMAILS_DRAFT_DIR / f"lead_{lead_id}.txt"
        path.write_text(contenido, encoding="utf-8")


# ------------------------------------------------------------------ #
#  Bloque de prueba standalone                                         #
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    import asyncio
    from core.database import init_db

    # Cambiar este ID al lead que quieras probar
    TEST_LEAD_ID = 1
    TEST_ESTRATEGIA = "clase_gratis"

    async def main():
        await init_db()
        agent = RedactorAgent()
        command = AgentCommand(
            text="generar emails",
            params={
                "lead_ids": [TEST_LEAD_ID],
                "estrategia": TEST_ESTRATEGIA,
            },
        )
        result = await agent.run(command)
        print(f"\nResultado: {result.message}")
        print(f"Data: {result.data}")

        # Mostrar el borrador generado
        draft_path = _EMAILS_DRAFT_DIR / f"lead_{TEST_LEAD_ID}.txt"
        if draft_path.exists():
            print("\n" + "=" * 50)
            print(draft_path.read_text(encoding="utf-8"))

    asyncio.run(main())
