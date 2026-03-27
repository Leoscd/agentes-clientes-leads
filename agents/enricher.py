import asyncio
import json
import re
from datetime import datetime, timezone

import aiosqlite
import httpx
from bs4 import BeautifulSoup

from agents.base_agent import BaseAgent
from core.database import DB_PATH, get_leads
from core.models import AgentCommand, AgentResult

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

GEMINI_SYSTEM = """Sos un extractor de datos de contacto para estudios de arquitectura.
Dado el HTML de un sitio web, extraé la siguiente información si está disponible:
- email: dirección de correo electrónico de contacto del estudio
- telefono: número de teléfono (incluir código de país si está presente)
- responsable: nombre del arquitecto o director del estudio (solo si aparece explícitamente como tal)
- ciudad: ciudad donde opera el estudio
- descripcion_breve: en una oración, qué tipo de proyectos hace el estudio

Devolvé ÚNICAMENTE un JSON válido con esas claves. Si un campo no se encuentra, usar null.
No inventes datos. Solo extrae lo que esté en el HTML."""

# Máximo de requests HTTP simultáneas
SEMAPHORE_LIMIT = 5


def _extraer_html_relevante(html: str) -> str:
    """
    Prioriza secciones de contacto, footer y sobre-nosotros antes de truncar.
    Devuelve una cadena de texto de hasta 8000 caracteres.
    """
    try:
        soup = BeautifulSoup(html, "html.parser")

        # Eliminar scripts y estilos que no aportan datos
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        fragmentos: list[str] = []

        # 1. Links mailto — siempre prioritarios
        for a in soup.find_all("a", href=re.compile(r"^mailto:", re.I)):
            fragmentos.append(str(a))

        # 2. Secciones con id/class relacionados a contacto / about / equipo
        palabras_clave = re.compile(
            r"contact|about|equipo|nosotros|team|footer|quienes|quiénes",
            re.I,
        )
        for tag in soup.find_all(True):
            attrs = " ".join(
                str(v) for v in (tag.get("id", ""), tag.get("class", ""))
            )
            if palabras_clave.search(attrs):
                fragmentos.append(tag.get_text(" ", strip=True))

        # 3. Footer
        footer = soup.find("footer")
        if footer:
            fragmentos.append(footer.get_text(" ", strip=True))

        # Juntar fragmentos prioritarios
        texto_prioritario = "\n".join(fragmentos)

        # 4. Resto del body como relleno
        body = soup.get_text(" ", strip=True)

        # Combinar priorizando el contenido relevante
        combinado = texto_prioritario + "\n" + body

        return combinado[:8000]

    except Exception:
        # Si el parser falla, truncar el HTML crudo directamente
        return html[:8000]


def _parsear_json_gemini(respuesta: str) -> dict:
    """Extrae el JSON de la respuesta de Gemini, tolerando markdown fences."""
    texto = respuesta.strip()
    texto = re.sub(r"^```(?:json)?\s*", "", texto)
    texto = re.sub(r"\s*```$", "", texto)
    return json.loads(texto)


class EnricherAgent(BaseAgent):
    name = "enricher"

    # ── Método principal ──────────────────────────────────────────────────────

    async def run(self, command: AgentCommand) -> AgentResult:
        await self.set_active()

        lead_ids: list[int] = command.params.get("lead_ids", [])

        if lead_ids:
            todos = await get_leads()
            leads = [l for l in todos if l["id"] in lead_ids]
            await self.log(f"Enriqueciendo {len(leads)} leads seleccionados...")
        else:
            todos = await get_leads()
            leads = [l for l in todos if l.get("web") and not l.get("email")]
            await self.log(
                f"Encontrados {len(leads)} leads con web y sin email para enriquecer..."
            )

        sin_web = sum(1 for l in todos if not l.get("web")) if not lead_ids else 0
        enriquecidos = 0
        errores = 0

        if not leads:
            await self.log("No hay leads para enriquecer.", "warn")
            await self.set_inactive()
            return AgentResult(
                success=True,
                message="0 leads enriquecidos",
                data={"enriquecidos": 0, "sin_web": sin_web, "errores": 0},
            )

        semaphore = asyncio.Semaphore(SEMAPHORE_LIMIT)

        async def _tarea(lead: dict):
            async with semaphore:
                return await self._enriquecer_lead(lead)

        resultados = await asyncio.gather(*[_tarea(l) for l in leads], return_exceptions=True)

        for resultado in resultados:
            if isinstance(resultado, Exception):
                errores += 1
            elif isinstance(resultado, dict) and resultado.get("_enriquecido"):
                enriquecidos += 1
            elif isinstance(resultado, dict) and resultado.get("_error"):
                errores += 1

        mensaje = f"{enriquecidos} leads enriquecidos"
        await self.log(f"Finalizado: {mensaje} | errores={errores}", "ok")
        await self.set_inactive()

        return AgentResult(
            success=True,
            message=mensaje,
            data={"enriquecidos": enriquecidos, "sin_web": sin_web, "errores": errores},
        )

    # ── Enriquecimiento individual ─────────────────────────────────────────────

    async def _enriquecer_lead(self, lead: dict) -> dict:
        """
        Fetch del sitio web del lead, parseo con Gemini y actualización en DB.
        Nunca sobreescribe campos que ya tienen valor.
        """
        lead_id: int = lead["id"]
        empresa: str = lead.get("empresa", f"id={lead_id}")
        url: str = lead.get("web", "")

        await self.log(f"Procesando: {empresa} — {url}")

        # ── 1. Fetch HTTP ──────────────────────────────────────────────────────
        html = ""
        try:
            async with httpx.AsyncClient(
                headers={"User-Agent": BROWSER_UA},
                follow_redirects=True,
                timeout=15,
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                html = resp.text
        except Exception as exc:
            await self.log(f"No se pudo cargar {url}: {exc}", "warn")
            return {"_error": True, "lead_id": lead_id, "motivo": str(exc)}

        # ── 2. Extraer HTML relevante ──────────────────────────────────────────
        texto_relevante = _extraer_html_relevante(html)

        # ── 3. Llamar a Gemini ────────────────────────────────────────────────
        try:
            respuesta_raw = await self.call_gemini(
                prompt=texto_relevante,
                system=GEMINI_SYSTEM,
            )
            datos_extraidos = _parsear_json_gemini(respuesta_raw)
        except json.JSONDecodeError as exc:
            await self.log(f"JSON inválido de Gemini para {empresa}: {exc}", "err")
            return {"_error": True, "lead_id": lead_id, "motivo": "json_invalido"}
        except Exception as exc:
            await self.log(f"Error Gemini para {empresa}: {exc}", "err")
            return {"_error": True, "lead_id": lead_id, "motivo": str(exc)}

        # ── 4. Determinar campos a actualizar (no sobreescribir valores existentes) ──
        campos_actualizables = ["email", "telefono", "responsable", "ciudad", "descripcion_breve"]
        updates: dict[str, str] = {}

        for campo in campos_actualizables:
            valor_nuevo = datos_extraidos.get(campo)
            valor_existente = lead.get(campo)
            if valor_nuevo and not valor_existente:
                updates[campo] = valor_nuevo

        updates["enriquecido_en"] = datetime.now(timezone.utc).isoformat()

        # ── 5. Persistir en DB ────────────────────────────────────────────────
        try:
            await _actualizar_lead_campos(lead_id, updates)
        except Exception as exc:
            await self.log(f"Error actualizando DB para {empresa}: {exc}", "err")
            return {"_error": True, "lead_id": lead_id, "motivo": str(exc)}

        campos_nuevos = [k for k in updates if k != "enriquecido_en"]
        if campos_nuevos:
            await self.log(f"Enriquecido {empresa}: {', '.join(campos_nuevos)}", "ok")
        else:
            await self.log(f"{empresa}: sin datos nuevos encontrados", "info")

        return {"_enriquecido": True, "lead_id": lead_id, "campos": campos_nuevos}


# ── Helpers de DB ──────────────────────────────────────────────────────────────

async def _actualizar_lead_campos(lead_id: int, campos: dict) -> None:
    """Actualiza dinámicamente los campos indicados para el lead dado."""
    if not campos:
        return

    set_clause = ", ".join(f"{col} = ?" for col in campos)
    valores = list(campos.values()) + [lead_id]

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            f"UPDATE leads SET {set_clause} WHERE id = ?",
            valores,
        )
        await db.commit()


# ──────────────────────────────────────────────────────────────────────────────
# Prueba standalone
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio
    from core.models import AgentCommand

    async def _main():
        agent = EnricherAgent()
        cmd = AgentCommand(text="enriquecer leads", params={})
        result = await agent.run(cmd)
        print(result)

    asyncio.run(_main())
