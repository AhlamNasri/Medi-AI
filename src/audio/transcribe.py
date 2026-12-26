"""Transcription locale faster-whisper, CPU int8."""
import os
import tempfile
from functools import lru_cache
from faster_whisper import WhisperModel

@lru_cache(maxsize=4)
def load_whisper_model(model_name: str = "small", model_class=WhisperModel):
    """Charge et réutilise une instance faster-whisper."""
    return model_class(model_name, device="cpu", compute_type="int8")

def transcribe(data: bytes, model_name: str = "small") -> str:
    """Transcrit un fichier audio puis supprime son fichier temporaire."""
    if not data:
        raise ValueError("Le fichier audio est vide ou illisible. Enregistrez un nouvel audio ou réessayez avec un autre fichier.")
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as temp:
            path = temp.name
            temp.write(data)
        model = load_whisper_model(model_name, WhisperModel)
        segments, _ = model.transcribe(path, language="fr")
        transcript = " ".join(segment.text.strip() for segment in segments).strip()
        if not transcript:
            raise ValueError("Aucune parole exploitable n'a été reconnue. Enregistrez un nouvel audio ou corrigez le texte manuellement.")
        return transcript
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("L'audio est illisible ou ne peut pas être transcrit. Enregistrez un nouvel audio ou réessayez avec un autre fichier.") from exc
    finally:
        if path and os.path.exists(path):
            os.remove(path)
