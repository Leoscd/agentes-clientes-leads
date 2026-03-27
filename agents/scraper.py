import asyncio
import re
import httpx
from bs4 import BeautifulSoup
from googlesearch import search

from agents.base_agent import BaseAgent
from core.models import AgentCommand, AgentResult
from core.database import insert_lead, init_db


# ──────────────────────────────────────────────────────────────────────────────
# Configuración por país
# ──────────────────────────────────────────────────────────────────────────────

CIUDADES = {
    "AR": "Buenos Aires",
    "CL": "Santiago",
    "UY": "Montevideo",
    "PY": "Asunción",
    "ES": "Madrid",
}

HASHTAGS = {
    "AR": "#arquitecturaargentina",
    "CL": "#arquitecturachile",
    "UY": "#arquitecturauruguay",
    "PY": "#arquitecturaparaguay",
    "ES": "#arquitecturaespana",
}

# tld y lang para googlesearch-python según el spec del skill
GOOGLE_CONFIG = {
    "AR": {"tld": "com.ar", "lang": "es"},
    "CL": {"tld": "cl",     "lang": "es"},
    "UY": {"tld": "com.uy", "lang": "es"},
    "PY": {"tld": "com.py", "lang": "es"},
    "ES": {"tld": "es",     "lang": "es"},
}

EMAIL_REGEX = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}"
)

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


# ──────────────────────────────────────────────────────────────────────────────
# ScraperAgent
# ──────────────────────────────────────────────────────────────────────────────

class ScraperAgent(BaseAgent):
    name = "scraper"

    # ── Método principal ──────────────────────────────────────────────────────

    async def run(self, command: AgentCommand) -> AgentResult:
        await self.set_active()

        pais = command.params.get("pais", "AR").upper()
        query = command.params.get("query")
        ciudad = CIUDADES.get(pais, pais)

        if not query:
            query = f"estudio de arquitectura {ciudad}"

        pais_nombre = {
            "AR": "Argentina", "CL": "Chile", "UY": "Uruguay",
            "PY": "Paraguay", "ES": "España",
        }.get(pais, pais)

        await self.log(f"● iniciando búsqueda en {pais_nombre}...")

        # Lanzar Google e Instagram en paralelo
        google_leads, instagram_leads = await asyncio.gather(
            self._google_search(query, pais, max_results=15),
            self._instagram_scrape(pais, max_results=10),
        )

        # Combinar y deduplicar por empresa (case-insensitive)
        todos = google_leads + instagram_leads
        seen: set[str] = set()
        leads_unicos: list[dict] = []
        for lead in todos:
            key = lead["empresa"].lower().strip()
            if key and key not in seen:
                seen.add(key)
                leads_unicos.append(lead)

        if not leads_unicos:
            await self.set_inactive()
            return AgentResult(
                success=False,
                message="Sin resultados",
                data={"pais": pais, "total": 0},
            )

        # Asegurar que la DB existe antes de insertar
        await init_db()

        # Guardar en la base de datos
        guardados = 0
        for lead_data in leads_unicos:
            db_payload = {
                "nombre":    lead_data.get("nombre", ""),
                "empresa":   lead_data.get("empresa", ""),
                "email":     lead_data.get("email"),
                "pais":      lead_data.get("pais", pais),
                "fuente":    lead_data.get("fuente", "Google"),
                "estado":    "nuevo",
                "score":     lead_data.get("score", 0.0),
                "web":       lead_data.get("web"),
                "instagram": lead_data.get("instagram"),
                "notas":     None,
            }
            try:
                row_id = await insert_lead(db_payload)
                if row_id:
                    guardados += 1
            except Exception as exc:
                await self.log(f"Error guardando lead '{lead_data.get('empresa')}': {exc}", "err")

        await self.log(f"✓ {guardados} leads guardados en base de datos", "ok")
        await self.set_inactive()

        return AgentResult(
            success=True,
            message=f"{guardados} leads encontrados y guardados",
            data={
                "pais": pais,
                "total": guardados,
                "google": len(google_leads),
                "instagram": len(instagram_leads),
            },
        )

    # ── Google Search ─────────────────────────────────────────────────────────

    async def _google_search(self, query: str, pais: str, max_results: int = 15) -> list:
        ciudad = CIUDADES.get(pais, "")
        config = GOOGLE_CONFIG.get(pais, {"tld": "com", "lang": "es"})
        full_query = f'"{query}" {ciudad} arquitectura contacto'

        await self.log(f'● Google: buscando "{query}"')

        urls: list[str] = []
        try:
            # googlesearch.search es síncrono — correrlo en un executor
            loop = asyncio.get_event_loop()
            raw_urls = await loop.run_in_executor(
                None,
                lambda: list(
                    search(
                        full_query,
                        num_results=max_results,
                        lang=config["lang"],
                    )
                ),
            )
            # Filtrar URLs con dominio válido
            for u in raw_urls:
                if u and u.startswith("http") and "." in u:
                    urls.append(u)
        except Exception as exc:
            await self.log(f"Error en googlesearch: {exc}", "err")
            return []

        leads: list[dict] = []
        seen_domains: set[str] = set()

        async with httpx.AsyncClient(
            headers={"User-Agent": BROWSER_UA},
            follow_redirects=True,
            timeout=10,
        ) as client:
            for url in urls:
                # Deduplicar por dominio
                try:
                    from urllib.parse import urlparse
                    domain = urlparse(url).netloc.lower().lstrip("www.")
                except Exception:
                    domain = url

                if domain in seen_domains:
                    continue
                seen_domains.add(domain)

                try:
                    resp = await client.get(url)
                    resp.raise_for_status()
                    html = resp.text
                except Exception as exc:
                    await self.log(f"Error GET {url}: {exc}", "warn")
                    await asyncio.sleep(2)
                    continue

                soup = BeautifulSoup(html, "html.parser")

                # Extraer título de página
                titulo = ""
                tag_title = soup.find("title")
                if tag_title and tag_title.string:
                    titulo = tag_title.string.strip()

                # Nombre de empresa desde el título (primera parte antes de | o —)
                empresa = re.split(r"[|\-–—]", titulo)[0].strip() if titulo else domain

                # Emails vía regex sobre el texto completo
                emails_encontrados = EMAIL_REGEX.findall(html)
                email_limpio = emails_encontrados[0] if emails_encontrados else None

                lead = {
                    "nombre":    empresa,
                    "empresa":   empresa,
                    "email":     email_limpio,
                    "pais":      pais,
                    "fuente":    "Google",
                    "score":     0.0,
                    "web":       url,
                    "instagram": None,
                }
                leads.append(lead)
                await self.log(f"✓ {empresa} — {url}", "ok")

                # Rate limit
                await asyncio.sleep(2)

        return leads

    # ── Instagram Scrape ──────────────────────────────────────────────────────

    async def _instagram_scrape(self, pais: str, max_results: int = 10) -> list:
        hashtag_raw = HASHTAGS.get(pais, "#arquitectura")
        hashtag = hashtag_raw.lstrip("#")

        await self.log(f"● Instagram: buscando {hashtag_raw}")

        url = f"https://www.instagram.com/explore/tags/{hashtag}/"
        headers = {
            "User-Agent": BROWSER_UA,
            "Accept-Language": "es-ES,es;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }

        try:
            async with httpx.AsyncClient(
                headers=headers,
                follow_redirects=True,
                timeout=15,
            ) as client:
                resp = await client.get(url)
                resp.raise_for_status()
                html = resp.text
        except Exception as exc:
            await self.log(f"Instagram bloqueado o sin respuesta: {exc}", "warn")
            return []

        leads: list[dict] = []

        try:
            soup = BeautifulSoup(html, "html.parser")
            texto_completo = soup.get_text(" ", strip=True)

            # Buscar handles de Instagram (@nombre) en el HTML
            handles_encontrados = re.findall(r'@([\w.]{3,30})', texto_completo)

            # También buscar en atributos href de <a> apuntando a perfiles
            for a_tag in soup.find_all("a", href=True):
                href = a_tag["href"]
                match = re.match(r'^/([\w.]{3,30})/?$', href)
                if match:
                    handles_encontrados.append(match.group(1))

            # Filtrar handles que parezcan relacionados a arquitectura / estudio
            palabras_clave = {"estudio", "arquitectura", "arquitecto", "arq", "studio", "diseno", "diseño"}
            handles_filtrados: list[str] = []
            seen_handles: set[str] = set()

            for handle in handles_encontrados:
                h_lower = handle.lower()
                if h_lower in seen_handles:
                    continue
                if any(kw in h_lower for kw in palabras_clave):
                    seen_handles.add(h_lower)
                    handles_filtrados.append(handle)
                if len(handles_filtrados) >= max_results:
                    break

            for handle in handles_filtrados:
                lead = {
                    "nombre":    "",
                    "empresa":   handle,
                    "email":     None,
                    "pais":      pais,
                    "fuente":    "Instagram",
                    "score":     0.0,
                    "web":       None,
                    "instagram": handle,
                }
                leads.append(lead)
                await self.log(f"✓ @{handle} — Instagram", "ok")
                await asyncio.sleep(3)  # Rate limit

        except Exception as exc:
            await self.log(f"Error parseando Instagram: {exc}", "warn")
            return []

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
