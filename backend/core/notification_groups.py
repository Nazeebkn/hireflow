def notification_group_name(role, user_id):
    normalized_role = str(role).lower()
    normalized_user_id = str(user_id)
    return f"notifications_{normalized_role}_{normalized_user_id}"
