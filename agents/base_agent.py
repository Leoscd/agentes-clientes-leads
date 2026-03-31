import os
import google.generativeai as genai
from groq import Groq
from core.websocket_manager import ws_manager
from core.state_manager import state_manager, AgentStatus
from core.models import AgentCommand, AgentResult
from dotenv import load_dotenv

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

_groq_client = Groq(api_key=os.getenv("GROQ_API_KEY")) if os.getenv("GROQ_API_KEY") else None

# Modelos Groq disponibles
GROQ_MAIN_MODEL   = "llama-3.3-70b-versatile"   # clasificación, emails, reply handler
GROQ_FAST_MODEL   = "llama-3.1-8b-instant"       # tareas simples, respuestas rápidas
GROQ_SEARCH_MODEL = "compound-beta"              # búsqueda web integrada (Brave Search)

# Límite de tokens por tipo de tarea — evita saturar los 6.000 tokens/min del free tier
MAX_TOKENS = {
    "intent":    200,   # clasificar intención del usuario
    "email":     700,   # generar email (~200 palabras + asunto)
    "enrich":    400,   # extraer datos de página web
    "reply":     150,   # clasificar respuesta recibida
    "search":    800,   # búsqueda con compound-beta (incluye fuentes)
    "default":   500,
}


class BaseAgent:
    name: str = "base"
    model_name: str = GROQ_MAIN_MODEL   # Groq como modelo principal
    task_type: str = "default"          # subclases definen el tipo para controlar tokens

    def __init__(self):
        self.ws    = ws_manager
        self.state = state_manager
        # Gemini como respaldo secundario si Groq también falla
        self._gemini = genai.GenerativeModel("gemini-2.0-flash-lite")

    async def run(self, command: AgentCommand) -> AgentResult:
        raise NotImplementedError

    async def log(self, text: str, level: str = "info"):
        await self.ws.send_log(f"[{self.name}] {text}", level)

    async def chat(self, text: str):
        await self.ws.send_chat(text)

    async def set_active(self):
        self.state.set_agent(self.name, AgentStatus.ACTIVO)
        await self.ws.send_agent_status(self.name, "activo")

    async def set_inactive(self):
        self.state.set_agent(self.name, AgentStatus.INACTIVO)
        await self.ws.send_agent_status(self.name, "inactivo")

    async def set_error(self, detail: str = ""):
        self.state.set_agent(self.name, AgentStatus.ERROR)
        await self.ws.send_agent_status(self.name, "error", detail)

    async def call_llm(self, prompt: str, system: str = None,
                       task_type: str = None, model: str = None) -> str:
        """
        Llama principal al LLM. Usa Groq por defecto.
        - task_type: controla max_tokens ("intent", "email", "enrich", "reply", "search", "default")
        - model: override del modelo (usa GROQ_MAIN_MODEL por defecto)
        Fallback automático a Gemini si Groq falla.
        """
        if _groq_client is None:
            return await self._call_gemini_fallback(prompt, system)

        chosen_model  = model or self.model_name
        max_tok       = MAX_TOKENS.get(task_type or self.task_type, MAX_TOKENS["default"])
        messages      = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        try:
            response = _groq_client.chat.completions.create(
                model=chosen_model,
                messages=messages,
                max_tokens=max_tok,
                temperature=0.3,
            )
            return response.choices[0].message.content

        except Exception as e:
            err_str = str(e)
            if "rate_limit" in err_str.lower() or "429" in err_str:
                await self.log("Groq rate limit — usando Gemini como fallback", "warn")
                return await self._call_gemini_fallback(prompt, system)
            await self.log(f"Error Groq: {e}", "err")
            raise

    async def call_search(self, query: str) -> str:
        """
        Búsqueda web con Groq compound-beta (Brave Search integrado).
        Retorna texto con resultados y fuentes.
        """
        if _groq_client is None:
            raise RuntimeError("GROQ_API_KEY no configurada")

        await self.log(f"Buscando: {query}", "info")
        response = _groq_client.chat.completions.create(
            model=GROQ_SEARCH_MODEL,
            messages=[{"role": "user", "content": query}],
            max_tokens=MAX_TOKENS["search"],
        )
        # compound-beta devuelve las fuentes en execution_steps
        result = response.choices[0].message.content
        steps  = getattr(response, "execution_steps", [])
        if steps:
            sources = [s.get("url", "") for s in steps if s.get("url")]
            if sources:
                result += "\n\nFuentes: " + ", ".join(sources[:5])
        return result

    async def _call_gemini_fallback(self, prompt: str, system: str = None) -> str:
        """Gemini como fallback secundario cuando Groq no está disponible."""
        try:
            full = f"{system}\n\n{prompt}" if system else prompt
            return self._gemini.generate_content(full).text
        except Exception as e:
            await self.log(f"Error Gemini fallback: {e}", "err")
            raise

    # Alias para compatibilidad con código anterior
    async def call_gemini(self, prompt: str, system: str = None) -> str:
        return await self.call_llm(prompt, system)
