"""Transcription locale faster-whisper, CPU int8."""
import os
import re
import tempfile
import unicodedata
from functools import lru_cache
from time import perf_counter

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio
from src.config import WHISPER_MODEL
from src.obs.tracing import log_event, request_trace

VAD_PARAMETERS = {
    "threshold": 0.5,
    "min_speech_duration_ms": 250,
    "min_silence_duration_ms": 500,
    "speech_pad_ms": 200,
}
NO_SPEECH_MESSAGE = "Aucune parole exploitable n'a été détectée dans cet audio. Vérifiez le volume ou enregistrez à nouveau."
KNOWN_HALLUCINATION_PHRASES = (
    "sous titres realises par la communaute d amara org",
    "merci d avoir regarde la video",
)


@lru_cache(maxsize=2)
def _get_model(model_name: str) -> WhisperModel:
    """Charge chaque modèle Whisper au plus une fois par processus."""
    return WhisperModel(model_name, device="cpu", compute_type="int8")


def _is_digital_silence(audio: np.ndarray) -> bool:
    """Repère uniquement le silence numérique, sans rejeter une voix faible."""
    if audio.size == 0 or not np.isfinite(audio).all():
        return True
    return float(np.max(np.abs(audio))) <= 1e-5


def _is_unreliable_segment(segment) -> bool:
    """Écarte un segment seulement quand plusieurs signaux sont défavorables."""
    no_speech = getattr(segment, "no_speech_prob", None)
    log_probability = getattr(segment, "avg_logprob", None)
    compression_ratio = getattr(segment, "compression_ratio", None)
    if no_speech is not None and log_probability is not None:
        if no_speech >= 0.8 and log_probability <= -1.0:
            return True
    return (
        compression_ratio is not None
        and log_probability is not None
        and compression_ratio > 2.4
        and log_probability <= -1.0
    )


def _contains_known_hallucination(text: str) -> bool:
    """Repère des phrases de sous-titres fréquemment inventées par Whisper."""
    normalized = unicodedata.normalize("NFKD", text.casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized).strip()
    return any(phrase in normalized for phrase in KNOWN_HALLUCINATION_PHRASES)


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
            try:
                decoded_audio = decode_audio(path, sampling_rate=16000)
            except Exception as exc:
                raise ValueError(
                    "L'audio n'a pas pu être décodé. Essayez un fichier WAV, MP3, M4A ou WEBM lisible."
                ) from exc
            if _is_digital_silence(decoded_audio):
                raise ValueError(NO_SPEECH_MESSAGE)
            model = _get_model(model_name or WHISPER_MODEL)
            segments, _ = model.transcribe(
                path,
                language="fr",
                vad_filter=True,
                vad_parameters=VAD_PARAMETERS,
                condition_on_previous_text=False,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
                no_speech_threshold=0.6,
                word_timestamps=True,
                hallucination_silence_threshold=1.5,
            )
            all_segments = list(segments)
            unreliable_segments = [
                segment for segment in all_segments if _is_unreliable_segment(segment)
            ]
            if unreliable_segments:
                raise ValueError(
                    "Certains passages de l'audio sont incertains. Réécoutez l'enregistrement, "
                    "puis corrigez la transcription ou saisissez-la manuellement."
                )
            accepted_segments = [segment for segment in all_segments if segment.text.strip()]
            text = " ".join(segment.text.strip() for segment in accepted_segments).strip()
            if not text:
                raise ValueError(NO_SPEECH_MESSAGE)
            if _contains_known_hallucination(text):
                raise ValueError(
                    "Whisper a renvoyé une phrase de sous-titres souvent hallucinée. "
                    "Ne l'enregistrez pas : réécoutez l'audio et corrigez ou saisissez le texte manuellement."
                )
            log_event(
                "whisper_transcription",
                True,
                (perf_counter() - started) * 1000,
                audio_bytes=len(data),
                output_chars=len(text),
                segments_total=len(all_segments),
            )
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
