"""Point d'entrée unique des appels au modèle de langage."""
from datetime import date
from pathlib import Path
import ollama
from src.config import LLM_MODEL, LLM_TEMPERATURE

PROMPT_PATH = Path(__file__).parent / "prompts" / "system_v1.md"

class LLMClient:
    """Client Ollama synchrone avec prompt versionné."""
    def __init__(self, model: str = LLM_MODEL, temperature: float = LLM_TEMPERATURE):
        self.model = model
        self.temperature = temperature
        self.system = PROMPT_PATH.read_text(encoding="utf-8").format(today=date.today().isoformat())
        self.client = ollama.Client()

    def chat(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        """Exécute un échange avec ou sans schémas d'outils."""
        response = self.client.chat(model=self.model, messages=[{"role":"system","content":self.system}, *messages], tools=tools or [], options={"temperature":self.temperature})
        return response.model_dump()

    def stream(self, messages: list[dict]):
        """Diffuse les fragments de réponse au fur et à mesure."""
        for response in self.client.chat(model=self.model, messages=[{"role":"system","content":self.system}, *messages], stream=True, options={"temperature":self.temperature}):
            text = response.message.content
            if text:
                yield text
