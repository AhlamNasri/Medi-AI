"""Interface Streamlit de Medi AI."""
import streamlit as st
from src.db.seed import seed
from src.security.auth import authenticate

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
    st.info("Le socle de connexion est prêt. Les fonctions conversationnelles arrivent dans les phases suivantes.")
