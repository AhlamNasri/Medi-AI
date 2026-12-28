"""Style commun à toute l'application."""
from contextlib import contextmanager

import streamlit as st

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
/* Barre du haut et menu latéral */
[data-testid="stHeader"] { background:transparent; }
[data-testid="stSidebar"] { background-image:linear-gradient(180deg,rgba(18,137,123,.20),rgba(224,165,38,.07)); }
[data-testid="stSidebar"] .stButton button:hover { transform:translateX(5px); }
/* Connexion et formulaires */
[data-testid="stForm"] { border:1px solid rgba(18,137,123,.3); border-top:5px solid #e0a526; border-radius:20px;
  padding:1.5rem; box-shadow:0 14px 34px rgba(11,79,74,.16); animation:rise .7s ease both; }
[data-testid="stFormSubmitButton"] button { border-radius:999px; background:#0b6b62; border-color:#0b6b62; color:#fff; transition:.2s; }
[data-testid="stFormSubmitButton"] button:hover { transform:translateY(-2px); box-shadow:0 8px 18px rgba(11,79,74,.3); color:#fff; }
/* Champs, tableaux, chat, fichiers */
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div { border-radius:12px !important; }
[data-testid="stDataFrame"], [data-testid="stFileUploaderDropzone"], [data-testid="stAlert"] > div { border-radius:14px; overflow:hidden; }
[data-testid="stChatMessage"] { animation:rise .35s ease both; }
.doctor-heading { padding:1.15rem 1.4rem; margin:0 0 1.1rem; border:1px solid rgba(18,137,123,.18);
  border-left:5px solid #e0a526; border-radius:16px; background:linear-gradient(120deg,rgba(18,137,123,.09),rgba(255,255,255,.75)); }
.doctor-heading h2 { margin:0; color:#0b4f4a; font-size:1.45rem; }
.doctor-heading p { margin:.25rem 0 0; color:#536b68; }
.doctor-section-title { color:#0b4f4a; font-size:1.15rem; font-weight:700; margin:.25rem 0 .15rem; }
.doctor-step { color:#0b6b62; font-size:.78rem; font-weight:700; letter-spacing:.06em; text-transform:uppercase; }
/* Squelette de chargement */
@keyframes shimmer { from {background-position:200% 0} to {background-position:-200% 0} }
.sk { height:14px; margin:12px 0; border-radius:8px; background:linear-gradient(90deg,rgba(18,137,123,.12) 25%,rgba(18,137,123,.32) 50%,rgba(18,137,123,.12) 75%);
  background-size:200% 100%; animation:shimmer 1.4s linear infinite; }
</style>"""


def apply_style():
    st.markdown(STYLE, unsafe_allow_html=True)


@contextmanager
def skeleton(lines=3):
    """Affiche des lignes animées pendant un traitement, puis les retire."""
    box = st.empty()
    widths = [92, 100, 64]
    box.markdown("".join(f'<div class="sk" style="width:{widths[i % 3]}%"></div>' for i in range(lines)),
                 unsafe_allow_html=True)
    try:
        yield
    finally:
        box.empty()
