"""Interface Streamlit de Medi AI."""
import streamlit as st
from src.db.seed import seed
from src.security.auth import authenticate
from src.agent.loop import run_agent
from src.tools.appointments import execute_change

seed()
st.set_page_config(page_title="Medi AI | Clinique Al Amal", page_icon="🩺")
st.title("Medi AI — Clinique Al Amal")
if "user" not in st.session_state:
    with st.form("login"):
        username = st.text_input("Identifiant")
        password = st.text_input("Mot de passe", type="password")
        if st.form_submit_button("Se connecter"):
            user = authenticate(username, password)
            if user:
                st.session_state.user = user
                st.rerun()
            st.error("Identifiant ou mot de passe incorrect.")
else:
    st.success(f"Connecté : {st.session_state.user['role']}")
    if st.button("Se déconnecter"):
        st.session_state.clear()
        st.rerun()
    user = st.session_state.user
    st.subheader("Assistant de la clinique")
    if "messages" not in st.session_state: st.session_state.messages = []
    for item in st.session_state.messages:
        with st.chat_message(item["role"]): st.markdown(item["content"])
    prompt = st.chat_input("Posez une question ou demandez un rendez-vous")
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
        st.warning("Confirmez-vous cette modification de rendez-vous ?")
        col1, col2 = st.columns(2)
        if col1.button("Confirmer", key="confirm_change"):
            outcome = execute_change(user, st.session_state.pending_action)
            st.session_state.messages.append({"role":"assistant","content":outcome.get("message", outcome.get("error", "Action terminée"))})
            del st.session_state.pending_action
            st.rerun()
        if col2.button("Annuler", key="decline_change"):
            del st.session_state.pending_action
            st.info("Action abandonnée.")
    if user["role"] == "medecin":
        st.divider()
        st.subheader("Compte rendu dicté")
        audio = st.file_uploader("Importer un audio", type=["wav","mp3","m4a","webm"])
        if audio and st.button("Transcrire"):
            from src.audio.transcribe import transcribe
            st.session_state.transcript = transcribe(audio.getvalue())
        transcript = st.text_area("Transcription modifiable", value=st.session_state.get("transcript", ""), height=160)
        if st.button("Structurer le compte rendu") and transcript:
            from src.audio.structure import structure_report
            try:
                st.session_state.report_json = structure_report(transcript).model_dump()
            except ValueError as exc:
                st.error(str(exc))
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
