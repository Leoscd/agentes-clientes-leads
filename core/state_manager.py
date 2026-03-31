from enum import Enum
from typing import Dict, Any


class FlowState(str, Enum):
    IDLE = "idle"
    BUSCANDO = "buscando"
    LEADS_LISTOS = "leads_listos"
    GENERANDO = "generando"
    EMAILS_LISTOS = "emails_listos"
    ENVIANDO = "enviando"
    DONE = "done"


class AgentStatus(str, Enum):
    INACTIVO = "inactivo"
    ACTIVO = "activo"
    ERROR = "error"


class StateManager:
    def __init__(self):
        self.flow: FlowState = FlowState.IDLE
        self.agents: Dict[str, AgentStatus] = {
            "scraper": AgentStatus.INACTIVO,
            "enricher": AgentStatus.INACTIVO,
            "redactor": AgentStatus.INACTIVO,
            "sender": AgentStatus.INACTIVO,
            "reply_handler": AgentStatus.INACTIVO,
            "scheduler": AgentStatus.INACTIVO,
        }
        self.context: Dict[str, Any] = {}

    def set_flow(self, state: FlowState):
        self.flow = state

    def set_agent(self, agent: str, status: AgentStatus):
        self.agents[agent] = status

    def set_context(self, key: str, value: Any):
        self.context[key] = value

    def get_context(self, key: str, default=None):
        return self.context.get(key, default)

    def reset(self):
        self.flow = FlowState.IDLE
        for agent in self.agents:
            self.agents[agent] = AgentStatus.INACTIVO
        self.context = {}


state_manager = StateManager()
