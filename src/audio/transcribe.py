"""Transcription locale faster-whisper, CPU int8."""
import os
import tempfile
from functools import lru_cache
from time import perf_counter
from faster_whisper import WhisperModel
from src.config import WHISPER_MODEL
from src.obs.tracing import log_event, request_trace


@lru_cache(maxsize=2)
def _get_model(model_name: str) -> WhisperModel:
    """Charge chaque modèle Whisper au plus une fois par processus."""
    return WhisperModel(model_name, device="cpu", compute_type="int8")


def transcribe(data: bytes, model_name: str | None = None) -> str:
    """Transcrit un fichier audio puis supprime son fichier temporaire."""
    if not data:
        raise ValueError("Le fichier audio est vide. Enregistrez ou importez un audio valide.")
    path = None
    started = perf_counter()
    try:
        with request_trace("audio-transcription"):
            with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as temp:
                path = temp.name
                temp.write(data)
            model = _get_model(model_name or WHISPER_MODEL)
            segments, _ = model.transcribe(path, language="fr")
            text = " ".join(segment.text.strip() for segment in segments).strip()
            if not text:
                raise ValueError("Aucune parole exploitable n'a été détectée dans cet audio.")
            log_event("whisper_transcription", True, (perf_counter() - started) * 1000, audio_bytes=len(data), output_chars=len(text))
            return text
    except ValueError:
        log_event("whisper_transcription", False, (perf_counter() - started) * 1000, audio_bytes=len(data))
        raise
    except Exception as exc:
        log_event("whisper_transcription", False, (perf_counter() - started) * 1000, audio_bytes=len(data))
        raise ValueError(
            "L'audio n'a pas pu être décodé. Essayez un fichier WAV, MP3, M4A ou WEBM lisible."
        ) from exc
    finally:
        if path and os.path.exists(path):
            os.remove(path)
