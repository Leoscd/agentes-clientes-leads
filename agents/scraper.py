"""
scraper.py
Busca estudios de arquitectura usando Groq compound-beta (Brave Search integrado).
Reemplaza la dependencia de googlesearch-python + BeautifulSoup.
"""

import re
import json

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.database import insert_lead, init_db


# ──────────────────────────────────────────────────────────────────────────────
# Configuración por país
# ──────────────────────────────────────────────────────────────────────────────

PAIS_NOMBRE = {
    "AR": "Argentina",
    "CL": "Chile",
    "UY": "Uruguay",
    "PY": "Paraguay",
    "ES": "España",
}

CIUDADES = {
    "AR": "Buenos Aires",
    "CL": "Santiago",
    "UY": "Montevideo",
    "PY": "Asunción",
    "ES": "Madrid",
}

EMAIL_REGEX = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
)

# Queries de búsqueda por tipo de objetivo
QUERIES_POR_TIPO = {
    "estudio": [
        "estudios de arquitectura {ciudad} {pais} email contacto sitio web",
        "arquitectos {ciudad} {pais} contacto email estudio profesional",
    ],
    "colegio": [
        "colegio de arquitectos {pais} email contacto sede",
        "consejo profesional arquitectos {pais} email contacto",
    ],
    "asociacion": [
        "asociacion arquitectos {pais} email contacto",
        "federacion arquitectos {pais} email gremio contacto",
    ],
    "universidad": [
        "facultad arquitectura {pais} email contacto departamento",
        "universidad carrera arquitectura {ciudad} {pais} email",
    ],
}


# ──────────────────────────────────────────────────────────────────────────────
# ScraperAgent
# ──────────────────────────────────────────────────────────────────────────────

class ScraperAgent(BaseAgent):
    name = "scraper"
    task_type = "search"   # activa el budget de 800 tokens en call_search

    # ── Método principal ──────────────────────────────────────────────────────

    async def run(self, command: AgentCommand) -> AgentResult:
        await self.set_active()

        pais = command.params.get("pais", "AR").upper()
        tipo = command.params.get("tipo", "estudio")
        ciudad = CIUDADES.get(pais, pais)
        nombre_pais = PAIS_NOMBRE.get(pais, pais)

        await self.log(f"Iniciando búsqueda de {tipo}s en {nombre_pais} ({ciudad})...")

        # Construir queries según el tipo de objetivo
        queries = QUERIES_POR_TIPO.get(tipo, QUERIES_POR_TIPO["estudio"])
        queries = [q.format(ciudad=ciudad, pais=nombre_pais) for q in queries]

        todos_los_leads: list[dict] = []

        for query in queries:
            leads = await self._search_and_parse(query, pais)
            todos_los_leads.extend(leads)

        # Deduplicar por empresa (case-insensitive)
        seen: set[str] = set()
        leads_unicos: list[dict] = []
        for lead in todos_los_leads:
            key = lead["empresa"].lower().strip()
            if key and key not in seen:
                seen.add(key)
                leads_unicos.append(lead)

        if not leads_unicos:
            await self.set_inactive()
            return AgentResult(
                success=False,
                message="Sin resultados para el país solicitado",
                data={"pais": pais, "total": 0},
            )

        # Asegurar que la DB existe antes de insertar
        await init_db()

        guardados = 0
        for lead_data in leads_unicos:
            db_payload = {
                "nombre":    lead_data.get("nombre", ""),
                "empresa":   lead_data.get("empresa", ""),
                "email":     lead_data.get("email"),
                "pais":      lead_data.get("pais", pais),
                "fuente":    "compound-beta",
                "estado":    "nuevo",
                "score":     0.0,
                "web":       lead_data.get("web"),
                "instagram": None,
                "notas":     None,
            }
            try:
                row_id = await insert_lead(db_payload)
                if row_id:
                    guardados += 1
            except Exception as exc:
                await self.log(
                    f"Error guardando lead '{lead_data.get('empresa')}': {exc}", "err"
                )

        await self.log(f"{guardados} leads guardados en base de datos", "ok")
        await self.set_inactive()

        return AgentResult(
            success=True,
            message=f"{guardados} leads encontrados y guardados en {nombre_pais}",
            data={
                "pais": pais,
                "total": guardados,
                "encontrados": len(leads_unicos),
            },
        )

    # ── Búsqueda + parseo ─────────────────────────────────────────────────────

    async def _search_and_parse(self, query: str, pais: str) -> list[dict]:
        """
        Llama a compound-beta con la query y luego pide al LLM que extraiga
        los leads como JSON estructurado.
        """
        # 1. Búsqueda web via compound-beta (Brave Search integrado)
        try:
            raw_text = await self.call_search(query)
        except Exception as exc:
            await self.log(f"Error en call_search: {exc}", "err")
            return []

        if not raw_text or len(raw_text.strip()) < 20:
            await self.log("Respuesta vacía de compound-beta", "warn")
            return []

        # 2. Pedirle al LLM que extraiga los leads como JSON
        parse_prompt = f"""Del siguiente texto con resultados de búsqueda sobre estudios de arquitectura,
extraé todos los estudios o profesionales que puedas identificar.

TEXTO:
{raw_text}

Respondé ÚNICAMENTE con un array JSON válido. Cada elemento debe tener estos campos:
- nombre: nombre del profesional o contacto (string, puede ser vacío "")
- empresa: nombre del estudio o empresa (string, requerido)
- email: email de contacto si aparece (string o null)
- web: URL del sitio web si aparece (string o null)
- pais: código de país "{pais}" (siempre este valor)

Ejemplo de formato:
[
  {{"nombre": "Juan Pérez", "empresa": "Estudio Pérez Arquitectos", "email": "info@estudio.com", "web": "https://estudio.com", "pais": "{pais}"}},
  {{"nombre": "", "empresa": "ARQ Studio", "email": null, "web": "https://arqstudio.com.ar", "pais": "{pais}"}}
]

Si no encontrás ningún estudio, respondé con [].
NO incluyas texto antes ni después del JSON."""

        try:
            raw_json = await self.call_llm(parse_prompt, task_type="enrich")
        except Exception as exc:
            await self.log(f"Error al parsear resultados con LLM: {exc}", "err")
            return self._fallback_email_extract(raw_text, pais)

        # Limpiar bloques ```json si los hay
        raw_json = raw_json.strip()
        raw_json = re.sub(r"^```json\s*\n?", "", raw_json)
        raw_json = re.sub(r"\n?```\s*$", "", raw_json)

        # Extraer el array JSON del texto (por si viene con texto extra)
        match = re.search(r"\[.*\]", raw_json, re.DOTALL)
        if match:
            raw_json = match.group(0)

        try:
            leads = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            await self.log(f"JSON inválido del LLM: {exc} — usando fallback regex", "warn")
            return self._fallback_email_extract(raw_text, pais)

        if not isinstance(leads, list):
            await self.log("El LLM no devolvió una lista — usando fallback regex", "warn")
            return self._fallback_email_extract(raw_text, pais)

        # Validar y limpiar cada lead
        resultado: list[dict] = []
        for item in leads:
            if not isinstance(item, dict):
                continue
            empresa = (item.get("empresa") or "").strip()
            if not empresa:
                continue
            resultado.append({
                "nombre":  (item.get("nombre") or "").strip(),
                "empresa": empresa,
                "email":   item.get("email") or None,
                "web":     item.get("web") or None,
                "pais":    pais,
            })
            await self.log(f"Lead extraído: {empresa}", "ok")

        return resultado

    # ── Fallback: extraer emails via regex si el JSON falla ──────────────────

    def _fallback_email_extract(self, text: str, pais: str) -> list[dict]:
        """
        Extrae emails del texto crudo usando regex como último recurso.
        Devuelve un lead genérico por cada email único encontrado.
        """
        emails = list(dict.fromkeys(EMAIL_REGEX.findall(text)))
        leads = []
        for email in emails[:10]:
            domain = email.split("@")[-1]
            empresa = domain.split(".")[0].capitalize()
            leads.append({
                "nombre":  "",
                "empresa": empresa,
                "email":   email,
                "web":     None,
                "pais":    pais,
            })
        return leads


# ──────────────────────────────────────────────────────────────────────────────
# Prueba desde consola
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import asyncio
    from core.models import AgentCommand

    cmd = AgentCommand(text="buscar leads", params={"pais": "AR"})
    agent = ScraperAgent()
    result = asyncio.run(agent.run(cmd))
    print(result)
