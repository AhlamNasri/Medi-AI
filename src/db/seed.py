"""Données fictives de démonstration, créées de façon relançable."""
from datetime import datetime, timedelta
from src.db.database import connect, initialize
from src.security.auth import create_user

def _patient_one_demo_notes() -> list[tuple[str, int, str]]:
    """Construit un historique de consultation explicitement fictif."""
    today = datetime.now().date()
    return [
        (
            (today - timedelta(days=45)).isoformat(), 1,
            "Note fictive de démonstration — Consultation de suivi. Motif : épisodes brefs de palpitations rapportés depuis deux semaines, sans douleur thoracique ni malaise rapporté. Tension artérielle mesurée à 128/78 mmHg ; pouls régulier à 76/min. Aucun diagnostic n'est posé dans cette note.",
        ),
        (
            (today - timedelta(days=14)).isoformat(), 2,
            "Note fictive de démonstration — Compte rendu d'examen consulté : ECG de repos décrit comme normal. Le patient indique que les épisodes de palpitations sont moins fréquents. Résultat à interpréter par le médecin dans le contexte clinique.",
        ),
        (
            (today - timedelta(days=3)).isoformat(), 1,
            "Note fictive de démonstration — Consultation de suivi : aucune nouvelle palpitation rapportée depuis le dernier contrôle. Relecture du compte rendu d'ECG. Un avis cardiologique est demandé ; le rendez-vous sera fixé selon les disponibilités.",
        ),
    ]

def _upgrade_patient_one_demo_record(db) -> None:
    """Remplace seulement l'ancienne note de démonstration intacte."""
    patient = db.execute(
        "SELECT p.id FROM patients p JOIN users u ON u.id=p.user_id WHERE u.username=?",
        ("patient1",),
    ).fetchone()
    if patient is None:
        return
    rows = db.execute(
        "SELECT id,content FROM medical_records WHERE patient_id=? ORDER BY date",
        (patient["id"],),
    ).fetchall()
    old_content = "Dossier fictif de démonstration. Consultation de suivi enregistrée."
    old_follow_up = (
        "Note fictive de démonstration — Consultation de suivi : aucune nouvelle palpitation rapportée depuis le dernier contrôle. "
        "Relecture du compte rendu d'ECG. Un suivi cardiologique est prévu dans trois semaines."
    )
    if len(rows) == 3:
        legacy_follow_up = next((row for row in rows if row["content"] == old_follow_up), None)
        if legacy_follow_up is not None:
            db.execute(
                "UPDATE medical_records SET content=? WHERE id=?",
                (_patient_one_demo_notes()[2][2], legacy_follow_up["id"]),
            )
        return
    if len(rows) != 1 or rows[0]["content"] != old_content:
        return
    demo_notes = _patient_one_demo_notes()
    doctors = db.execute("SELECT id FROM doctors ORDER BY id").fetchall()
    if len(doctors) < 2:
        return
    for index, (record_date, doctor_index, content) in enumerate(demo_notes):
        if index == 0:
            db.execute(
                "UPDATE medical_records SET doctor_id=?,date=?,content=? WHERE id=?",
                (doctors[doctor_index - 1]["id"], record_date, content, rows[0]["id"]),
            )
        else:
            db.execute(
                "INSERT INTO medical_records(patient_id,doctor_id,date,content) VALUES(?,?,?,?)",
                (patient["id"], doctors[doctor_index - 1]["id"], record_date, content),
            )

def seed() -> None:
    """Initialise comptes, créneaux et dossiers de démonstration."""
    initialize()
    with connect() as db:
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            _upgrade_patient_one_demo_record(db)
            return
        for username, role, name in [("patient1","patient","Amine Exemple"),("patient2","patient","Sara Exemple"),("patient3","patient","Youssef Exemple"),("patient4","patient","Lina Exemple"),("patient5","patient","Nora Exemple"),("secretaire","secretaire","Salma Démo"),("medecin1","medecin","Dr Karim Démo"),("medecin2","medecin","Dr Leila Démo")]:
            uid = create_user(db, username, "demo123", role)
            if role == "patient":
                db.execute("INSERT INTO patients(user_id,full_name,phone,birth_date) VALUES(?,?,?,?)", (uid,name,"0600000000","1990-01-01"))
            elif role == "medecin":
                db.execute("INSERT INTO doctors(user_id,full_name,specialty) VALUES(?,?,?)", (uid,name,"médecine générale" if username.endswith("1") else "cardiologie"))
        doctors = db.execute("SELECT id FROM doctors").fetchall()
        start = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(days=1)
        for day in range(30):
            for doctor in doctors:
                for hour in (9, 10, 11, 14, 15, 16):
                    dt = (start + timedelta(days=day)).replace(hour=hour)
                    db.execute("INSERT OR IGNORE INTO slots(doctor_id,start_at) VALUES(?,?)", (doctor[0],dt.isoformat(timespec="minutes")))
        patients = db.execute("SELECT id FROM patients ORDER BY id").fetchall()
        available = db.execute("SELECT id,doctor_id,start_at FROM slots WHERE is_booked=0 ORDER BY start_at LIMIT 3").fetchall()
        for patient, slot in zip(patients[:3], available):
            db.execute("INSERT INTO appointments(slot_id,patient_id,status,reason,created_at) VALUES(?,?,'active',?,?)", (slot["id"],patient["id"],"consultation de suivi",datetime.now().isoformat(timespec="seconds")))
            db.execute("UPDATE slots SET is_booked=1 WHERE id=?", (slot["id"],))
        doctors = db.execute("SELECT id FROM doctors ORDER BY id").fetchall()
        for index, patient in enumerate(patients):
            if index == 0:
                for record_date, doctor_index, content in _patient_one_demo_notes():
                    db.execute(
                        "INSERT INTO medical_records(patient_id,doctor_id,date,content) VALUES(?,?,?,?)",
                        (patient["id"], doctors[doctor_index - 1]["id"], record_date, content),
                    )
            else:
                content = (
                    "Note fictive de démonstration — Consultation de suivi : motif et prochaines étapes discutés avec le médecin. "
                    "Aucun diagnostic ni traitement n'est renseigné dans cette note."
                )
                db.execute(
                    "INSERT INTO medical_records(patient_id,doctor_id,date,content) VALUES(?,?,?,?)",
                    (patient["id"], doctors[index % len(doctors)]["id"], datetime.now().date().isoformat(), content),
                )

if __name__ == "__main__":
    seed()
