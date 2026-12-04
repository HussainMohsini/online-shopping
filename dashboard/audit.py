from .models import AdminActionLog


def log_admin_action(
    actor,
    action,
    *,
    obj=None,
    object_type="",
    object_id="",
    object_repr="",
    details="",
):
    """Persist an administrative action. Failures must not break the request."""
    if obj is not None:
        object_type = object_type or obj.__class__.__name__
        object_id = object_id or str(getattr(obj, "pk", "") or "")
        object_repr = object_repr or str(obj)[:255]
    try:
        return AdminActionLog.objects.create(
            actor=actor if getattr(actor, "is_authenticated", False) else None,
            action=action[:64],
            object_type=object_type[:64],
            object_id=str(object_id)[:64],
            object_repr=object_repr[:255],
            details=details or "",
        )
    except Exception:
        return None
