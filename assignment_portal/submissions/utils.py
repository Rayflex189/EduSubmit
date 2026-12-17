from django.utils import timezone
from datetime import timedelta
from .models import UserActivity, DailyReward


def log_activity(user, activity_type, description="", points=10):
    """Record an activity and award points."""
    activity = UserActivity.objects.create(
        user=user,
        activity_type=activity_type,
        description=description,
        points=points,
    )
    # Also award daily login bonus if not yet claimed today
    if activity_type == 'login':
        award_daily_bonus(user)
    return activity


def award_daily_bonus(user):
    """Give a daily reward once per calendar day, tracking streak."""
    today = timezone.now().date()
    if DailyReward.objects.filter(user=user, date=today).exists():
        return None

    yesterday = today - timedelta(days=1)
    prev = DailyReward.objects.filter(user=user, date=yesterday).first()
    streak = prev.streak + 1 if prev else 1

    # Bonus points scale with streak (capped at 7)
    points = 50 + min(streak - 1, 6) * 10

    reward = DailyReward.objects.create(
        user=user,
        date=today,
        points=points,
        streak=streak,
    )
    UserActivity.objects.create(
        user=user,
        activity_type='daily_bonus',
        description=f'Daily check-in streak {streak} (+{points} pts)',
        points=points,
    )
    return reward


def get_stats_for_user(user):
    """Return summary stats: total points, streak, activities per day, etc."""
    today = timezone.now().date()
    last_7 = [today - timedelta(days=i) for i in range(6, -1, -1)]

    activities = UserActivity.objects.filter(user=user)
    rewards = DailyReward.objects.filter(user=user)

    total_points = sum(a.points for a in activities) + sum(r.points for r in rewards)
    current_streak = rewards.first().streak if rewards else 0

    # Daily activity counts for chart
    daily_data = []
    for day in last_7:
        count = activities.filter(date=day).count()
        pts = sum(a.points for a in activities.filter(date=day))
        daily_data.append({
            'date': day.strftime('%a'),
            'full_date': day.strftime('%b %d'),
            'count': count,
            'points': pts,
        })

    # Breakdown by activity type
    type_breakdown = {}
    for a in activities:
        type_breakdown[a.activity_type] = type_breakdown.get(a.activity_type, 0) + 1

    return {
        'total_points': total_points,
        'current_streak': current_streak,
        'daily_data': daily_data,
        'type_breakdown': type_breakdown,
        'total_activities': activities.count(),
        'claimed_today': DailyReward.objects.filter(user=user, date=today).exists(),
    }