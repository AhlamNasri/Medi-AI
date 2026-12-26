"""Interface Streamlit de Medi AI."""
import streamlit as st
from src.db.seed import seed
from src.security.auth import authenticate
from src.agent.loop import run_agent
from src.tools.appointments import execute_change

seed()
st.set_page_config(page_title="Medi AI | Clinique Al Amal", page_icon="🩺", layout="centered")
st.markdown("""
<style>
    [data-testid="stMainBlockContainer"] { max-width: 820px; padding-top: 3.5rem; }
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
                    st.session_state.user = user
                    st.rerun()
                st.error("Identifiant ou mot de passe incorrect.")
else:
    user = st.session_state.user
    role_labels = {"patient": "Patient", "secretaire": "Secrétaire", "medecin": "Médecin"}
    examples = {
        "patient": ["Quel est le prix de la consultation de cardiologie ?", "Quels créneaux sont disponibles en cardiologie ?", "Montre mes rendez-vous"],
        "secretaire": ["Montre les rendez-vous", "Quels créneaux sont disponibles ?", "Quels sont les horaires du samedi ?"],
        "medecin": ["Résume le dossier médical du patient 1", "Montre mes rendez-vous"],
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
            st.session_state.clear()
            st.rerun()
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
                result = run_agent(user, prompt, stream_final=True, history=previous_messages)
                if result.get("stream"):
                    answer = st.write_stream(result["stream"])
                else:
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
        st.divider()
        st.subheader("Compte rendu dicté")
        st.caption("Importez un audio, relisez la transcription, puis validez le compte rendu.")
        audio = st.file_uploader("Importer un audio", type=["wav","mp3","m4a","webm"])
        if audio and st.button("Transcrire"):
            from src.audio.transcribe import transcribe
            st.session_state.transcript = transcribe(audio.getvalue())
        transcript = st.text_area("Transcription modifiable", value=st.session_state.get("transcript", ""), height=160)
        if st.button("Structurer le compte rendu") and transcript.strip():
            from src.audio.structure import structure_report
            st.session_state.pop("report_json", None)
            try:
                with st.spinner("Vérification et structuration en cours…"):
                    st.session_state.report_json = structure_report(transcript).model_dump()
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Impossible de structurer ce compte rendu ({type(exc).__name__}). Corrigez la transcription ou réessayez.")
        if st.session_state.get("report_json"):
            report = st.session_state.report_json
            st.json(report)
            with st.form("save_report"):
                patient_id = st.number_input("ID patient", min_value=1, step=1)
                save = st.form_submit_button("Valider et enregistrer")
            if save:
                import json
                from datetime import datetime
                from src.db.database import connect
                with connect() as db:
                    doctor = db.execute("SELECT id FROM doctors WHERE user_id=?", (user["id"],)).fetchone()
                    db.execute("INSERT INTO reports(patient_id,doctor_id,motif,examens_json,suivi,created_at) VALUES(?,?,?,?,?,?)", (patient_id,doctor["id"],report["motif"],json.dumps(report["examens"],ensure_ascii=False),report.get("suivi"),datetime.now().isoformat(timespec="seconds")))
                st.success("Compte rendu enregistré.")
