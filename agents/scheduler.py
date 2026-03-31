"""
SchedulerAgent — gestiona el seguimiento automático de emails.

Lógica:
  - Secuencia 1: email inicial (enviado_en conocido)
  - Secuencia 2: seguimiento día 5  → se crea si han pasado 5 días y no existe seq 2
  - Secuencia 3: seguimiento día 10 → se crea si han pasado 10 días y no existe seq 3

Solo actúa sobre leads con estado = "contactado" que tengan al menos un email
con enviado = 1 (el email inicial ya fue enviado).
"""

import asyncio
from datetime import datetime, timedelta, timezone

import aiosqlite

from agents.base_agent import BaseAgent
from core.database import DB_PATH
from core.models import AgentCommand, AgentResult


# Plantillas mínimas para los follow-ups.
# En producción el agente Redactor puede generar cuerpos más elaborados.
_FOLLOWUP_TEMPLATES = {
    2: {
        "asunto": "Seguimiento — ¿pudiste ver mi propuesta?",
        "cuerpo": (
            "Hola {nombre},\n\n"
            "Te escribo para saber si tuviste oportunidad de revisar el email que te envié hace unos días.\n"
            "Quedo a tu disposición para cualquier consulta.\n\n"
            "Saludos,\nLeo Diaz"
        ),
        "estrategia": "seguimiento_dia5",
    },
    3: {
        "asunto": "Último seguimiento — oferta para {empresa}",
        "cuerpo": (
            "Hola {nombre},\n\n"
            "Sé que el tiempo es valioso, así que este será mi último mensaje por ahora.\n"
            "Si en algún momento quieres explorar cómo la IA puede potenciar {empresa}, "
            "no dudes en contactarme.\n\n"
            "Saludos,\nLeo Diaz"
        ),
        "estrategia": "seguimiento_dia10",
    },
}

# Días de espera para cada número de secuencia de follow-up
_FOLLOWUP_DAYS = {2: 5, 3: 10}


class SchedulerAgent(BaseAgent):
    name = "scheduler"
    task_type = "default"

    # ------------------------------------------------------------------
    # Método principal: busca y crea los follow-ups pendientes
    # ------------------------------------------------------------------
    async def check_followups(self) -> list[dict]:
        """
        Consulta la DB para detectar leads que requieren un follow-up
        en el día 5 (secuencia 2) o día 10 (secuencia 3).

        Retorna lista de dicts con info de cada follow-up creado/detectado.
        """
        due: list[dict] = []
        now = datetime.now(timezone.utc)

        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row

            # Leads en estado "contactado" que tienen al menos un email enviado
            async with db.execute(
                """
                SELECT DISTINCT l.id, l.nombre, l.empresa, l.email
                FROM leads l
                JOIN emails e ON e.lead_id = l.id
                WHERE l.estado = 'contactado'
                  AND e.enviado = 1
                  AND e.numero_secuencia = 1
                  AND e.enviado_en IS NOT NULL
                """,
            ) as cursor:
                leads = await cursor.fetchall()

            for lead in leads:
                lead_id = lead["id"]

                # Obtener el enviado_en más temprano del email inicial (seq 1)
                async with db.execute(
                    """
                    SELECT MIN(enviado_en) AS primer_envio
                    FROM emails
                    WHERE lead_id = ? AND numero_secuencia = 1 AND enviado = 1
                    """,
                    (lead_id,),
                ) as cur:
                    row = await cur.fetchone()

                if not row or not row["primer_envio"]:
                    continue

                # Parsear la fecha de primer envío (SQLite guarda como string)
                raw_date = row["primer_envio"]
                try:
                    primer_envio = datetime.fromisoformat(str(raw_date))
                    if primer_envio.tzinfo is None:
                        primer_envio = primer_envio.replace(tzinfo=timezone.utc)
                except ValueError:
                    await self.log(
                        f"Fecha inválida para lead {lead_id}: {raw_date}", "warn"
                    )
                    continue

                # Verificar qué secuencias ya existen para este lead
                async with db.execute(
                    "SELECT numero_secuencia FROM emails WHERE lead_id = ?",
                    (lead_id,),
                ) as cur:
                    existing_seqs = {r["numero_secuencia"] for r in await cur.fetchall()}

                # Evaluar día 5 (seq 2) y día 10 (seq 3)
                for seq_num, days_offset in _FOLLOWUP_DAYS.items():
                    if seq_num in existing_seqs:
                        continue  # Ya existe ese seguimiento

                    target_date = primer_envio + timedelta(days=days_offset)
                    if now >= target_date:
                        email_id = await self._create_followup_email(
                            db,
                            lead_id=lead_id,
                            nombre=lead["nombre"],
                            empresa=lead["empresa"],
                            seq_num=seq_num,
                        )
                        due.append(
                            {
                                "lead_id": lead_id,
                                "nombre": lead["nombre"],
                                "empresa": lead["empresa"],
                                "email": lead["email"],
                                "email_id": email_id,
                                "numero_secuencia": seq_num,
                                "dias_offset": days_offset,
                                "primer_envio": primer_envio.isoformat(),
                            }
                        )
                        await self.log(
                            f"Follow-up día {days_offset} creado para lead {lead_id} "
                            f"({lead['nombre']} / {lead['empresa']}) — email_id={email_id}",
                            "ok",
                        )

        return due

    # ------------------------------------------------------------------
    # Crear el registro de follow-up en la tabla emails (enviado=0)
    # ------------------------------------------------------------------
    async def _create_followup_email(
        self,
        db: aiosqlite.Connection,
        *,
        lead_id: int,
        nombre: str,
        empresa: str,
        seq_num: int,
    ) -> int:
        tmpl = _FOLLOWUP_TEMPLATES[seq_num]
        asunto = tmpl["asunto"].format(nombre=nombre, empresa=empresa)
        cuerpo = tmpl["cuerpo"].format(nombre=nombre, empresa=empresa)
        estrategia = tmpl["estrategia"]

        cursor = await db.execute(
            """
            INSERT INTO emails (lead_id, asunto, cuerpo, estrategia, numero_secuencia, enviado)
            VALUES (?, ?, ?, ?, ?, 0)
            """,
            (lead_id, asunto, cuerpo, estrategia, seq_num),
        )
        await db.commit()
        return cursor.lastrowid

    # ------------------------------------------------------------------
    # Marcar un follow-up existente como pendiente (enviado=0 explícito)
    # ------------------------------------------------------------------
    async def schedule_followup(self, lead_id: int, sequence_number: int) -> dict:
        """
        Crea o restablece un follow-up para un lead específico.
        Útil para reprogramar manualmente un seguimiento.

        Retorna info del email creado.
        """
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row

            # Verificar que el lead existe
            async with db.execute(
                "SELECT id, nombre, empresa FROM leads WHERE id = ?", (lead_id,)
            ) as cur:
                lead = await cur.fetchone()

            if not lead:
                raise ValueError(f"Lead {lead_id} no encontrado")

            if sequence_number not in _FOLLOWUP_TEMPLATES:
                raise ValueError(
                    f"sequence_number debe ser 2 (día 5) o 3 (día 10), recibido: {sequence_number}"
                )

            email_id = await self._create_followup_email(
                db,
                lead_id=lead_id,
                nombre=lead["nombre"],
                empresa=lead["empresa"],
                seq_num=sequence_number,
            )

        days = _FOLLOWUP_DAYS[sequence_number]
        await self.log(
            f"Follow-up día {days} programado manualmente para lead {lead_id} "
            f"— email_id={email_id}",
            "ok",
        )
        return {"email_id": email_id, "lead_id": lead_id, "numero_secuencia": sequence_number}

    # ------------------------------------------------------------------
    # Retorna follow-ups pendientes de envío (enviado=0, seq 2 o 3)
    # ------------------------------------------------------------------
    async def get_pending_followups(self) -> list[dict]:
        """Devuelve todos los emails de seguimiento aún no enviados."""
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                """
                SELECT e.id, e.lead_id, e.asunto, e.estrategia, e.numero_secuencia,
                       l.nombre, l.empresa, l.email
                FROM emails e
                JOIN leads l ON l.id = e.lead_id
                WHERE e.enviado = 0
                  AND e.numero_secuencia IN (2, 3)
                ORDER BY e.id ASC
                """,
            ) as cur:
                rows = await cur.fetchall()
                return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # run() — interfaz estándar de BaseAgent
    # ------------------------------------------------------------------
    async def run(self, command: AgentCommand) -> AgentResult:
        """
        Ejecuta el chequeo de follow-ups y notifica por WebSocket.

        command.text puede ser "check" (por defecto) o "pending".
        """
        await self.set_active()
        try:
            action = command.text.strip().lower() if command.text else "check"

            if action == "pending":
                pending = await self.get_pending_followups()
                await self.ws.broadcast(
                    {
                        "type": "scheduler_pending",
                        "data": pending,
                        "count": len(pending),
                    }
                )
                await self.chat(f"Follow-ups pendientes de envío: {len(pending)}")
                return AgentResult(
                    success=True,
                    intent="scheduler_pending",
                    message=f"{len(pending)} follow-up(s) pendientes de envío",
                    data={"pending": pending},
                )

            # Acción por defecto: check
            due = await self.check_followups()

            if due:
                await self.ws.broadcast(
                    {
                        "type": "scheduler_followups_due",
                        "data": due,
                        "count": len(due),
                    }
                )
                await self.chat(
                    f"Scheduler: {len(due)} follow-up(s) programados. "
                    "Puedes enviarlos desde el panel de emails."
                )
                await self.log(f"Ciclo completado: {len(due)} follow-up(s) nuevos", "ok")
            else:
                await self.log("Ciclo completado: sin follow-ups pendientes", "info")

            return AgentResult(
                success=True,
                intent="scheduler_check",
                message=f"{len(due)} follow-up(s) programados en este ciclo",
                data={"due": due},
            )

        except Exception as exc:
            await self.set_error(str(exc))
            await self.log(f"Error en scheduler: {exc}", "err")
            return AgentResult(success=False, message=str(exc))

        finally:
            await self.set_inactive()
