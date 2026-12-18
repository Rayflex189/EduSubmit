from django.contrib import admin
from django.urls import path, include
from django.shortcuts import redirect
from django.contrib.auth import views as auth_views
from django.views.generic import TemplateView
from rest_framework.routers import DefaultRouter
from django.conf import settings
from django.conf.urls.static import static
import sys

# CRITICAL FIX: Import views from the submissions app
from submissions import views
from submissions.admin import LecturerAdminSite

urlpatterns = [
    path('admin/', admin.site.urls),
    
    # PWA assets
    path('manifest.json', TemplateView.as_view(template_name='submissions/manifest.json', content_type='application/json'), name='manifest_json'),
    path('sw.js', TemplateView.as_view(template_name='submissions/sw.js', content_type='application/javascript'), name='sw_js'),

    # Root + auth
    path('', lambda request: redirect('login')),
    path('register/', views.register, name='register'),
    path('login/', views.CustomLoginView.as_view(), name='login'),
    path('logout/', views.logout_view, name='logout'),

    # Profile completion
    path('complete_student_profile/', views.complete_student_profile, name='complete_student_profile'),
    path('complete_lecturer_profile/', views.complete_lecturer_profile, name='complete_lecturer_profile'),

    # Department lookup + faculty/department request flow
    path('api/departments/', views.department_list, name='api_departments'),
    path('request-faculty-department/', views.request_faculty_department, name='request_faculty_department'),

    # Student URLs
    path('student/dashboard/', views.student_dashboard, name='student_dashboard'),
    path('student/upload/', views.upload_assignment, name='upload_assignment'),
    path('student/courses/', views.student_courses, name='student_courses'),
    path('student/assignments/', views.student_assignments, name='student_assignments'),
    path('student/profile/', views.student_profile, name='student_profile'),
    path('statistics/', views.statistics_view, name='statistics'),
    path('statistics/claim-bonus/', views.claim_daily_bonus, name='claim_daily_bonus'),

    # Lecturer URLs
    path('lecturer/dashboard/', views.lecturer_dashboard, name='lecturer_dashboard'),
    path('lecturer/profile/', views.lecturer_profile, name='lecturer_profile'),
    path('lecturer/assignments/', views.lecturer_assignments, name='lecturer_assignments'),
    path('lecturer/grades/', views.lecturer_grades_report, name='lecturer_grades_report'),
    path('api/lecturer/grades-report/', views.lecturer_grades_report_api, name='lecturer_grades_report_api'),
    path('lecturer/courses/', views.lecturer_courses, name='lecturer_courses'),
    path('lecturer/grade/<int:assignment_id>/', views.grade_assignment, name='grade_assignment'),
    path('lecturer/students/', views.lecturer_students, name='lecturer_students'),
    path('lecturer/create-assignment/', views.create_assignment, name='create_assignment'),

    # Global tools
    path('search/', views.global_search, name='global_search'),
    path('reports/', views.reports_view, name='reports_view'),
    path('social-onboarding/', views.social_onboarding, name='social_onboarding'),
    path('auth/', include('social_django.urls', namespace='social')),
    path('notifications/poll/', views.notifications_poll, name='notifications_poll'),
    path('notifications/unread-count/', views.unread_notifications_count, name='unread_notifications_count'),
    path('notifications/', views.notifications_list, name='notifications_list'),
    path('notifications/read/<int:notification_id>/', views.mark_notification_read, name='mark_notification_read'),

    # Password reset
    path('password-reset/', auth_views.PasswordResetView.as_view(template_name='registration/password_reset_form.html'), name='password_reset'),
    path('password-reset/done/', auth_views.PasswordResetDoneView.as_view(template_name='registration/password_reset_done.html'), name='password_reset_done'),
    path('password-reset-confirm/<uidb64>/<token>/', auth_views.PasswordResetConfirmView.as_view(template_name='registration/password_reset_confirm.html'), name='password_reset_confirm'),
    path('password-reset-complete/', auth_views.PasswordResetCompleteView.as_view(template_name='registration/password_reset_complete.html'), name='password_reset_complete'),
]

# API Routing
router = DefaultRouter()
router.register('api/students', views.StudentViewSet, basename='api-student')
router.register('api/lecturers', views.LecturerViewSet, basename='api-lecturer')
urlpatterns += [
    path('', include(router.urls)),
]

# Lecturer Admin Sites (skip during migrations)
if 'makemigrations' not in sys.argv and 'migrate' not in sys.argv:
    try:
        from submissions.models import LecturerProfile
        from submissions.admin import register_lecturer_admin_models

        for lecturer in LecturerProfile.objects.all():
            lecturer_site = LecturerAdminSite(lecturer, name=f'lecturer_{lecturer.staff_id}')
            register_lecturer_admin_models(lecturer_site)
            urlpatterns.append(
                path(f'lecturer/{lecturer.staff_id}/admin/', lecturer_site.urls)
            )
    except Exception as e:
        print(f"Warning: Could not create lecturer admin URLs: {e}")

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

handler400 = 'submissions.views.custom_400'
handler403 = 'submissions.views.custom_403'
handler404 = 'submissions.views.custom_404'
handler500 = 'submissions.views.custom_500'