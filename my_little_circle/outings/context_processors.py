from .models import Notification


def notifications(request):
    """Expose the unread count lazily: the query runs only if a template uses it."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {}

    def unread_count():
        return Notification.objects.filter(recipient=user, read_at__isnull=True).count()

    return {"unread_notification_count": unread_count}
