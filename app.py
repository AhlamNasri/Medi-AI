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
    :root {
        --ink: #293545;
        --muted: #6b7887;
        --line: #e4e9e8;
        --mint: #dff2eb;
        --lavender: #ece9fa;
        --peach: #fff0e7;
        --blue: #e7f1fb;
        --surface: rgba(255, 255, 255, .82);
    }
    .stApp {
        color: var(--ink);
        background:
            radial-gradient(ellipse at 5% 0%, #e6f3ed 0, transparent 34rem),
            radial-gradient(ellipse at 95% 5%, #f0edfb 0, transparent 30rem),
            #f8faf9;
    }
    [data-testid="stHeader"] { background: rgba(248,250,249,.78); }
    [data-testid="stMainBlockContainer"] { max-width: 900px; padding-top: 2.2rem; padding-bottom: 5rem; }
    h1, h2, h3 { color: var(--ink); letter-spacing: -.025em; }
    h1 { font-size: clamp(1.8rem, 5vw, 2.55rem) !important; }
    h2, h3 { font-size: clamp(1.15rem, 3vw, 1.5rem) !important; }
    p, label, [data-testid="stCaptionContainer"] { color: var(--muted); }
    [data-testid="stMarkdownContainer"] a { color: #526d91; }
    [data-testid="stForm"] {
        padding: 1.4rem 1.5rem 1.2rem;
        border: 1px solid var(--line);
        border-radius: 22px;
        background: var(--surface);
        box-shadow: 0 14px 40px rgba(49, 69, 80, .07);
    }
    [data-testid="stTextInput"] input, [data-testid="stTextArea"] textarea,
    [data-testid="stNumberInput"] input {
        border-radius: 13px;
        border: 1px solid #dce5e3;
        background: #fff;
    }
    [data-testid="stTextInput"] input:focus, [data-testid="stTextArea"] textarea:focus,
    [data-testid="stNumberInput"] input:focus {
        border-color: #9bcab8;
        box-shadow: 0 0 0 3px rgba(155, 202, 184, .2);
    }
    [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button {
        min-height: 2.65rem;
        border: 1px solid #d8e7e1;
        border-radius: 999px;
        background: linear-gradient(120deg, #e4f3ec, #eeebfa);
        color: #334a4a;
        font-weight: 650;
        transition: transform .16s ease, box-shadow .16s ease, filter .16s ease;
    }
    [data-testid="stButton"] button:hover, [data-testid="stFormSubmitButton"] button:hover {
        border-color: #b7d5c9;
        box-shadow: 0 6px 18px rgba(61, 88, 79, .12);
        transform: translateY(-1px);
        filter: saturate(1.08);
    }
    [data-testid="stChatMessage"] {
        padding: .85rem 1rem;
        margin: .65rem 0;
        border: 1px solid rgba(218, 229, 225, .8);
        border-radius: 18px;
        background: rgba(255,255,255,.78);
        box-shadow: 0 4px 14px rgba(49,69,80,.035);
    }
    [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-user"]) { background: #edf3fc; }
    [data-testid="stChatMessage"]:has([data-testid="chatAvatarIcon-assistant"]) { background: #f1f7f3; }
    [data-testid="stChatInput"] textarea { border-radius: 18px; }
    [data-testid="stFileUploaderDropzone"] {
        border: 1px dashed #b8ccc4;
        border-radius: 18px;
        background: linear-gradient(135deg, #f2f9f5, #f7f5fd);
    }
    [data-testid="stAlert"] { border-radius: 16px; }
    hr { border-color: var(--line); margin: 1.5rem 0; }
    .brand-kicker {
        display: inline-block;
        padding: .35rem .7rem;
        margin-bottom: .55rem;
        border: 1px solid #d8e9e0;
        border-radius: 999px;
        background: rgba(255,255,255,.7);
        color: #607d70;
        font-size: .78rem;
        font-weight: 700;
        letter-spacing: .07em;
        text-transform: uppercase;
    }
    .welcome-card {
        padding: 1.25rem 1.4rem;
        margin: .4rem 0 1.2rem;
        border: 1px solid #e2eae6;
        border-radius: 20px;
        background: linear-gradient(115deg, rgba(225,243,235,.85), rgba(241,238,251,.82) 70%, rgba(255,243,235,.75));
    }
    .welcome-card p { margin: .3rem 0 0; color: #657586; }
    .welcome-card strong { color: #344b4c; font-size: 1.12rem; }
    @media (max-width: 640px) {
        [data-testid="stMainBlockContainer"] { padding: 1.1rem .85rem 4rem; }
        [data-testid="stForm"] { padding: 1.05rem; border-radius: 18px; }
        [data-testid="stChatMessage"] { padding: .7rem .8rem; border-radius: 15px; }
        [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button { width: 100%; }
    }
    @media (prefers-reduced-motion: reduce) {
        *, *::before, *::after { transition-duration: .01ms !important; animation-duration: .01ms !important; }
    }
</style>
""", unsafe_allow_html=True)
st.markdown('<span class="brand-kicker">Clinique Al Amal · Assistant santé</span>', unsafe_allow_html=True)
st.title("Medi AI")
st.caption("Les informations de la clinique, vos rendez-vous et l’accompagnement de votre équipe médicale.")
if "user" not in st.session_state:
    _, login_col, _ = st.columns([0.7, 1.5, 0.7])
    with login_col:
        st.markdown('<div class="welcome-card"><strong>Bienvenue</strong><p>Connectez-vous pour accéder à votre espace sécurisé.</p></div>', unsafe_allow_html=True)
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
    role_labels = {"patient": "Patient", "secretaire": "Secrétaire", "medecin": "Médecin"}
    header_col, action_col = st.columns([4, 1.2], vertical_alignment="center")
    with header_col:
        st.markdown(f'<div class="welcome-card"><strong>Bonjour 👋</strong><p>Espace {role_labels.get(st.session_state.user["role"], "clinique")} · Accès selon votre rôle.</p></div>', unsafe_allow_html=True)
    with action_col:
        if st.button("Se déconnecter", use_container_width=True):
            st.session_state.clear()
            st.rerun()
    user = st.session_state.user
    st.subheader("Assistant de la clinique")
    st.caption("Posez vos questions ou gérez vos rendez-vous en français.")
    if user["role"] == "patient":
        st.caption("Questions fréquentes")
        book_col, cancel_col = st.columns(2)
        book_col.button(
            "Prendre rendez-vous", key="faq_book",
            on_click=st.session_state.__setitem__, args=("faq_prompt", "Prendre rendez-vous"),
        )
        cancel_col.button(
            "Annuler un rendez-vous", key="faq_cancel",
            on_click=st.session_state.__setitem__, args=("faq_prompt", "Annuler un rendez-vous"),
        )
    if "messages" not in st.session_state: st.session_state.messages = []
    for item in st.session_state.messages:
        with st.chat_message(item["role"]): st.markdown(item["content"])
    typed = st.chat_input("Posez une question ou demandez un rendez-vous")
    prompt = st.session_state.pop("faq_prompt", None) or typed
    if prompt:
        previous_messages = list(st.session_state.messages)
        st.session_state.messages.append({"role":"user","content":prompt})
        with st.chat_message("user"): st.markdown(prompt)
        with st.chat_message("assistant"):
            with st.spinner("Medi AI réfléchit…"):
                result = run_agent(
                    user, prompt, stream_final=True, history=previous_messages,
                    appointment_state=st.session_state.setdefault("appointment_dialogue", {}),
                )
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
