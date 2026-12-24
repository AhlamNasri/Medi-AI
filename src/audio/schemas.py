"""Schémas validés pour les comptes rendus."""
from pydantic import BaseModel, Field

class Exam(BaseModel):
    """Résultat d'un examen rapporté."""
    nom: str
    resultat: str | None = None

class Report(BaseModel):
    """Compte rendu médical structuré."""
    motif: str = Field(min_length=1)
    examens: list[Exam]
    suivi: str | None = None
