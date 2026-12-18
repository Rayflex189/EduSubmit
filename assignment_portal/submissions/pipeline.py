from django.contrib.auth import get_user_model
from social_core.exceptions import AuthFailed

UserProfile = get_user_model()


def create_user_with_profile(strategy, details, backend, user=None, *args, **kwargs):
    """
    Create only UserProfile from Google details.
    Student/Lecturer profiles are created later in /social-onboarding/.
    """
    if user:
        return {'user': user, 'is_new': False}

    email = (details.get('email') or '').strip().lower()
    if not email:
        raise AuthFailed(backend, 'Google did not provide an email address.')

    # Link existing account by email if one already exists
    existing = UserProfile.objects.filter(email__iexact=email).first()
    if existing:
        strategy.session_set('new_user_id', existing.id)
        return {'user': existing, 'is_new': False}

    # Unique username from email prefix
    base_username = email.split('@')[0][:30]
    username = base_username
    counter = 1
    while UserProfile.objects.filter(username=username).exists():
        username = f'{base_username}{counter}'
        counter += 1

    full_name = (details.get('fullname') or '').strip()
    if not full_name:
        first = (details.get('first_name') or '').strip()
        last = (details.get('last_name') or '').strip()
        full_name = f'{first} {last}'.strip() or username

    user = UserProfile.objects.create_user(
        username=username,
        email=email,
        password=strategy.random_string(32),
        full_name=full_name,
        user_type='pending',  # must complete onboarding
    )

    strategy.session_set('new_user_id', user.id)
    return {'user': user, 'is_new': True}