"""Interface Streamlit de Medi AI."""
from contextlib import nullcontext
import re
import streamlit as st
from src.db.seed import seed
from src.security.auth import authenticate
from src.agent.loop import run_agent
from src.agent.presentation import format_document_answer
from src.tools.appointments import execute_change


def activate_conversation(user, conversation_id):
    """Charge un fil détenu et retire les confirmations de l’ancien fil."""
    from src.agent.context import ensure_context
    from src.tools.conversations import open_conversation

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
        from src.tools.conversations import save_context
        save_context(user, conversation["id"], st.session_state.dialogue_context)
    st.session_state.pending_action = None
    st.session_state.secretary_pending_action = None
    st.session_state.pop("conversation_pending_delete", None)
    st.session_state.pop("secretary_selected_patient", None)
    return {"ok": True}


def start_conversation(user):
    """Crée un fil vide pour la session courante et l’active."""
    from src.tools.conversations import create_conversation

    result = create_conversation(user)
    if not result.get("ok"):
        return result
    return activate_conversation(user, result["conversation_id"])


def save_active_context(user):
    """Enregistre le contexte de dialogue dans le fil actuellement ouvert."""
    from src.tools.conversations import save_context

    conversation_id = st.session_state.get("current_conversation_id")
    if conversation_id is None:
        return {"ok": False, "error": "Aucune conversation active"}
    return save_context(user, conversation_id, st.session_state.dialogue_context)


def rename_active_conversation(user, title_key):
    """Renomme le fil courant depuis le champ soumis dans la barre latérale."""
    from src.tools.conversations import rename_conversation

    conversation_id = st.session_state.get("current_conversation_id")
    title = st.session_state.get(title_key, "")
    result = rename_conversation(user, conversation_id, title)
    if result.get("ok"):
        st.session_state.conversation_title = result["title"]
        st.session_state.conversation_rename_feedback = "Titre mis à jour."
    else:
        st.session_state.conversation_rename_feedback = result.get("error", "Impossible de renommer la conversation.")


def leave_conversation_if_active(conversation_id):
    """Détache la session du fil déplacé hors de la liste active."""
    if st.session_state.get("current_conversation_id") != conversation_id:
        return
    st.session_state.current_conversation_id = None
    st.session_state.conversation_owner_id = None
    st.session_state.messages = []
    st.session_state.dialogue_context = None
    st.session_state.pending_action = None
    st.session_state.secretary_pending_action = None


def render_conversation_sidebar(user):
    """Affiche l’historique de conversations dans la page Assistant."""
    from src.tools.conversations import list_conversations

    with st.sidebar:
        if user["role"] == "secretaire":
            if st.button("← Espace secrétaire", key="back_to_secretary", use_container_width=True):
                st.session_state.secretary_page = "workspace"
                st.rerun()
        st.subheader("Conversations")
        if st.button("Nouvelle conversation", key="new_conversation", use_container_width=True):
            created = start_conversation(user)
            if created.get("ok"):
                st.rerun()
            st.error(created.get("error", "Impossible de créer la conversation."))

        active = list_conversations(user, section="active")
        visible_active = [item for item in active.get("items", []) if item.get("message_count", 0) > 0]
        if not active.get("ok"):
            st.error(active.get("error", "Impossible de charger les conversations."))
        elif not visible_active:
            st.caption("Vos conversations apparaîtront ici après votre premier message.")
        for conversation in visible_active:
            updated = conversation["updated_at"]
            date_label = f"{french_date(updated[:10])} · {updated[11:16]}"
            if st.button(
                conversation["title"],
                key=f"open_conversation_{conversation['id']}",
                use_container_width=True,
                type="primary" if conversation["id"] == st.session_state.current_conversation_id else "secondary",
            ):
                opened = activate_conversation(user, conversation["id"])
                if opened.get("ok"):
                    st.rerun()
                st.error(opened.get("error", "Impossible d’ouvrir cette conversation."))
            st.caption(date_label)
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
            archived = list_conversations(user, section="archive")
            if not archived.get("ok"):
                st.error(archived.get("error", "Impossible de charger les archives."))
            elif not archived.get("items"):
                st.caption("Aucune conversation archivée.")
            else:
                for conversation in archived["items"]:
                    if st.button(
                        conversation["title"],
                        key=f"open_archived_conversation_{conversation['id']}",
                        use_container_width=True,
                    ):
                        outcome = unarchive_conversation(user, conversation["id"])
                        if outcome.get("ok"):
                            activated = activate_conversation(user, conversation["id"])
                            if activated.get("ok"):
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
            trashed = list_conversations(user, section="trash")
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
                            activated = activate_conversation(user, conversation["id"])
                            if activated.get("ok") and user["role"] == "secretaire":
                                st.session_state.secretary_page = "assistant"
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
            if pending_delete.get("kind") == "all":
                st.warning("Confirmez-vous la suppression définitive de toutes les conversations de la corbeille ? Les messages et contextes seront effacés.")
            else:
                st.warning("Confirmez-vous la suppression définitive de cette conversation ? Ses messages et son contexte seront effacés.")
            confirm_col, cancel_col = st.columns(2)
            if confirm_col.button("Confirmer la suppression", key="confirm_conversation_delete", use_container_width=True):
                if pending_delete.get("kind") == "all":
                    outcome = empty_trash(user)
                else:
                    outcome = delete_conversation_permanently(user, pending_delete["id"])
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
            st.text_input(
                "Renommer la conversation",
                key=rename_key,
                placeholder=st.session_state.get("conversation_title", ""),
                max_chars=120,
            )
            st.form_submit_button(
                "Renommer",
                on_click=rename_active_conversation,
                args=(user, rename_key),
                use_container_width=True,
            )
        rename_feedback = st.session_state.pop("conversation_rename_feedback", None)
        if rename_feedback:
            st.success(rename_feedback) if rename_feedback == "Titre mis à jour." else st.error(rename_feedback)
        st.divider()
        if st.button("Se déconnecter", key="assistant_logout", use_container_width=True):
            st.session_state.clear()
            st.rerun()

def french_date(value):
    """Formate une date ISO en français sans dépendre de la locale système."""
    from datetime import datetime

    parsed = datetime.fromisoformat(value)
    weekdays = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    months = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    return f"{weekdays[parsed.weekday()]} {parsed.day} {months[parsed.month - 1]} {parsed.year}"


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
    from src.agent.context import confirmation_summary, ensure_context, update_after_confirmation, update_from_tool
    from src.tools.conversations import (
        archive_conversation,
        delete_conversation_permanently,
        empty_trash,
        list_conversations,
        restore_conversation,
        trash_conversation,
        unarchive_conversation,
    )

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
    examples = {
        "secretaire": ["Montre les rendez-vous", "Recherche le patient Amine Exemple", "Quels créneaux sont disponibles ?"],
    }
    if user["role"] == "secretaire":
        st.session_state.setdefault("secretary_page", "workspace")
    is_secretary_workspace = (
        user["role"] == "secretaire"
        and st.session_state.get("secretary_page", "workspace") == "workspace"
    )
    if is_secretary_workspace:
        with st.sidebar:
            if st.button("Se déconnecter", key="workspace_logout", use_container_width=True):
                st.session_state.clear()
                st.rerun()
    else:
        render_conversation_sidebar(user)
    secretary_assistant_tab = None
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
                            {
                                "Heure": row["start_at"][11:16],
                                "Patient": row["patient_name"],
                                "Médecin": row["doctor_name"],
                                "Spécialité": row["specialty"],
                                "ID RDV": row["appointment_id"],
                            }
                            for row in dashboard["appointments_today"]
                        ]
                        st.dataframe(rows, hide_index=True, use_container_width=True)
                    else:
                        st.info("Aucun rendez-vous prévu aujourd'hui.")
                with right:
                    st.markdown("#### Occupation par médecin — 7 jours")
                    if dashboard["occupancy_by_doctor"]:
                        rows = [
                            {
                                "Médecin": row["doctor_name"],
                                "Spécialité": row["specialty"],
                                "Réservés / total": f"{row['booked_slots']} / {row['total_slots']}",
                                "Occupation": f"{row['occupancy_percent']:.1f} %" if row["total_slots"] else "Aucun créneau",
                            }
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
                        {
                            "Date et heure": f"{french_date(row['start_at'][:10])} {row['start_at'][11:16]}",
                            "Patient": row["patient_name"],
                            "Médecin": row["doctor_name"],
                            "Spécialité": row["specialty"],
                            "ID RDV": row["appointment_id"],
                        }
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
                                free_slots = [item for item in planning_items if item["status"] == "free"]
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
                                    st.info("Affichez aussi les créneaux libres dans les filtres pour préparer un déplacement.")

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
                summary = confirmation_summary(st.session_state.dialogue_context, user, pending_action)
                st.warning(f"Confirmez-vous l’action : {summary} ?")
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
    if not is_secretary_workspace:
        if "messages" not in st.session_state: st.session_state.messages = []
        chat_container = nullcontext()
        with chat_container:
            if user["role"] == "secretaire" and not st.session_state.messages:
                st.subheader("Assistant secrétaire")
                st.caption("Posez une question sur les rendez-vous, les patients ou les documents de la clinique.")
                suggestion_columns = st.columns(3)
                for index, question in enumerate(examples["secretaire"]):
                    if suggestion_columns[index].button(
                        question,
                        key=f"assistant_suggestion_{index}",
                        use_container_width=True,
                    ):
                        st.session_state.quick = question
                        st.rerun()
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
                        with st.spinner("Medi AI réfléchit…"):
                            result = run_agent(
                                user,
                                prompt,
                                stream_final=True,
                                history=previous_messages,
                                context=st.session_state.dialogue_context,
                            )
                            if result.get("stream"):
                                if result.get("response_kind") == "document":
                                    raw_answer = "".join(result["stream"])
                                    answer = format_document_answer(raw_answer, result.get("sources"))
                                    st.markdown(answer)
                                else:
                                    answer = st.write_stream(result["stream"])
                            else:
                                answer = result.get("answer") or ("Une confirmation est nécessaire." if result.get("pending") else result.get("error", "Aucune réponse."))
                                if result.get("response_kind") == "document":
                                    answer = format_document_answer(answer, result.get("sources"))
                                st.markdown(answer)
                            assistant_saved = append_message(
                                user, st.session_state.current_conversation_id, "assistant", answer
                            )
                            if assistant_saved.get("ok"):
                                st.session_state.messages.append({"role":"assistant","content":answer})
                            else:
                                st.error(assistant_saved.get("error", "Impossible d’enregistrer la réponse."))
                            saved_context = save_active_context(user)
                            if not saved_context.get("ok"):
                                st.error(saved_context.get("error", "Impossible d’enregistrer le contexte."))
                            if result.get("pending"):
                                st.session_state.pending_action = result["pending"]
            if st.session_state.get("pending_action"):
                summary = confirmation_summary(st.session_state.dialogue_context, user, st.session_state.pending_action)
                st.warning(f"Confirmez-vous cette modification : {summary} ?")
                col1, col2 = st.columns(2)
                if col1.button("Confirmer", key="confirm_change"):
                    outcome = execute_change(user, st.session_state.pending_action)
                    update_after_confirmation(st.session_state.dialogue_context, st.session_state.pending_action, outcome)
                    message = outcome.get("message", outcome.get("error", "Action terminée"))
                    from src.tools.conversations import append_message
                    appended = append_message(user, st.session_state.current_conversation_id, "assistant", message)
                    if appended.get("ok"):
                        st.session_state.messages.append({"role":"assistant","content":message})
                    save_active_context(user)
                    del st.session_state.pending_action
                    st.rerun()
                if col2.button("Annuler", key="decline_change"):
                    st.session_state.dialogue_context["pending_detail"] = None
                    save_active_context(user)
                    del st.session_state.pending_action
                    st.info("Action abandonnée.")
    if user["role"] == "medecin":
        st.divider()
        st.subheader("Compte rendu dicté")
        st.caption("Enregistrez ou importez un audio, relisez la transcription, puis validez le compte rendu.")
        recorded_audio = st.audio_input("Enregistrer un audio", key="report_audio_input")
        uploaded_audio = st.file_uploader("Importer un audio", type=["wav","mp3","m4a","webm"])
        audio = recorded_audio or uploaded_audio
        if st.button("Transcrire", disabled=audio is None):
            from src.audio.transcribe import transcribe
            st.session_state.pop("report_json", None)
            st.session_state.pop("report_saved", None)
            try:
                st.session_state.transcript = transcribe(audio.getvalue())
            except ValueError as exc:
                st.session_state.pop("transcript", None)
                st.error(str(exc))
        transcript = st.text_area("Transcription modifiable", value=st.session_state.get("transcript", ""), height=160)
        if st.button("Structurer le compte rendu", disabled=not transcript.strip()):
            from src.audio.structure import structure_report
            st.session_state.pop("report_json", None)
            st.session_state.pop("report_saved", None)
            try:
                with st.spinner("Vérification et structuration en cours…"):
                    st.session_state.report_json = structure_report(transcript).model_dump()
                    st.session_state.report_version = st.session_state.get("report_version", 0) + 1
            except ValueError as exc:
                st.error(str(exc))
            except Exception as exc:
                st.error(f"Impossible de structurer ce compte rendu ({type(exc).__name__}). Corrigez la transcription ou réessayez.")
        if st.session_state.get("report_saved"):
            st.success("Compte rendu enregistré.")
        if st.session_state.get("report_json"):
            report = st.session_state.report_json
            version = st.session_state.get("report_version", 0)
            with st.form("save_report"):
                motif = st.text_input("Motif", value=report.get("motif", ""), key=f"report_motif_{version}")
                exams = []
                for index, exam in enumerate(report.get("examens", [])):
                    st.markdown(f"**Examen {index + 1}**")
                    name = st.text_input("Nom", value=exam.get("nom", ""), key=f"report_exam_name_{version}_{index}")
                    result = st.text_input("Résultat", value=exam.get("resultat") or "", key=f"report_exam_result_{version}_{index}")
                    exams.append({"nom": name, "resultat": result or None})
                follow_up = st.text_area("Suivi", value=report.get("suivi") or "", key=f"report_follow_up_{version}")
                patient_id = st.number_input("ID patient", min_value=1, step=1, key=f"report_patient_{version}")
                save = st.form_submit_button("Valider et enregistrer")
            if save:
                from src.audio.schemas import Report
                from src.tools.records import save_report
                try:
                    validated = Report.model_validate({"motif": motif, "examens": exams, "suivi": follow_up or None})
                    outcome = save_report(user, int(patient_id), validated)
                    if outcome.get("ok"):
                        st.session_state.report_saved = True
                        st.session_state.pop("report_json", None)
                        st.session_state.pop("transcript", None)
                        st.rerun()
                    st.error(outcome.get("error", "Échec de l'enregistrement."))
                except ValueError as exc:
                    st.error(f"Corrigez les champs du compte rendu : {exc}")
