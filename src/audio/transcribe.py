"""Transcription locale faster-whisper, CPU int8."""
import os
import tempfile
from faster_whisper import WhisperModel

def transcribe(data: bytes, model_name: str = "small") -> str:
    """Transcrit un fichier audio puis supprime son fichier temporaire."""
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as temp:
            path = temp.name
            temp.write(data)
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        segments, _ = model.transcribe(path, language="fr")
        return " ".join(segment.text.strip() for segment in segments).strip()
    finally:
        if path and os.path.exists(path):
            os.remove(path)
