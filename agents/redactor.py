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

# Firma estática que se agrega al final de cada email generado
_SIGNATURE = """\

--
Leo Díaz
soyleoai.com | ig: @soy.leo_ai | linkedin.com/in/leo-iml"""

# Palabras clave que indican que el lead es una institución (no un estudio privado)
_INSTITUTION_KEYWORDS = {
    "colegio", "asociación", "asociacion", "federación", "federacion",
    "consejo", "universidad", "municipio", "municipalidad", "fundación",
    "fundacion", "instituto", "camara", "cámara", "gremio", "sindicato",
    "sociedad", "agrupacion", "agrupación", "centro", "comision", "comisión",
}


class RedactorAgent(BaseAgent):
    name = "redactor"
    task_type = "email"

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
                "cuerpo": email_data["cuerpo"] + _SIGNATURE,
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

    @staticmethod
    def _detectar_tipo_lead(empresa: str) -> str:
        """Devuelve 'institucion' si la empresa parece un colegio/asociación, 'profesional' si no."""
        empresa_lower = empresa.lower()
        for kw in _INSTITUTION_KEYWORDS:
            if kw in empresa_lower:
                return "institucion"
        return "profesional"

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

        # Auto-detectar si es institución y ajustar estrategia
        tipo_lead = self._detectar_tipo_lead(empresa)
        estrategia_efectiva = estrategia
        if tipo_lead == "institucion" and estrategia == "clase_gratis":
            estrategia_efectiva = "taller_gratis"

        # ---- System prompt -----------------------------------------------
        system_prompt = f"""Sos Leo Diaz escribiendo un email en primera persona. Leo es arquitecto y ML engineer argentino, \
y contacta a colegas de su misma profesión para ofrecerles su ayuda con IA.

IDENTIDAD Y VOZ:
- Escribís en primera persona como Leo, no como un asistente.
- Arquitecto hablando con arquitectos — usás el lenguaje del oficio, no el de un vendedor de software.
- Tono: cercano, humano, con algo de humor sutil si viene natural. Como un mensaje de un colega que encontró algo útil y quiere compartirlo.
- Mostrás empatía real: sabés lo que es trabajar en un estudio, las presiones de obra, los planos, los clientes difíciles.
- Sin emojis. Sin palabrería corporativa. Sin frases hechas de marketing.
- NUNCA mencionar precios ni planes.
- NUNCA sonar como un bot, una startup o un vendedor.

LONGITUD Y FORMATO:
- El cuerpo del email debe tener entre 150 y 200 palabras. Ni más ni menos.
- Apertura siempre con "Hola {nombre}," si hay nombre disponible, o "Hola," si no hay nombre. La siguiente oración es SIEMPRE la presentación de Leo.
- Párrafos cortos (2-3 oraciones máximo cada uno). Fácil de leer en el celular.
- NO incluyas firma al final del cuerpo, se agrega automáticamente.

TIPO DE DESTINATARIO: {"institución (colegio, asociación, federación o entidad gremial)" if tipo_lead == "institucion" else "estudio o profesional independiente"}
{"- Estás escribiendo a una institución que agrupa arquitectos. Tu propuesta es para sus SOCIOS o MIEMBROS, no solo para la institución. Podés ofrecer una charla, taller o evento." if tipo_lead == "institucion" else "- Estás escribiendo a un colega que trabaja en su propio estudio. Conectá con sus desafíos diarios: tiempo, clientes, documentación, presupuestos."}

PERSONALIZACIÓN OBLIGATORIA:
- Usá "{pronombre}" como pronombre de segunda persona ({pais}).
- Mencioná el nombre del estudio/organización de forma natural (no forzada).
- Si hay descripción del estudio, hacé una referencia genuina a lo que hacen.
- Si hay ciudad, usala para generar cercanía geográfica o cultural.

ESTRUCTURA:
1. Apertura + presentación: la primera oración es "Soy Leo Díaz, arquitecto, científico de datos y especialista en Machine Learning." — luego conectá brevemente con la realidad del destinatario como arquitecto/estudio, en no más de 2 oraciones.
2. Puente: en 2-3 oraciones, contá cómo Leo descubrió la IA siendo arquitecto él mismo y qué puede hacer por ellos.
3. Propuesta concreta: qué específicamente puede hacer Leo por ellos (mencioná el estudio/institución por nombre).
4. CTA triple: exactamente 3 opciones numeradas, claras y sin presión.
5. Cierre: una oración cálida de cierre, sin firma (se agrega automáticamente).

ASUNTO DEL EMAIL:
- Tiene que ser específico y personal, NO genérico.
- Evitar: "IA en arquitectura", "descubrí cómo ahorrar tiempo", cualquier cosa que suene a newsletter masivo.
- Sí funciona: algo que suene a que Leo los conoce, o que genera curiosidad real.

SECUENCIAS:
- Email 1 (primer contacto): presentación genuina, sin mencionar emails anteriores.
- Email 2 (seguimiento, día 5): retomá brevemente con un dato nuevo o ejemplo concreto. Tono todavía más casual.
- Email 3 (cierre suave, día 10): último intento, dejá la puerta abierta. Sin presión.

ESTRATEGIAS DE CTA:
- "clase_gratis": las 3 opciones ofrecen acceso a una clase grabada gratuita de 30 min sobre IA aplicada a arquitectura.
- "taller_gratis": las 3 opciones proponen una charla/taller gratuito de 45 min para los socios de la institución, con casos reales de IA en estudios de arquitectura.
- "diagnostico": las 3 opciones son variantes de una llamada de diagnóstico gratuita de 20 min para ver qué automatizar.
- "ver_web": las 3 opciones llevan a explorar casos de uso en soyleoai.com o Instagram @soy.leo_ai.

CONTEXTO SOBRE LEO:
{self._service_profile}
"""

        # ---- User prompt -------------------------------------------------
        user_prompt = f"""Generá el email con estos datos:

Destinatario: {empresa}
Tipo: {"institución (colegio/asociación/federación)" if tipo_lead == "institucion" else "estudio o profesional"}
Nombre del contacto: {nombre if nombre else "(sin nombre)"}
Ciudad: {ciudad if ciudad else "(sin datos)"}
País: {pais}
Descripción: {descripcion_breve if descripcion_breve else "(sin datos)"}
Web: {web if web else "(sin datos)"}
Estrategia de CTA: {estrategia_efectiva}
Número de email en la secuencia: {numero_secuencia}

Devolvé ÚNICAMENTE un JSON válido con exactamente tres claves: "asunto", "cuerpo", "cta".
No incluyas ningún texto fuera del JSON."""

        # ---- Llamar al LLM (Groq via call_llm) --------------------------
        raw = await self.call_llm(user_prompt, system=system_prompt, task_type="email")
        email_data = self._parsear_json(raw)

        # Validar longitud del cuerpo; si supera 120 palabras, pedir recorte
        word_count = len(email_data.get("cuerpo", "").split())
        if word_count > 220:
            retry_prompt = (
                f"El cuerpo del email que generaste tiene {word_count} palabras. "
                f"Recortalo a entre 150 y 200 palabras manteniendo el mismo tono cálido y empático. "
                f"Devolvé ÚNICAMENTE el JSON con las claves 'asunto', 'cuerpo', 'cta'.\n\n"
                f"Email original:\n{raw}"
            )
            raw2 = await self.call_llm(retry_prompt, task_type="email")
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
        """Limpia bloques ```json y parsea el JSON de la respuesta del LLM."""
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
    #  reescribir_email                                                    #
    # ------------------------------------------------------------------ #

    async def reescribir_email(self, email_id: int, instruccion: str) -> bool:
        """Reescribe un email existente aplicando la instrucción del usuario."""
        from core.database import get_emails, update_email, DB_PATH
        import aiosqlite

        # Obtener email
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM emails WHERE id = ?", (email_id,)) as cur:
                row = await cur.fetchone()
        if not row:
            await self.log(f"email_id={email_id} no encontrado", "err")
            return False

        email = dict(row)
        lead_id = email["lead_id"]

        # Obtener lead
        from core.database import get_leads
        todos = await get_leads()
        lead = next((l for l in todos if l["id"] == lead_id), {})
        empresa = lead.get("empresa", "")
        pais = lead.get("pais", "AR")
        pronombre = "vos" if pais in _PAISES_VOS else "tú"

        # Separar cuerpo sin firma para reescribir
        cuerpo_original = email["cuerpo"]
        if "\n--\n" in cuerpo_original:
            cuerpo_sin_firma = cuerpo_original.split("\n--\n")[0].rstrip()
        else:
            cuerpo_sin_firma = cuerpo_original

        prompt = f"""Sos Leo Díaz, arquitecto y ML engineer. Tenés este email escrito para {empresa}:

ASUNTO: {email['asunto']}
CUERPO:
{cuerpo_sin_firma}

INSTRUCCIÓN: {instruccion}

Reescribí el email aplicando la instrucción. Mantené el mismo destinatario, contexto y propuesta. Usá "{pronombre}" como pronombre. NO incluyas firma al final.

Respondé SOLO con JSON válido:
{{"asunto": "...", "cuerpo": "..."}}"""

        try:
            raw = await self.call_llm(prompt, task_type="email")
            nuevo = self._parsear_json(raw)
        except Exception as e:
            await self.log(f"error reescribiendo email {email_id}: {e}", "err")
            return False

        nuevo_cuerpo = nuevo["cuerpo"] + _SIGNATURE
        nuevo_asunto = nuevo.get("asunto", email["asunto"])

        await update_email(email_id, nuevo_asunto, nuevo_cuerpo)
        await self.log(f'✓ email {email_id} reescrito — "{nuevo_asunto}"', "ok")

        from core.websocket_manager import ws_manager
        await ws_manager.send_email_update(email_id, nuevo_asunto, nuevo_cuerpo)
        return True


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
