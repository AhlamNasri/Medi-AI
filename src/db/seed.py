"""Données fictives de démonstration, créées de façon relançable."""
from datetime import datetime, timedelta
from src.db.database import connect, initialize
from src.security.auth import create_user

def seed() -> None:
    """Initialise comptes, créneaux et dossiers de démonstration."""
    initialize()
    with connect() as db:
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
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
            db.execute("INSERT INTO medical_records(patient_id,doctor_id,date,content) VALUES(?,?,?,?)", (patient["id"],doctors[index % len(doctors)]["id"],datetime.now().date().isoformat(),"Dossier fictif de démonstration. Consultation de suivi enregistrée."))

if __name__ == "__main__":
    seed()
