"""Interface Streamlit de Medi AI."""
import streamlit as st
from src.db.seed import seed
from src.security.auth import authenticate
from src.agent.loop import run_agent
from src.tools.appointments import execute_change
from src.security.sessions import create_session, get_session, revoke_session

def french_date(value):
    """Formate une date ISO en français sans dépendre de la locale système."""
    from datetime import datetime

    parsed = datetime.fromisoformat(value)
    weekdays = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    months = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    return f"{weekdays[parsed.weekday()]} {parsed.day} {months[parsed.month - 1]} {parsed.year}"

seed()
st.set_page_config(page_title="Medi AI | Clinique Al Amal", page_icon="🩺", layout="wide")
st.markdown("""
<style>
    [data-testid="stMainBlockContainer"] { max-width: 1500px; padding-top: 2rem; }
    .banner { padding: 1.5rem 1.7rem; margin-bottom: 1.2rem; border-radius: 6px 6px 28px 6px;
              background: #0b4f4a; border-left: 8px solid #e0a526; }
    .banner h1 { color: #fff; margin: 0; padding: 0; font-size: 2rem; }
    .banner p { color: #d9ece8; margin: .3rem 0 0; }
    [data-testid="stChatMessage"] { border: 1px solid rgba(11,79,74,.22); border-radius: 14px; padding: .8rem 1rem; }
    [data-testid="stSidebar"] { border-right: 4px solid #0b4f4a; }
    [data-testid="stSidebar"] button { justify-content: flex-start; text-align: left; border-radius: 8px; }
    button:hover { border-color: #0b4f4a !important; }
</style>
""", unsafe_allow_html=True)
st.markdown('<div class="banner"><h1>Medi AI</h1><p>Clinique Al Amal, votre assistant pour les rendez-vous et les informations.</p></div>', unsafe_allow_html=True)
session_token = st.query_params.get("session", "")
if "user" not in st.session_state and session_token:
    restored_user = get_session(session_token)
    if restored_user:
        st.session_state.user = restored_user
    else:
        del st.query_params["session"]
if "user" not in st.session_state:
    _, login_col, _ = st.columns([0.7, 1.5, 0.7])
    with login_col:
        st.subheader("Connexion")
        with st.form("login"):
            username = st.text_input("Identifiant", placeholder="Votre identifiant")
            password = st.text_input("Mot de passe", type="password", placeholder="Votre mot de passe")
            if st.form_submit_button("Se connecter", use_container_width=True):
                user = authenticate(username, password)
                if user:
                    session_token = create_session(int(user["id"]))
                    st.query_params["session"] = session_token
                    st.session_state.user = user
                    st.rerun()
                st.error("Identifiant ou mot de passe incorrect.")
else:
    user = st.session_state.user
    role_labels = {"patient": "Patient", "secretaire": "Secrétaire", "medecin": "Médecin"}
    examples = {
        "patient": ["Quel est le prix de la consultation de cardiologie ?", "Quels créneaux sont disponibles en cardiologie ?","Quels créneaux sont disponibles en médecine générale ?", "Montre mes rendez-vous", "Comment se préparer à un ECG ?"],
        "secretaire": ["Montre les rendez-vous", "Quels créneaux sont disponibles ?", "Quels sont les horaires du samedi ?"],
        "medecin": ["Résume le dossier médical du patient 1", "Montre mes rendez-vous", "Comment se préparer à un ECG ?"],
    }
    with st.sidebar:
        st.subheader(f"Espace {role_labels.get(user['role'], 'clinique')}")
        st.caption(f"Connecté en tant que {user['username']}")
        st.write("Questions fréquentes")
        for question in examples.get(user["role"], []):
            st.button(question, key=f"q_{question}", use_container_width=True,
                      on_click=st.session_state.__setitem__, args=("quick", question))
        st.divider()
        if st.button("Se déconnecter", use_container_width=True):
            revoke_session(st.query_params.get("session", ""))
            st.query_params.clear()
            st.session_state.clear()
            st.rerun()
    secretary_assistant_tab = None
    if user["role"] == "secretaire":
        dashboard_tab, planning_tab, patients_tab, reminders_tab, secretary_assistant_tab = st.tabs(
            ["Tableau de bord", "Planning", "Patients", "Rappels", "Assistant"]
        )
        with dashboard_tab:
            from src.tools.secretary import get_secretary_dashboard

            dashboard = get_secretary_dashboard(user)
            if not dashboard.get("ok"):
                st.error(dashboard.get("error", "Impossible de charger le tableau de bord."))
            else:
                st.subheader(f"Vue d'ensemble — {french_date(dashboard['date'])}")
                metrics = st.columns(4)
                metrics[0].metric("Rendez-vous aujourd'hui", len(dashboard["appointments_today"]))
                metrics[1].metric("Rendez-vous sur 7 jours", len(dashboard["appointments_week"]))
                metrics[2].metric("Créneaux libres aujourd'hui", dashboard["free_slots_today"])
                metrics[3].metric("Créneaux libres sur 7 jours", dashboard["free_slots_week"])
                left, right = st.columns(2)
                with left:
                    st.markdown("#### Rendez-vous du jour")
                    if dashboard["appointments_today"]:
                        rows = [
                            {"Heure": row["start_at"][11:16], "Patient": row["patient_name"],
                             "Médecin": row["doctor_name"], "Spécialité": row["specialty"],
                             "ID RDV": row["appointment_id"]}
                            for row in dashboard["appointments_today"]
                        ]
                        st.dataframe(rows, hide_index=True, use_container_width=True)
                    else:
                        st.info("Aucun rendez-vous prévu aujourd'hui.")
                with right:
                    st.markdown("#### Occupation par médecin — 7 jours")
                    if dashboard["occupancy_by_doctor"]:
                        rows = [
                            {"Médecin": row["doctor_name"], "Spécialité": row["specialty"],
                             "Réservés / total": f"{row['booked_slots']} / {row['total_slots']}",
                             "Occupation": f"{row['occupancy_percent']:.1f} %" if row["total_slots"] else "Aucun créneau"}
                            for row in dashboard["occupancy_by_doctor"]
                        ]
                        st.dataframe(rows, hide_index=True, use_container_width=True)
                    else:
                        st.info("Aucun médecin à afficher.")
                st.markdown(
                    f"#### Rendez-vous des 7 prochains jours — du {french_date(dashboard['week_start'])} "
                    f"au {french_date(dashboard['week_end'])}"
                )
                if dashboard["appointments_week"]:
                    rows = [
                        {"Date et heure": f"{french_date(row['start_at'][:10])} {row['start_at'][11:16]}",
                         "Patient": row["patient_name"], "Médecin": row["doctor_name"],
                         "Spécialité": row["specialty"], "ID RDV": row["appointment_id"]}
                        for row in dashboard["appointments_week"]
                    ]
                    st.dataframe(rows, hide_index=True, use_container_width=True)
                else:
                    st.info("Aucun rendez-vous prévu cette semaine.")
        with planning_tab:
            from datetime import date, timedelta
            from src.tools.secretary import get_secretary_planning

            st.subheader("Planning des créneaux")
            st.caption("Sélectionnez une période et des filtres. Les lignes libres et réservées sont identifiées séparément.")
            doctor_options = dashboard.get("occupancy_by_doctor", []) if dashboard.get("ok") else []
            doctor_labels = ["Tous les médecins"] + [
                f"{item['doctor_id']} — {item['doctor_name']}" for item in doctor_options
            ]
            specialties = sorted({item["specialty"] for item in doctor_options})
            with st.form("secretary_planning_filters"):
                date_left, date_right = st.columns(2)
                with date_left:
                    planning_start = st.date_input("Du", value=date.today(), format="DD/MM/YYYY")
                with date_right:
                    planning_end = st.date_input("Au", value=date.today() + timedelta(days=6), format="DD/MM/YYYY")
                filter_left, filter_middle, filter_right = st.columns(3)
                with filter_left:
                    doctor_label = st.selectbox("Médecin", doctor_labels)
                with filter_middle:
                    specialty_label = st.selectbox("Spécialité", ["Toutes"] + specialties)
                with filter_right:
                    status_label = st.selectbox("Statut", ["Tous", "Libres", "Réservés"])
                planning_clicked = st.form_submit_button("Afficher le planning", use_container_width=True)
            if planning_clicked:
                selected_doctor_id = int(doctor_label.split(" — ", 1)[0]) if doctor_label != "Tous les médecins" else None
                status_value = {"Tous": "all", "Libres": "free", "Réservés": "booked"}[status_label]
                st.session_state.secretary_planning_data = get_secretary_planning(
                    user,
                    date_from=planning_start.isoformat(),
                    date_to=planning_end.isoformat(),
                    doctor_id=selected_doctor_id,
                    specialty=None if specialty_label == "Toutes" else specialty_label,
                    status=status_value,
                )

            planning_result = st.session_state.get("secretary_planning_data")
            if planning_result:
                if not planning_result.get("ok"):
                    st.error(planning_result.get("error", "Impossible de charger le planning."))
                elif not planning_result.get("items"):
                    st.info("Aucun créneau ne correspond à ces filtres.")
                else:
                    planning_items = planning_result["items"]
                    rows = [
                        {
                            "Statut": "🟢 Libre" if item["status"] == "free" else "🔵 Réservé",
                            "Date et heure": f"{french_date(item['start_at'][:10])} {item['start_at'][11:16]}",
                            "Médecin": item["doctor_name"],
                            "Spécialité": item["specialty"],
                            "Patient": item.get("patient_name") or "—",
                            "ID RDV": item.get("appointment_id") or "—",
                            "ID créneau": item["slot_id"],
                        }
                        for item in planning_items
                    ]
                    selected_table = st.dataframe(
                        rows,
                        hide_index=True,
                        use_container_width=True,
                        key="secretary_planning_table",
                        on_select="rerun",
                        selection_mode="single-row",
                    )
                    selected_rows = selected_table.selection.rows
                    if selected_rows:
                        selected_item = planning_items[selected_rows[0]]
                        st.session_state.secretary_selected_slot_id = selected_item["slot_id"]
                        st.info(f"Créneau sélectionné : n° {selected_item['slot_id']} — {french_date(selected_item['start_at'][:10])} à {selected_item['start_at'][11:16]}.")
        with patients_tab:
            from src.tools.secretary import search_patients

            st.subheader("Rechercher un patient")
            st.caption("Cherchez par nom ou par téléphone. Les dossiers médicaux ne sont pas affichés ici.")
            with st.form("secretary_patient_search", clear_on_submit=False):
                patient_query = st.text_input("Nom ou téléphone", placeholder="Ex. Amine ou 0600 000 000")
                search_clicked = st.form_submit_button("Rechercher", use_container_width=True)
            if search_clicked:
                st.session_state.secretary_patient_results = search_patients(user, patient_query)

            search_result = st.session_state.get("secretary_patient_results")
            if search_result:
                if not search_result.get("ok"):
                    st.error(search_result.get("error", "Recherche impossible."))
                elif not search_result.get("items"):
                    st.info("Aucun patient correspondant trouvé.")
                else:
                    matches = search_result["items"]
                    if len(matches) > 1:
                        st.warning("Plusieurs patients correspondent. Choisissez le bon patient avant toute action.")
                    for patient in matches:
                        with st.expander(f"{patient['full_name']} — patient n° {patient['patient_id']}"):
                            st.write(f"Téléphone : {patient['phone']}")
                            appointments = patient.get("appointments", [])
                            if appointments:
                                rows = [
                                    {
                                        "Date et heure": f"{french_date(item['start_at'][:10])} {item['start_at'][11:16]}",
                                        "Médecin": item["doctor_name"],
                                        "Spécialité": item["specialty"],
                                        "Statut": "Confirmé" if item["status"] == "active" else "Annulé",
                                        "ID RDV": item["appointment_id"],
                                    }
                                    for item in appointments
                                ]
                                st.dataframe(rows, hide_index=True, use_container_width=True)
                            else:
                                st.info("Aucun rendez-vous pour ce patient.")
        with reminders_tab:
            st.info("Les rappels et l'export seront disponibles dans une prochaine étape.")
        report_col = None
        chat_col = secretary_assistant_tab
    elif user["role"] == "medecin":
        report_col, chat_col = st.columns([1, 1], gap="large")
    else:
        report_col = None
        chat_col = st.container()
    with chat_col:
        if "messages" not in st.session_state: st.session_state.messages = []
        if not st.session_state.messages and "quick" not in st.session_state:
            st.write("Bonjour 👋 Écrivez votre question en bas, ou choisissez-en une dans le menu à gauche.")
        for item in st.session_state.messages:
            with st.chat_message(item["role"]): st.markdown(item["content"])
        typed = st.chat_input("Posez une question ou demandez un rendez-vous")
        prompt = st.session_state.pop("quick", None) or typed
        if prompt:
            previous_messages = list(st.session_state.messages)
            st.session_state.messages.append({"role":"user","content":prompt})
            with st.chat_message("user"): st.markdown(prompt)
            with st.chat_message("assistant"):
                with st.spinner("Medi AI réfléchit…"):
                    result = run_agent(user, prompt, stream_final=False, history=previous_messages)
                    answer = result.get("answer") or ("Une confirmation est nécessaire." if result.get("pending") else result.get("error", "Aucune réponse."))
                    st.markdown(answer)
                    st.session_state.messages.append({"role":"assistant","content":answer})
                    if result.get("pending"):
                        st.session_state.pending_action = result["pending"]
        if st.session_state.get("pending_action"):
            pending = st.session_state.pending_action
            action_labels = {
                "book": "Confirmez-vous cette réservation ?",
                "cancel": "Confirmez-vous cette annulation ?",
                "reschedule": "Confirmez-vous ce déplacement ?",
                "save_report": "Confirmez-vous l'enregistrement de ce compte rendu ?",
            }
            st.warning(
                f"{action_labels.get(pending.get('action'), 'Confirmez-vous cette action ?')}\n\n"
                f"{pending.get('summary', 'Vérifiez les détails avant de confirmer.')}"
            )
            col1, col2 = st.columns(2)
            if col1.button("Confirmer l’action", key="confirm_change"):
                outcome = execute_change(user, pending)
                message = outcome.get("message", outcome.get("error", "Action terminée"))
                st.session_state.messages.append({"role": "assistant", "content": message})
                del st.session_state.pending_action
                st.rerun()
            if col2.button("Ne pas confirmer", key="decline_change"):
                del st.session_state.pending_action
                st.info("Action abandonnée.")
    if user["role"] == "medecin":
        with report_col:
            st.divider()
            st.subheader("Compte rendu dicté")
            st.caption("Enregistrez ou importez un audio, corrigez le texte, puis relisez les champs avant l'enregistrement.")
            audio = st.file_uploader("Importer un audio", type=["wav","mp3","m4a","webm"], key="report_audio_upload")
            recorded_audio = st.audio_input("Enregistrer une dictée", key="report_audio_recording")
            if st.button("Transcrire l'audio") and (audio or recorded_audio):
                from src.audio.transcribe import transcribe
                try:
                    audio_source = recorded_audio or audio
                    st.session_state.transcript = transcribe(audio_source.getvalue())
                    st.session_state.report_json = None
                    st.session_state.report_request_key = None
                except ValueError as exc:
                    st.error(str(exc))
            transcript = st.text_area("Transcription modifiable", value=st.session_state.get("transcript", ""), height=160)
            if st.button("Structurer le compte rendu") and transcript.strip():
                from src.audio.structure import structure_report
                try:
                    with st.spinner("Vérification et structuration en cours…"):
                        st.session_state.report_json = structure_report(transcript).model_dump()
                        st.session_state.report_manual = False
                        st.session_state.report_request_key = None
                except ValueError as exc:
                    st.error(str(exc))
                except Exception:
                    st.error("La structuration a échoué. Corrigez la transcription ou saisissez les champs manuellement.")
                    st.session_state.report_manual = True
            if st.button("Saisir les champs manuellement"):
                st.session_state.report_json = {"motif": "", "examens": [], "suivi": None}
                st.session_state.report_manual = True
                st.session_state.report_request_key = None
            report = st.session_state.get("report_json")
            if report is not None:
                import json
                from uuid import uuid4
                from pydantic import ValidationError
                from src.audio.schemas import Report
                from src.audio.structure import parse_exam_lines
                from src.tools.records import search_patients
                from src.tools.reports import save_report

                patients_result = search_patients(user)
                patients = patients_result.get("items", []) if patients_result.get("ok") else []
                if not patients:
                    st.error(patients_result.get("error", "Aucun patient disponible."))
                else:
                    patient_ids = [int(item["id"]) for item in patients]
                    patient_names = {int(item["id"]): item["full_name"] for item in patients}
                    with st.form("save_report_form"):
                        patient_id = st.selectbox(
                            "Patient",
                            patient_ids,
                            format_func=lambda patient_key: f"{patient_names[patient_key]} (ID {patient_key})",
                        )
                        motif = st.text_input("Motif", value=report.get("motif", ""))
                        exam_lines = "\n".join(
                            exam.get("nom", "")
                            + (f" — {exam['resultat']}" if exam.get("resultat") else "")
                            for exam in report.get("examens", [])
                        )
                        exams_text = st.text_area(
                            "Examens",
                            value=exam_lines,
                            height=160,
                            help="Un examen par ligne. Exemple : ECG — normal. Le résultat est facultatif.",
                        )
                        suivi = st.text_area("Suivi", value=report.get("suivi") or "")
                        save = st.form_submit_button("Valider et enregistrer")
                    if save:
                        try:
                            exams = parse_exam_lines(exams_text)
                            validated = Report.model_validate({"motif": motif, "examens": exams, "suivi": suivi or None})
                            fingerprint = json.dumps(
                                [patient_id, validated.model_dump()], ensure_ascii=False, sort_keys=True
                            )
                            if st.session_state.get("report_fingerprint") != fingerprint:
                                st.session_state.report_request_key = str(uuid4())
                                st.session_state.report_fingerprint = fingerprint
                            saved = save_report(
                                user,
                                patient_id=patient_id,
                                motif=validated.motif,
                                examens=[exam.model_dump() for exam in validated.examens],
                                suivi=validated.suivi,
                                request_key=st.session_state.report_request_key,
                                confirmed=True,
                            )
                            if saved["ok"]:
                                st.success(
                                    "Compte rendu enregistré pour "
                                    f"{patient_names[patient_id]} (n° {saved['report_id']})."
                                    if not saved.get("already_saved")
                                    else f"Compte rendu déjà enregistré pour {patient_names[patient_id]}."
                                )
                            else:
                                st.error(saved["error"])
                        except ValidationError as exc:
                            st.error(f"Compte rendu invalide : {exc}")
