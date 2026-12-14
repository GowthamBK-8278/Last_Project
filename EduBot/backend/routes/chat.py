import json

from flask import Blueprint, jsonify, request

from backend.ai.gemini_service import AIServiceUnavailableError, answer_student_question
from backend.services.security import get_authenticated_user, login_required
from database.db import get_db

chat = Blueprint("chat", __name__, url_prefix="/api")


def _build_title(text: str) -> str:
    cleaned = " ".join(text.strip().split())
    if len(cleaned) <= 52:
        return cleaned
    return cleaned[:49].rstrip() + "..."


@chat.route("/chat", methods=["POST"])
@login_required
def send_chat_message():
    """Handle a student question using DB context, RAG retrieval, and Gemini."""
    user = get_authenticated_user()
    data = request.get_json(silent=True) or {}

    question = str(data.get("message", "")).strip()
    conversation_id = data.get("conversation_id")

    if not question:
        return jsonify({
            "success": False,
            "message": "Please enter a question.",
        }), 400

    if len(question) > 2000:
        return jsonify({
            "success": False,
            "message": "Question is too long (maximum 2000 characters).",
        }), 400

    connection = get_db()
    created_new_conv = False
    try:
        if conversation_id is not None and conversation_id != "":
            try:
                conv_id = int(conversation_id)
            except (TypeError, ValueError):
                return jsonify({
                    "success": False,
                    "message": "Invalid conversation ID.",
                }), 400

            conv = connection.execute(
                "SELECT id, title FROM conversations WHERE id = ? AND user_id = ?",
                (conv_id, user["id"]),
            ).fetchone()
            if conv is None:
                return jsonify({
                    "success": False,
                    "message": "Conversation not found.",
                }), 404
        else:
            cursor = connection.execute(
                "INSERT INTO conversations (user_id, title) VALUES (?, ?)",
                (user["id"], _build_title(question)),
            )
            conv_id = cursor.lastrowid
            created_new_conv = True
            connection.commit()

        history_rows = connection.execute(
            """
            SELECT sender, content
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id DESC
            LIMIT 8
            """,
            (conv_id,),
        ).fetchall()
        history = [dict(r) for r in reversed(history_rows)]
    finally:
        connection.close()

    try:
        ai_result = answer_student_question(question, history=history)
    except AIServiceUnavailableError as err:
        if created_new_conv:
            cleanup = get_db()
            try:
                cleanup.execute("DELETE FROM conversations WHERE id = ?", (conv_id,))
                cleanup.commit()
            finally:
                cleanup.close()
        return jsonify({
            "success": False,
            "message": str(err),
        }), 503

    connection = get_db()
    try:
        connection.execute(
            """
            INSERT INTO messages (conversation_id, sender, content, sources_json)
            VALUES (?, 'user', ?, NULL)
            """,
            (conv_id, question),
        )
        sources_json = json.dumps(ai_result["sources"]) if ai_result["sources"] else None
        cursor = connection.execute(
            """
            INSERT INTO messages (conversation_id, sender, content, sources_json)
            VALUES (?, 'assistant', ?, ?)
            """,
            (conv_id, ai_result["answer"], sources_json),
        )
        assistant_msg_id = cursor.lastrowid

        connection.execute(
            "UPDATE conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (conv_id,),
        )
        connection.commit()

        conv_row = connection.execute(
            "SELECT id, title, updated_at FROM conversations WHERE id = ?",
            (conv_id,),
        ).fetchone()
        return jsonify({
            "success": True,
            "conversation": dict(conv_row),
            "reply": {
                "id": assistant_msg_id,
                "sender": "assistant",
                "content": ai_result["answer"],
                "sources": ai_result["sources"],
                "categories": ai_result["categories"],
            },
        })
    finally:
        connection.close()


@chat.route("/conversations", methods=["GET"])
@login_required
def list_conversations():
    """List conversations belonging to the authenticated user."""
    user = get_authenticated_user()
    connection = get_db()
    try:
        rows = connection.execute(
            """
            SELECT c.id, c.title, c.created_at, c.updated_at,
                   COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON c.id = m.conversation_id
            WHERE c.user_id = ?
            GROUP BY c.id
            ORDER BY c.updated_at DESC, c.id DESC
            """,
            (user["id"],),
        ).fetchall()
        return jsonify({
            "success": True,
            "data": [dict(row) for row in rows],
        })
    finally:
        connection.close()


@chat.route("/conversations/<int:conv_id>", methods=["GET"])
@login_required
def get_conversation(conv_id: int):
    """Fetch a single conversation and its ordered messages."""
    user = get_authenticated_user()
    connection = get_db()
    try:
        conv = connection.execute(
            "SELECT id, title, created_at, updated_at FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, user["id"]),
        ).fetchone()
        if conv is None:
            return jsonify({"success": False, "message": "Conversation not found."}), 404

        msgs = connection.execute(
            """
            SELECT id, sender, content, sources_json, created_at
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conv_id,),
        ).fetchall()

        formatted_msgs = []
        for msg in msgs:
            item = dict(msg)
            raw_sources = item.pop("sources_json", None)
            try:
                item["sources"] = json.loads(raw_sources) if raw_sources else []
            except json.JSONDecodeError:
                item["sources"] = []
            formatted_msgs.append(item)

        return jsonify({
            "success": True,
            "conversation": dict(conv),
            "messages": formatted_msgs,
        })
    finally:
        connection.close()


@chat.route("/conversations/<int:conv_id>", methods=["DELETE"])
@login_required
def delete_conversation(conv_id: int):
    """Delete a conversation and its messages."""
    user = get_authenticated_user()
    connection = get_db()
    try:
        cursor = connection.execute(
            "DELETE FROM conversations WHERE id = ? AND user_id = ?",
            (conv_id, user["id"]),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return jsonify({"success": False, "message": "Conversation not found."}), 404
        return jsonify({
            "success": True,
            "message": "Conversation deleted.",
        })
    finally:
        connection.close()
