from .models import Notification


def notifications_processor(request):
    if request.user.is_authenticated:
        unread_qs = request.user.notifications.filter(is_read=False).select_related('sender')
        return {
            'unread_notifications': unread_qs[:8],
            'unread_notifications_count': unread_qs.count(),
        }
    return {
        'unread_notifications': [],
        'unread_notifications_count': 0,
    }