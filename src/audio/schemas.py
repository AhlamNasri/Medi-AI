"""Schémas validés pour les comptes rendus."""
from pydantic import BaseModel, ConfigDict, Field

class Exam(BaseModel):
    """Résultat d'un examen rapporté."""
    model_config = ConfigDict(extra="forbid")
    nom: str
    resultat: str | None = None

class Report(BaseModel):
    """Compte rendu médical structuré."""
    model_config = ConfigDict(extra="forbid")
    motif: str = Field(min_length=1)
    examens: list[Exam]
    suivi: str | None = None
