"""Espace patient : accueil, prise et suivi des rendez-vous."""
from datetime import datetime, timedelta
from html import escape

import streamlit as st

from src.db.database import connect
from src.tools.appointments import book_appointment, execute_change, request_change

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


STYLE = """<style>
@keyframes rise { from {opacity:0; transform:translateY(14px)} to {opacity:1; transform:none} }
@keyframes flow { 0%,100% {background-position:0% 50%} 50% {background-position:100% 50%} }
@keyframes pulse { 0%,100% {box-shadow:0 0 0 0 rgba(224,165,38,.6)} 50% {box-shadow:0 0 0 9px rgba(224,165,38,0)} }
.banner { background:linear-gradient(120deg,#073b37,#0b6b62,#12897b,#0b4f4a) !important; background-size:300% 300% !important;
  animation:flow 12s ease infinite, rise .6s ease both; border-radius:20px !important; box-shadow:0 12px 30px rgba(11,79,74,.25); }
[data-baseweb="tab-list"] { gap:.5rem; }
button[data-baseweb="tab"] { border:1px solid rgba(18,137,123,.3); border-radius:999px; padding:.3rem 1.1rem; transition:.25s; }
button[data-baseweb="tab"]:hover { background:rgba(18,137,123,.12); transform:translateY(-2px); }
button[data-baseweb="tab"][aria-selected="true"] { background:#0b6b62; }
button[data-baseweb="tab"][aria-selected="true"] p { color:#fff; }
[data-baseweb="tab-highlight"], [data-baseweb="tab-border"] { display:none; }
[data-baseweb="tab-panel"] { animation:rise .45s ease both; }
[data-testid="stMetric"], [data-testid="stExpander"], .rdv { border:1px solid rgba(18,137,123,.25); border-radius:16px;
  background:rgba(18,137,123,.07); transition:transform .25s, box-shadow .25s; }
[data-testid="stMetric"] { padding:1rem 1.2rem; }
[data-testid="stMetric"]:hover, .rdv:hover { transform:translateY(-4px); box-shadow:0 10px 24px rgba(11,79,74,.18); }
.rdv { padding:1.2rem 1.4rem; margin:.8rem 0; border-left:6px solid #e0a526; animation:rise .6s ease both; }
.dot { display:inline-block; width:10px; height:10px; border-radius:50%; background:#e0a526; margin-right:.6rem; animation:pulse 2s infinite; }
.stButton button, .stDownloadButton button { border-radius:999px; transition:transform .2s, box-shadow .2s; }
.stButton button:hover, .stDownloadButton button:hover { transform:translateY(-2px); box-shadow:0 6px 16px rgba(11,79,74,.25); }
.stButton button[kind="primary"] { background:#0b6b62; border-color:#0b6b62; color:#fff; }
@media (prefers-reduced-motion: reduce) { * { animation:none !important; transition:none !important; } }
</style>"""


def _date(value):
    d = datetime.fromisoformat(value)
    return f"{JOURS[d.weekday()]} {d:%d/%m/%Y} à {d:%H:%M}"


def _free_slots():
    """Créneaux libres à venir."""
    with connect() as db:
        rows = db.execute(
            "SELECT s.id, s.start_at, s.doctor_id, d.full_name, d.specialty FROM slots s "
            "JOIN doctors d ON d.id=s.doctor_id WHERE s.is_booked=0 AND s.start_at>? ORDER BY s.start_at",
            (datetime.now().isoformat(timespec="minutes"),)).fetchall()
    return [dict(r) for r in rows]


def _my_appointments(user):
    """Uniquement les rendez-vous du patient connecté."""
    with connect() as db:
        rows = db.execute(
            "SELECT a.id, a.status, a.reason, s.start_at, s.doctor_id, d.full_name, d.specialty "
            "FROM appointments a JOIN slots s ON s.id=a.slot_id JOIN doctors d ON d.id=s.doctor_id "
            "JOIN patients p ON p.id=a.patient_id WHERE p.user_id=? ORDER BY s.start_at",
            (user["id"],)).fetchall()
    return [dict(r) for r in rows]


def _calendar(a):
    """Fichier .ics pour ajouter le rendez-vous à son agenda."""
    start = datetime.fromisoformat(a["start_at"])
    end = start + timedelta(minutes=30)
    return "\r\n".join([
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Medi AI//FR", "BEGIN:VEVENT",
        f"UID:rdv-{a['id']}@medi-ai", f"DTSTAMP:{datetime.utcnow():%Y%m%dT%H%M%SZ}",
        f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}",
        f"SUMMARY:Rendez-vous avec {a['full_name']}", "LOCATION:Clinique Al Amal",
        "END:VEVENT", "END:VCALENDAR", ""])


def _finish(result, success):
    """Exécute l'action confirmée par le bouton, puis affiche le résultat."""
    if result.get("pending"):
        result = execute_change(st.session_state.user, result["pending"])
    ok = result.get("ok")
    st.session_state.patient_flash = (ok, success if ok else result.get("error", "Action impossible."))
    st.rerun()


def _home(upcoming):
    cols = st.columns(2)
    cols[0].metric("Rendez-vous à venir", len(upcoming))
    cols[1].metric("Prochain", datetime.fromisoformat(upcoming[0]["start_at"]).strftime("%d/%m à %H:%M") if upcoming else "—")
    if not upcoming:
        st.info("Aucun rendez-vous à venir. Ouvrez l’onglet « Prendre rendez-vous ».")
        return
    a = upcoming[0]
    st.markdown(f'<div class="rdv"><span class="dot"></span><strong>{_date(a["start_at"])}</strong><br>'
                f'{escape(a["full_name"])} · {escape(a["specialty"])}<br>Motif : {escape(a["reason"])}</div>',
                unsafe_allow_html=True)
    st.download_button("📅 Ajouter à mon agenda", _calendar(a), f"rdv-{a['id']}.ics", "text/calendar")


def _booking():
    slots = _free_slots()
    if not slots:
        st.info("Aucun créneau libre pour le moment.")
        return
    left, right = st.columns(2)
    specialty = left.selectbox("Spécialité", sorted({s["specialty"] for s in slots}))
    slots = [s for s in slots if s["specialty"] == specialty]
    days = sorted({s["start_at"][:10] for s in slots})
    day = right.selectbox("Jour", days, format_func=lambda d: _date(d)[:-8])
    choices = {f"{s['start_at'][11:16]} · {s['full_name']}": s for s in slots if s["start_at"].startswith(day)}
    choice = st.radio("Heure", list(choices), horizontal=True)
    reason = st.text_input("Motif du rendez-vous", max_chars=300, placeholder="Ex. contrôle annuel")
    if st.button("Confirmer la réservation", type="primary"):
        if not reason.strip():
            st.error("Indiquez un motif.")
            return
        slot = choices[choice]
        _finish(book_appointment(st.session_state.user, slot_id=slot["id"], reason=reason.strip()),
                f"Rendez-vous réservé le {_date(slot['start_at'])}.")


def _manage(user, appointments, upcoming):
    if not upcoming:
        st.info("Aucun rendez-vous à venir.")
    free = _free_slots() if upcoming else []
    for a in upcoming:
        with st.expander(f"{_date(a['start_at'])} · {a['full_name']}"):
            st.write(f"Motif : {a['reason']}")
            targets = {_date(s["start_at"]): s["id"] for s in free if s["doctor_id"] == a["doctor_id"]}
            if targets:
                new = st.selectbox("Nouvel horaire", list(targets), key=f"new_{a['id']}")
                if st.button("Déplacer", key=f"move_{a['id']}"):
                    _finish(request_change(user, "reschedule", a["id"], targets[new]), "Rendez-vous déplacé.")
            sure = st.checkbox("Je veux annuler ce rendez-vous", key=f"sure_{a['id']}")
            if st.button("Annuler le rendez-vous", key=f"cancel_{a['id']}", disabled=not sure):
                _finish(request_change(user, "cancel", a["id"]), "Rendez-vous annulé.")
    history = [a for a in appointments if a not in upcoming]
    if history:
        st.markdown("#### Historique")
        st.dataframe([{"Date": _date(a["start_at"]), "Médecin": a["full_name"],
                       "Statut": "Annulé" if a["status"] == "cancelled" else "Passé"} for a in history],
                     hide_index=True, use_container_width=True)


def render_patient(user):
    """Affiche les onglets et retourne celui réservé à l’assistant."""
    st.markdown(STYLE, unsafe_allow_html=True)
    flash = st.session_state.pop("patient_flash", None)
    if flash:
        (st.success if flash[0] else st.error)(flash[1])
    home, booking, manage, assistant = st.tabs(
        ["🏠 Accueil", "➕ Prendre rendez-vous", "📋 Mes rendez-vous", "💬 Assistant"])
    appointments = _my_appointments(user)
    now = datetime.now().isoformat(timespec="minutes")
    upcoming = [a for a in appointments if a["status"] == "active" and a["start_at"] > now]
    with home:
        _home(upcoming)
    with booking:
        _booking()
    with manage:
        _manage(user, appointments, upcoming)
    return assistant