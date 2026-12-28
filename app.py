"""Interface Streamlit de Medi AI."""
import re
import streamlit as st
from src.db.seed import seed
from src.security.auth import authenticate
from src.agent.loop import run_agent
from src.agent.presentation import format_document_answer
from src.tools.appointments import execute_change
from src.security.sessions import create_session, get_session, revoke_session


def activate_conversation(user, conversation_id):
    """Charge un fil appartenant à la session et réinitialise ses confirmations."""
    from src.agent.context import ensure_context
    from src.tools.conversations import open_conversation, save_context

    result = open_conversation(user, conversation_id)
    if not result.get("ok"):
        return result
    conversation = result["conversation"]
    st.session_state.current_conversation_id = conversation["id"]
    st.session_state.conversation_owner_id = user["id"]
    st.session_state.conversation_title = conversation["title"]
    st.session_state.messages = [
        {"role": item["role"], "content": item["content"]}
        for item in result["messages"]
        if item.get("role") in {"user", "assistant"}
    ]
    st.session_state.dialogue_context = ensure_context(result.get("context"), user)
    if st.session_state.dialogue_context.get("pending_detail"):
        st.session_state.dialogue_context["pending_detail"] = None
        save_context(user, conversation["id"], st.session_state.dialogue_context)
    st.session_state.pending_action = None
    st.session_state.secretary_pending_action = None
    st.session_state.pop("conversation_pending_delete", None)
    st.session_state.pop("secretary_selected_patient", None)
    return {"ok": True}


def start_conversation(user):
    """Crée et active un fil vide pour l’utilisateur connecté."""
    from src.tools.conversations import create_conversation

    result = create_conversation(user)
    return activate_conversation(user, result["conversation_id"]) if result.get("ok") else result


def save_active_context(user):
    """Persiste le contexte du fil actuellement ouvert."""
    from src.tools.conversations import save_context

    conversation_id = st.session_state.get("current_conversation_id")
    if conversation_id is None:
        return {"ok": False, "error": "Aucune conversation active"}
    return save_context(user, conversation_id, st.session_state.dialogue_context)


def rename_active_conversation(user, title_key):
    """Renomme la conversation actuellement ouverte."""
    from src.tools.conversations import rename_conversation

    result = rename_conversation(
        user, st.session_state.get("current_conversation_id"), st.session_state.get(title_key, "")
    )
    if result.get("ok"):
        st.session_state.conversation_title = result["title"]
        st.session_state.conversation_rename_feedback = "Titre mis à jour."
    else:
        st.session_state.conversation_rename_feedback = result.get("error", "Impossible de renommer la conversation.")


def leave_conversation_if_active(conversation_id):
    """Détache la session d’un fil archivé ou placé dans la corbeille."""
    if st.session_state.get("current_conversation_id") != conversation_id:
        return
    st.session_state.current_conversation_id = None
    st.session_state.conversation_owner_id = None
    st.session_state.messages = []
    st.session_state.dialogue_context = None
    st.session_state.pending_action = None
    st.session_state.secretary_pending_action = None


def queue_quick_question(question):
    """Place une question fréquente dans la conversation active."""
    st.session_state.quick = question


def french_date(value):
    """Formate une date ISO en français sans dépendre de la locale système."""
    from datetime import datetime

    parsed = datetime.fromisoformat(value)
    weekdays = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    months = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    return f"{weekdays[parsed.weekday()]} {parsed.day} {months[parsed.month - 1]} {parsed.year}"


seed()
st.set_page_config(page_title="Medi AI | Clinique Al Amal", layout="wide")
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
from src.ui.style import apply_style, skeleton
apply_style()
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
    from src.agent.context import confirmation_summary, ensure_context, update_after_confirmation, update_from_tool
    from src.tools.conversations import (
        archive_conversation, delete_conversation_permanently, empty_trash,
        list_conversations, restore_conversation, trash_conversation, unarchive_conversation,
    )
    if user["role"] == "secretaire":
        st.session_state.setdefault("secretary_page", "workspace")
    if (
        st.session_state.get("conversation_owner_id") != user["id"]
        or st.session_state.get("current_conversation_id") is None
    ):
        available = list_conversations(user, section="active")
        if available.get("ok") and available.get("items"):
            activated = activate_conversation(user, available["items"][0]["id"])
        else:
            activated = start_conversation(user)
        if not activated.get("ok"):
            st.error(activated.get("error", "Impossible d’ouvrir une conversation."))
            st.stop()
    else:
        st.session_state.dialogue_context = ensure_context(
            st.session_state.get("dialogue_context"), user
        )
    role_labels = {"patient": "Patient", "secretaire": "Secrétaire", "medecin": "Médecin"}
    examples = {
        "patient": ["Quel est le prix de la consultation de cardiologie ?", "Quels créneaux sont disponibles en cardiologie ?","Quels créneaux sont disponibles en médecine générale ?", "Montre mes rendez-vous", "Comment se préparer à un ECG ?", "Prendre rendez-vous", "Annuler un rendez-vous"],
        "secretaire": ["Montre les rendez-vous", "Quels créneaux sont disponibles ?", "Quels sont les horaires du samedi ?"],
        "medecin": ["Résume le dossier médical du patient 1", "Montre mes rendez-vous", "Comment se préparer à un ECG ?"],
    }
    if user["role"] == "secretaire":
        st.session_state.setdefault("secretary_page", "workspace")
    is_secretary_workspace = (
        user["role"] == "secretaire"
        and st.session_state.get("secretary_page", "workspace") == "workspace"
    )
    if is_secretary_workspace:
        with st.sidebar:
            st.subheader("Espace Secrétaire")
            st.caption(f"Connecté en tant que {user['username']}")
            if st.button("Se déconnecter", key="workspace_logout", use_container_width=True):
                revoke_session(st.query_params.get("session", ""))
                st.query_params.clear()
                st.session_state.clear()
                st.rerun()
    else:
        with st.sidebar:
            if user["role"] == "secretaire" and st.session_state.get("secretary_page") == "assistant":
                if st.button("← Espace secrétaire", key="back_to_secretary", use_container_width=True):
                    st.session_state.secretary_page = "workspace"
                    st.rerun()
            st.subheader(f"Espace {role_labels.get(user['role'], 'clinique')}")
            st.caption(f"Connecté en tant que {user['username']}")
            if user["role"] != "medecin" and user["role"] != "secretaire":
                st.write("Questions fréquentes")
                for question in examples.get(user["role"], []):
                    st.button(question, key=f"q_{question}", use_container_width=True,
                              on_click=st.session_state.__setitem__, args=("quick", question))
            st.divider()
            st.subheader("Conversations")
            if st.button("Nouvelle conversation", key="new_conversation", use_container_width=True):
                created = start_conversation(user)
                if created.get("ok"):
                    st.rerun()
                st.error(created.get("error", "Impossible de créer la conversation."))
            search_text = ""
            if user["role"] != "secretaire":
                search_text = st.text_input(
                    "Rechercher une conversation", key=f"conversation_search_{user['id']}",
                    placeholder="Titre ou texte d’un message",
                )
            conversation_list = list_conversations(user, section="active", query=search_text)
            if not conversation_list.get("ok"):
                st.error(conversation_list.get("error", "Impossible de charger les conversations."))
            elif not conversation_list.get("items"):
                st.caption("Aucune conversation trouvée.")
            else:
                for conversation in conversation_list["items"]:
                    if user["role"] == "secretaire" and not conversation.get("message_count", 0):
                        continue
                    updated = conversation["updated_at"]
                    if st.button(
                        conversation["title"], key=f"open_conversation_{conversation['id']}",
                        use_container_width=True,
                        type="primary" if conversation["id"] == st.session_state.current_conversation_id else "secondary",
                    ):
                        opened = activate_conversation(user, conversation["id"])
                        if opened.get("ok"):
                            st.rerun()
                        st.error(opened.get("error", "Impossible d’ouvrir cette conversation."))
                    st.caption(f"{french_date(updated[:10])} · {updated[11:16]}")
                    archive_col, trash_col = st.columns(2)
                    if archive_col.button("Archiver", key=f"archive_conversation_{conversation['id']}", use_container_width=True):
                        outcome = archive_conversation(user, conversation["id"])
                        if outcome.get("ok"):
                            leave_conversation_if_active(conversation["id"])
                            st.rerun()
                        st.error(outcome.get("error", "Impossible d’archiver la conversation."))
                    if trash_col.button("Supprimer", key=f"trash_conversation_{conversation['id']}", use_container_width=True):
                        outcome = trash_conversation(user, conversation["id"])
                        if outcome.get("ok"):
                            leave_conversation_if_active(conversation["id"])
                            st.rerun()
                        st.error(outcome.get("error", "Impossible de déplacer la conversation dans la corbeille."))

            with st.expander("Archives"):
                archived = list_conversations(user, section="archive", query=search_text)
                if not archived.get("ok"):
                    st.error(archived.get("error", "Impossible de charger les archives."))
                elif not archived.get("items"):
                    st.caption("Aucune conversation archivée.")
                else:
                    for conversation in archived["items"]:
                        if st.button(conversation["title"], key=f"open_archived_conversation_{conversation['id']}", use_container_width=True):
                            outcome = unarchive_conversation(user, conversation["id"])
                            if outcome.get("ok") and activate_conversation(user, conversation["id"]).get("ok"):
                                st.rerun()
                            st.error(outcome.get("error", "Impossible de rouvrir cette conversation."))
                        st.caption(f"Archivée le {french_date(conversation['archived_at'][:10])}")
                        unarchive_col, archived_trash_col = st.columns(2)
                        if unarchive_col.button("Désarchiver", key=f"unarchive_conversation_{conversation['id']}", use_container_width=True):
                            outcome = unarchive_conversation(user, conversation["id"])
                            if outcome.get("ok"):
                                st.rerun()
                            st.error(outcome.get("error", "Impossible de désarchiver la conversation."))
                        if archived_trash_col.button("Supprimer", key=f"trash_archived_conversation_{conversation['id']}", use_container_width=True):
                            outcome = trash_conversation(user, conversation["id"])
                            if outcome.get("ok"):
                                leave_conversation_if_active(conversation["id"])
                                st.rerun()
                            st.error(outcome.get("error", "Impossible de déplacer la conversation dans la corbeille."))

            with st.expander("Corbeille"):
                trashed = list_conversations(user, section="trash", query=search_text)
                if not trashed.get("ok"):
                    st.error(trashed.get("error", "Impossible de charger la corbeille."))
                elif not trashed.get("items"):
                    st.caption("La corbeille est vide.")
                else:
                    for conversation in trashed["items"]:
                        st.caption(conversation["title"])
                        restore_col, delete_col = st.columns(2)
                        if restore_col.button("Restaurer", key=f"restore_conversation_{conversation['id']}", use_container_width=True):
                            outcome = restore_conversation(user, conversation["id"])
                            if outcome.get("ok"):
                                unarchive_conversation(user, conversation["id"])
                                activate_conversation(user, conversation["id"])
                                st.rerun()
                            st.error(outcome.get("error", "Impossible de restaurer la conversation."))
                        if delete_col.button("Supprimer définitivement", key=f"request_delete_conversation_{conversation['id']}", use_container_width=True):
                            st.session_state.conversation_pending_delete = {"kind": "one", "id": conversation["id"]}
                            st.rerun()
                if st.button("Vider la corbeille", key="request_empty_trash", use_container_width=True):
                    st.session_state.conversation_pending_delete = {"kind": "all"}
                    st.rerun()

            pending_delete = st.session_state.get("conversation_pending_delete")
            if pending_delete:
                st.warning("Confirmez-vous la suppression définitive de la corbeille ?" if pending_delete.get("kind") == "all" else "Confirmez-vous la suppression définitive de cette conversation ?")
                confirm_col, cancel_col = st.columns(2)
                if confirm_col.button("Confirmer la suppression", key="confirm_conversation_delete", use_container_width=True):
                    outcome = empty_trash(user) if pending_delete.get("kind") == "all" else delete_conversation_permanently(user, pending_delete["id"])
                    if outcome.get("ok"):
                        if pending_delete.get("kind") == "one":
                            leave_conversation_if_active(pending_delete["id"])
                        st.session_state.conversation_pending_delete = None
                        st.rerun()
                    st.error(outcome.get("error", "Impossible de supprimer les conversations."))
                if cancel_col.button("Annuler", key="cancel_conversation_delete", use_container_width=True):
                    st.session_state.conversation_pending_delete = None
                    st.rerun()
            rename_key = f"rename_title_{st.session_state.current_conversation_id}"
            with st.form(f"rename_conversation_{st.session_state.current_conversation_id}", clear_on_submit=True):
                st.text_input("Renommer la conversation", key=rename_key,
                              placeholder=st.session_state.get("conversation_title", ""), max_chars=120)
                st.form_submit_button("Renommer", on_click=rename_active_conversation,
                                      args=(user, rename_key), use_container_width=True)
            rename_feedback = st.session_state.pop("conversation_rename_feedback", None)
            if rename_feedback:
                st.success(rename_feedback) if rename_feedback == "Titre mis à jour." else st.error(rename_feedback)
            st.divider()
            if st.button("Se déconnecter", use_container_width=True):
                revoke_session(st.query_params.get("session", ""))
                st.query_params.clear()
                st.session_state.clear()
                st.rerun()
    if user["role"] == "secretaire" and is_secretary_workspace:
        st.subheader("Espace secrétaire")
        st.caption("Gérez le planning, les patients et les rappels depuis cet espace.")
        if st.button("Assistant", key="enter_secretary_assistant", type="primary", icon="💬"):
            st.session_state.secretary_page = "assistant"
            st.rerun()
        dashboard_tab, planning_tab, patients_tab, reminders_tab = st.tabs(
            ["Tableau de bord", "Planning", "Patients", "Rappels"]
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
            from src.tools.secretary import (
                get_secretary_planning,
                secretary_book_appointment,
                secretary_execute_change,
                secretary_request_change,
            )

            if st.session_state.pop("clear_planning_selection", False):
                st.session_state.pop("secretary_planning_table", None)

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
                st.session_state.pop("secretary_planning_export", None)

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
                        st.markdown("#### Action sur le créneau")
                        if selected_item["status"] == "free":
                            st.caption("Une réservation demande un patient choisi dans l’onglet Patients et un motif.")
                            selected_patient = st.session_state.get("secretary_selected_patient")
                            if selected_patient:
                                st.write(f"Patient choisi : {selected_patient['full_name']} (n° {selected_patient['patient_id']})")
                                with st.form("secretary_book_action"):
                                    reason = st.text_input("Motif du rendez-vous", max_chars=300)
                                    book_requested = st.form_submit_button("Préparer la réservation", use_container_width=True)
                                if book_requested:
                                    if not reason.strip():
                                        st.error("Saisissez un motif avant de continuer.")
                                    else:
                                        st.session_state.secretary_pending_action = {
                                            "action": "book",
                                            "slot_id": selected_item["slot_id"],
                                            "patient_id": selected_patient["patient_id"],
                                            "reason": reason.strip(),
                                        }
                            else:
                                st.info("Recherchez le patient dans l’onglet Patients, puis cliquez sur « Choisir pour le planning ».")
                        else:
                            col_cancel, col_move = st.columns(2)
                            with col_cancel:
                                if st.button("Préparer l’annulation", key=f"secretary_cancel_{selected_item['appointment_id']}", use_container_width=True):
                                    change = secretary_request_change(
                                        user,
                                        "cancel",
                                        selected_item["appointment_id"],
                                    )
                                    if change.get("ok"):
                                        st.session_state.secretary_pending_action = change["pending"]
                                    else:
                                        st.error(change.get("error", "Annulation impossible."))
                            with col_move:
                                free_slots = [
                                    item for item in planning_items
                                    if item["status"] == "free"
                                    and item["doctor_id"] == selected_item["doctor_id"]
                                ]
                                if free_slots:
                                    move_labels = {
                                        f"Créneau n° {item['slot_id']} — {french_date(item['start_at'][:10])} {item['start_at'][11:16]} — {item['doctor_name']}"
                                        : item for item in free_slots
                                    }
                                    move_label = st.selectbox("Nouveau créneau", list(move_labels), key="secretary_move_target")
                                    if st.button("Préparer le déplacement", key=f"secretary_move_{selected_item['appointment_id']}", use_container_width=True):
                                        target_item = move_labels[move_label]
                                        change = secretary_request_change(
                                            user,
                                            "reschedule",
                                            selected_item["appointment_id"],
                                            target_item["slot_id"],
                                        )
                                        if change.get("ok"):
                                            st.session_state.secretary_pending_action = change["pending"]
                                        else:
                                            st.error(change.get("error", "Déplacement impossible."))
                                else:
                                    st.info("Affichez des créneaux libres du même médecin pour préparer un déplacement.")

                    if st.button("Préparer l’export CSV", key="prepare_secretary_export"):
                        from src.tools.secretary import export_secretary_planning

                        exported = export_secretary_planning(
                            user,
                            date_from=planning_result["date_from"],
                            date_to=planning_result["date_to"],
                            doctor_id=planning_result.get("doctor_id"),
                            specialty=planning_result.get("specialty"),
                            status=planning_result.get("status_filter", "all"),
                        )
                        if exported.get("ok"):
                            st.session_state.secretary_planning_export = exported
                        else:
                            st.error(exported.get("error", "Export impossible."))
                    export_result = st.session_state.get("secretary_planning_export")
                    if export_result:
                        st.download_button(
                            "Télécharger le planning filtré (CSV)",
                            data=export_result["csv"].encode("utf-8-sig"),
                            file_name=export_result["filename"],
                            mime="text/csv",
                            key="download_secretary_planning",
                            use_container_width=True,
                        )

            pending_action = st.session_state.get("secretary_pending_action")
            if pending_action:
                if pending_action["action"] == "book":
                    detail = f"réserver le créneau n° {pending_action['slot_id']} au patient n° {pending_action['patient_id']}"
                elif pending_action["action"] == "cancel":
                    detail = f"annuler le rendez-vous n° {pending_action['appointment_id']}"
                else:
                    detail = f"déplacer le rendez-vous n° {pending_action['appointment_id']} vers le créneau n° {pending_action['new_slot_id']}"
                st.warning(f"Confirmez-vous l’action : {detail} ?")
                confirm_col, decline_col = st.columns(2)
                if confirm_col.button("Confirmer l’action", key="confirm_secretary_action"):
                    if pending_action["action"] == "book":
                        outcome = secretary_book_appointment(
                            user,
                            slot_id=pending_action["slot_id"],
                            patient_id=pending_action["patient_id"],
                            reason=pending_action["reason"],
                        )
                    else:
                        outcome = secretary_execute_change(user, pending_action)
                    if outcome.get("ok"):
                        update_after_confirmation(st.session_state.dialogue_context, pending_action, outcome)
                        save_active_context(user)
                        refreshed = get_secretary_planning(
                            user,
                            date_from=planning_result.get("date_from"),
                            date_to=planning_result.get("date_to"),
                            doctor_id=planning_result.get("doctor_id"),
                            specialty=planning_result.get("specialty"),
                            status=planning_result.get("status_filter", "all"),
                        )
                        st.session_state.secretary_planning_data = refreshed
                        st.session_state.secretary_pending_action = None
                        st.session_state.clear_planning_selection = True
                        if pending_action["action"] == "book":
                            st.session_state.secretary_action_message = f"Réservation confirmée (rendez-vous n° {outcome['appointment_id']})."
                        else:
                            st.session_state.secretary_action_message = outcome.get("message", "Modification confirmée.")
                        st.rerun()
                    st.error(outcome.get("error", "Action impossible."))
                if decline_col.button("Abandonner", key="decline_secretary_action"):
                    st.session_state.secretary_pending_action = None
                    st.info("Action abandonnée.")
            if st.session_state.get("secretary_action_message"):
                st.success(st.session_state.pop("secretary_action_message"))
        with patients_tab:
            from src.tools.secretary import search_patients

            st.subheader("Rechercher un patient")
            st.caption("Cherchez par nom ou par téléphone. Les dossiers médicaux ne sont pas affichés ici.")
            with st.form("secretary_patient_search", clear_on_submit=False):
                patient_query = st.text_input("Nom ou téléphone", placeholder="Ex. Amine ou 0600 000 000")
                search_clicked = st.form_submit_button("Rechercher", use_container_width=True)
            if search_clicked:
                st.session_state.secretary_patient_results = search_patients(user, patient_query)
                update_from_tool(
                    st.session_state.dialogue_context,
                    user,
                    "search_patients",
                    {"query": patient_query},
                    st.session_state.secretary_patient_results,
                )
                save_active_context(user)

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
                            if st.button("Choisir pour le planning", key=f"select_patient_{patient['patient_id']}"):
                                st.session_state.secretary_selected_patient = {
                                    "patient_id": patient["patient_id"],
                                    "full_name": patient["full_name"],
                                }
                                st.success("Patient choisi pour la prochaine réservation.")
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
            from src.tools.secretary import get_secretary_reminders

            st.subheader("Rendez-vous à rappeler demain")
            st.caption("Aucun message n’est envoyé. Copiez le texte pour contacter le patient par votre canal habituel.")
            if st.button("Actualiser la liste des rappels", key="refresh_secretary_reminders"):
                st.session_state.secretary_reminders = get_secretary_reminders(user)
            reminders_result = st.session_state.get("secretary_reminders")
            if reminders_result:
                if not reminders_result.get("ok"):
                    st.error(reminders_result.get("error", "Impossible de charger les rappels."))
                elif not reminders_result.get("items"):
                    st.info(f"Aucun rendez-vous à rappeler le {french_date(reminders_result['date'])}.")
                else:
                    st.caption(f"{len(reminders_result['items'])} rendez-vous — {french_date(reminders_result['date'])}")
                    for reminder in reminders_result["items"]:
                        appointment_time = reminder["start_at"][11:16]
                        with st.container(border=True):
                            st.markdown(f"**{reminder['patient_name']}** — {reminder['phone']}")
                            st.write(
                                f"Rendez-vous à {appointment_time} avec {reminder['doctor_name']} "
                                f"({reminder['specialty']})."
                            )
                            message = (
                                f"Bonjour {reminder['patient_name']}, nous vous rappelons votre rendez-vous "
                                f"demain à {appointment_time} avec {reminder['doctor_name']} à la Clinique Al Amal."
                            )
                            st.code(message, language=None)
        report_col = None
        chat_col = st.container()
    elif user["role"] == "medecin":
        st.markdown(
            '<div class="doctor-heading"><h2>Espace médecin</h2>'
            '<p>Assistant clinique, agenda et compte rendu dicté</p></div>',
            unsafe_allow_html=True,
        )
        chat_col, report_col = st.columns([1.18, 1], gap="large")
    elif user["role"] == "patient":
        from src.ui.patient import render_patient
        report_col = None
        chat_col = render_patient(user)
    else:
        report_col = None
        chat_col = st.container()
    
    with chat_col:
        if "messages" not in st.session_state: st.session_state.messages = []
        if not st.session_state.messages and "quick" not in st.session_state:
            st.write("Bonjour Écrivez votre question en bas, ou choisissez-en une dans le menu à gauche.")
        for item in st.session_state.messages:
            with st.chat_message(item["role"]): st.markdown(item["content"])
        typed = st.chat_input("Posez une question ou demandez un rendez-vous")
        prompt = st.session_state.pop("quick", None) or typed
        if prompt:
            from src.tools.conversations import append_message
            stored = append_message(user, st.session_state.current_conversation_id, "user", prompt)
            if not stored.get("ok"):
                st.error(stored.get("error", "Impossible d’enregistrer le message."))
            else:
                st.session_state.conversation_title = stored["title"]
                previous_messages = list(st.session_state.messages)
                st.session_state.messages.append({"role":"user","content":prompt})
                with st.chat_message("user"): st.markdown(prompt)
                with st.chat_message("assistant"):
                    with skeleton():
                        result = run_agent(
                            user, prompt, stream_final=False, history=previous_messages,
                            context=st.session_state.dialogue_context,
                        )
                        answer = result.get("answer") or ("Une confirmation est nécessaire." if result.get("pending") else result.get("error", "Aucune réponse."))
                        st.markdown(answer)
                        saved_answer = append_message(
                            user, st.session_state.current_conversation_id, "assistant", answer
                        )
                st.divider()
            if "messages" not in st.session_state: st.session_state.messages = []
            if not st.session_state.messages and "quick" not in st.session_state:
                st.write("Bonjour 👋 Écrivez votre question en bas, ou choisissez-en une dans le menu à gauche.")
            for item in st.session_state.messages:
                with st.chat_message(item["role"]):
                    content = item["content"]
                    if item["role"] == "assistant" and re.search(r"\[[^\[\]\n]+,\s*[^\[\]\n]+\]", content):
                        content = format_document_answer(content)
                    st.markdown(content)
            typed = st.chat_input("Posez une question ou demandez un rendez-vous")
            prompt = st.session_state.pop("quick", None) or typed
            if prompt:
                from src.tools.conversations import append_message
                stored = append_message(user, st.session_state.current_conversation_id, "user", prompt)
                if not stored.get("ok"):
                    st.error(stored.get("error", "Impossible d’enregistrer le message."))
                else:
                    st.session_state.conversation_title = stored["title"]
                    previous_messages = list(st.session_state.messages)
                    st.session_state.messages.append({"role":"user","content":prompt})
                    with st.chat_message("user"): st.markdown(prompt)
                    with st.chat_message("assistant"):
                        with skeleton():
                            result = run_agent(
                                user, prompt, stream_final=False, history=previous_messages,
                                context=st.session_state.dialogue_context,
                            )
                            answer = result.get("answer") or ("Une confirmation est nécessaire." if result.get("pending") else result.get("error", "Aucune réponse."))
                            if result.get("sources"):
                                answer = format_document_answer(answer, result["sources"])
                            st.markdown(answer)
                            saved_answer = append_message(
                                user, st.session_state.current_conversation_id, "assistant", answer
                            )
                            if saved_answer.get("ok"):
                                st.session_state.messages.append({"role":"assistant","content":answer})
                            else:
                                st.error(saved_answer.get("error", "Impossible d’enregistrer la réponse."))
                            save_active_context(user)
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
                    update_after_confirmation(st.session_state.dialogue_context, pending, outcome)
                    message = outcome.get("message", outcome.get("error", "Action terminée"))
                    from src.tools.conversations import append_message
                    appended = append_message(user, st.session_state.current_conversation_id, "assistant", message)
                    if appended.get("ok"):
                        st.session_state.messages.append({"role": "assistant", "content": message})
                    save_active_context(user)
                    del st.session_state.pending_action
                    st.rerun()
                if col2.button("Ne pas confirmer", key="decline_change"):
                    st.session_state.dialogue_context["pending_detail"] = None
                    save_active_context(user)
                    del st.session_state.pending_action
                    st.info("Action abandonnée.")
    if user["role"] == "medecin":
        with report_col:
            st.markdown('<div class="doctor-section-title">Compte rendu dicté</div>', unsafe_allow_html=True)
            st.caption("Importez ou enregistrez une dictée, corrigez la transcription, puis validez les champs.")
            st.markdown('<div class="doctor-step">01 · Ajouter une dictée</div>', unsafe_allow_html=True)
            audio_col, recording_col = st.columns(2, gap="small")
            with audio_col:
                audio = st.file_uploader("Importer un fichier", type=["wav","mp3","m4a","webm"], key="report_audio_upload")
            with recording_col:
                recorded_audio = st.audio_input("Enregistrer", key="report_audio_recording")
            if st.button("Transcrire l'audio", use_container_width=True) and (audio or recorded_audio):
                from src.audio.transcribe import transcribe
                try:
                    audio_source = recorded_audio or audio
                    st.session_state.transcript = transcribe(audio_source.getvalue())
                    st.session_state.report_json = None
                    st.session_state.report_request_key = None
                except ValueError as exc:
                    st.error(str(exc))
            st.markdown('<div class="doctor-step">02 · Relire la transcription</div>', unsafe_allow_html=True)
            transcript = st.text_area("Transcription modifiable", value=st.session_state.get("transcript", ""), height=160)
            structure_col, manual_col = st.columns(2, gap="small")
            with structure_col:
                structure_clicked = st.button("Structurer le compte rendu", use_container_width=True)
            with manual_col:
                manual_clicked = st.button("Saisir les champs manuellement", use_container_width=True)
            if structure_clicked and transcript.strip():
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
            if manual_clicked:
                st.session_state.report_json = {"motif": "", "examens": [], "suivi": None}
                st.session_state.report_manual = True
                st.session_state.report_request_key = None
            report = st.session_state.get("report_json")
            if report is not None:
                st.markdown('<div class="doctor-step">03 · Vérifier et enregistrer</div>', unsafe_allow_html=True)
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
