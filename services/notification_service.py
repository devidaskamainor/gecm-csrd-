from database.db_connection import query_all, query_one, execute_write


def create_notification(user_id, title, message, application_id=None):
    return execute_write(
        """
        INSERT INTO notifications (user_id, application_id, title, message)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, application_id, title, message),
    )


def get_user_notifications(user_id, limit=15):
    return query_all(
        """
        SELECT n.id, n.application_id, n.title, n.message, n.is_read, n.created_at,
               da.application_uid
        FROM notifications n
        LEFT JOIN document_applications da ON da.id = n.application_id
        WHERE n.user_id = %s
        ORDER BY n.created_at DESC
        LIMIT %s
        """,
        (user_id, limit),
    )


def get_unread_count(user_id):
    row = query_one(
        "SELECT COUNT(*) AS cnt FROM notifications WHERE user_id = %s AND is_read = 0",
        (user_id,),
    )
    return row["cnt"] if row else 0


def mark_all_read(user_id):
    execute_write("UPDATE notifications SET is_read = 1 WHERE user_id = %s AND is_read = 0", (user_id,))


def mark_one_read(notification_id, user_id):
    execute_write(
        "UPDATE notifications SET is_read = 1 WHERE id = %s AND user_id = %s",
        (notification_id, user_id),
    )
