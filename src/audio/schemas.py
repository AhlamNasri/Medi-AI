"""Schémas validés pour les comptes rendus."""
from pydantic import BaseModel, ConfigDict, Field, field_validator

class Exam(BaseModel):
    """Résultat d'un examen rapporté."""
    model_config = ConfigDict(extra="forbid")
    nom: str = Field(min_length=1)
    resultat: str | None = None

    @field_validator("nom", "resultat", mode="before")
    @classmethod
    def reject_blank_text(cls, value):
        """Refuse les champs vides en conservant les valeurs absentes."""
        if value is None:
            return value
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Ce champ ne peut pas être vide")
        return value.strip()

class Report(BaseModel):
    """Compte rendu médical structuré."""
    model_config = ConfigDict(extra="forbid")
    motif: str = Field(min_length=1)
    examens: list[Exam]
    suivi: str | None = None

    @field_validator("motif", "suivi", mode="before")
    @classmethod
    def reject_blank_text(cls, value):
        """Refuse les champs vides en conservant les valeurs absentes."""
        if value is None:
            return value
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Ce champ ne peut pas être vide")
        return value.strip()
