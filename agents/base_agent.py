import os
import google.generativeai as genai
from core.websocket_manager import ws_manager
from core.state_manager import state_manager, AgentStatus
from core.models import AgentCommand, AgentResult
from dotenv import load_dotenv

load_dotenv()
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))


class BaseAgent:
    name: str = "base"
    model_name: str = "gemini-2.0-flash-exp"

    def __init__(self):
        self.ws = ws_manager
        self.state = state_manager
        self.model = genai.GenerativeModel(self.model_name)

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

    async def call_gemini(self, prompt: str, system: str = None) -> str:
        try:
            if system:
                full_prompt = f"{system}\n\n{prompt}"
            else:
                full_prompt = prompt
            response = self.model.generate_content(full_prompt)
            return response.text
        except Exception as e:
            await self.log(f"Error Gemini: {e}", "err")
            raise
