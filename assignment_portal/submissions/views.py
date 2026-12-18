from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.views import LoginView
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.views.decorators.http import require_POST
from django.utils import timezone
from django.db.models import Avg, Count, Q
from django.urls import reverse
import csv

from .forms import (
    UserRegistrationForm, StudentProfileForm, StudentProfileEditForm,
    LecturerProfileForm, AssignmentForm, SubmissionForm, GradeAssignmentForm,
    FacultyDepartmentRequestForm,
)
from .models import (
    UserProfile, StudentProfile, LecturerProfile,
    Assignment, Course, Faculty, Department, Level,
    AcademicSession, Semester, Submission, Grade, Notification,
    FacultyDepartmentRequest,
)
from .utils import log_activity, award_daily_bonus, get_stats_for_user


# ---------- Statistics & Rewards ----------
@login_required
def statistics_view(request):
    user = request.user
    stats = get_stats_for_user(user)

    # Claim daily bonus automatically on visit
    reward = None
    if not stats['claimed_today']:
        reward = award_daily_bonus(user)
        if reward:
            messages.success(
                request,
                f'🎉 Daily reward claimed! +{reward.points} points (Streak: {reward.streak} days)'
            )
            stats = get_stats_for_user(user)

    context = {
        'stats': stats,
        'reward': reward,
        'user': user,
    }
    return render(request, 'submissions/statistics.html', context)


@login_required
def claim_daily_bonus(request):
    """AJAX endpoint for claiming the daily bonus."""
    if request.method == 'POST':
        reward = award_daily_bonus(request.user)
        if reward:
            return JsonResponse({
                'success': True,
                'points': reward.points,
                'streak': reward.streak,
                'message': f'+{reward.points} points! Streak: {reward.streak} days'
            })
        return JsonResponse({'success': False, 'message': 'Already claimed today'})
    return JsonResponse({'success': False}, status=400)


# ---------- Utility Functions ----------
def is_student(user):
    return hasattr(user, 'student_profile')


def is_lecturer(user):
    return hasattr(user, 'lecturer_profile')


class CustomLoginView(LoginView):
    template_name = 'registration/login.html'
    redirect_authenticated_user = True

    def get_success_url(self):
        user = self.request.user
        if hasattr(user, 'student_profile'):
            return '/student/dashboard/'
        elif hasattr(user, 'lecturer_profile'):
            return '/lecturer/dashboard/'
        elif user.is_superuser:
            return '/admin/'
        return '/'

    def form_valid(self, form):
        response = super().form_valid(form)

        # Remember me
        if not self.request.POST.get('remember'):
            self.request.session.set_expiry(0)
        else:
            self.request.session.set_expiry(1209600)

        # Log activity + trigger daily bonus
        log_activity(self.request.user, 'login', 'Logged in', points=10)

        messages.success(self.request, f'Welcome back, {self.request.user.full_name}!')
        return response

    def form_invalid(self, form):
        messages.error(self.request, 'Invalid username or password. Please try again.')
        return super().form_invalid(form)


# ---------- Lecturer Grades Report & Export ----------
@login_required
@user_passes_test(is_lecturer)
def lecturer_grades_report(request):
    lecturer = request.user.lecturer_profile
    courses = Course.objects.filter(lecturer=lecturer).select_related('department', 'level')

    course_id = request.GET.get('course', '')
    status_filter = request.GET.get('status', '')
    grade_filter = request.GET.get('grade', '')
    query = request.GET.get('q', '').strip()

    submissions = Submission.objects.filter(
        assignment__course__lecturer=lecturer
    ).select_related(
        'student__user', 'student__department', 'student__level',
        'assignment', 'assignment__course', 'grade_record', 'grade_record__graded_by'
    ).order_by('-date_uploaded')

    if course_id:
        submissions = submissions.filter(assignment__course_id=course_id)
    if status_filter:
        submissions = submissions.filter(status=status_filter)
    if grade_filter:
        submissions = submissions.filter(grade_record__grade=grade_filter)
    if query:
        submissions = submissions.filter(
            Q(student__user__full_name__icontains=query) |
            Q(student__matric_number__icontains=query) |
            Q(assignment__title__icontains=query) |
            Q(assignment__course__code__icontains=query)
        )

    total = submissions.count()
    graded_qs = submissions.filter(status='graded')
    graded_count = graded_qs.count()
    pending_count = submissions.filter(status__in=['pending', 'under_review']).count()
    returned_count = submissions.filter(status='returned').count()

    score_qs = Grade.objects.filter(submission__in=submissions)
    avg_score = score_qs.aggregate(avg=Avg('score'))['avg']
    avg_score = round(avg_score, 2) if avg_score is not None else None

    grade_distribution = Grade.objects.filter(
        submission__in=submissions
    ).values('grade').annotate(count=Count('id')).order_by('grade')

    export = request.GET.get('export', '').lower()
    if export == 'csv':
        return _export_grades_csv(submissions, lecturer)
    if export == 'excel':
        return _export_grades_excel(submissions, lecturer)

    context = {
        'lecturer': lecturer,
        'courses': courses,
        'submissions': submissions,
        'total': total,
        'graded_count': graded_count,
        'pending_count': pending_count,
        'returned_count': returned_count,
        'avg_score': avg_score,
        'grade_distribution': grade_distribution,
        'selected_course': course_id,
        'status_filter': status_filter,
        'grade_filter': grade_filter,
        'query': query,
    }
    return render(request, 'submissions/lecturer_grades_report.html', context)


def _export_grades_csv(submissions, lecturer):
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="grades_report.csv"'
    writer = csv.writer(response)

    writer.writerow([
        'Student Name', 'Matric Number', 'Department', 'Level',
        'Course Code', 'Course Title', 'Assignment',
        'Submission Date', 'Status', 'Grade', 'Score', 'Feedback',
        'Graded By', 'Graded Date'
    ])

    for sub in submissions:
        grade = getattr(sub, 'grade_record', None)
        writer.writerow([
            sub.student.user.full_name,
            sub.student.matric_number,
            sub.student.department.name if sub.student.department else '',
            sub.student.level.name if sub.student.level else '',
            sub.assignment.course.code,
            sub.assignment.course.title,
            sub.assignment.title,
            sub.date_uploaded.strftime('%Y-%m-%d %H:%M'),
            sub.get_status_display(),
            grade.grade if grade else '',
            grade.score if grade else '',
            (grade.feedback or '').replace('\n', ' ') if grade else '',
            grade.graded_by.user.full_name if grade and grade.graded_by else '',
            grade.graded_date.strftime('%Y-%m-%d %H:%M') if grade else '',
        ])

    return response


def _export_grades_excel(submissions, lecturer):
    response = HttpResponse(content_type='application/vnd.ms-excel')
    response['Content-Disposition'] = 'attachment; filename="grades_report.xls"'

    rows = [
        ['Student Name', 'Matric Number', 'Department', 'Level',
         'Course', 'Assignment', 'Status', 'Grade', 'Score',
         'Graded By', 'Graded Date']
    ]
    for sub in submissions:
        grade = getattr(sub, 'grade_record', None)
        rows.append([
            sub.student.user.full_name,
            sub.student.matric_number,
            sub.student.department.name if sub.student.department else '',
            sub.student.level.name if sub.student.level else '',
            f"{sub.assignment.course.code} - {sub.assignment.course.title}",
            sub.assignment.title,
            sub.get_status_display(),
            grade.grade if grade else '',
            str(grade.score) if grade else '',
            grade.graded_by.user.full_name if grade and grade.graded_by else '',
            grade.graded_date.strftime('%Y-%m-%d') if grade else '',
        ])

    html = '<html><head><meta charset="utf-8"></head><body><table border="1">'
    for row in rows:
        html += '<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>'
    html += '</table></body></html>'

    response.write(html)
    return response


@login_required
@user_passes_test(is_lecturer)
def lecturer_grades_report_api(request):
    lecturer = request.user.lecturer_profile
    submissions = Submission.objects.filter(
        assignment__course__lecturer=lecturer
    ).select_related(
        'student__user', 'student__department', 'student__level',
        'assignment', 'assignment__course', 'grade_record'
    )

    course_id = request.GET.get('course')
    status_filter = request.GET.get('status')
    grade_filter = request.GET.get('grade')

    if course_id:
        submissions = submissions.filter(assignment__course_id=course_id)
    if status_filter:
        submissions = submissions.filter(status=status_filter)
    if grade_filter:
        submissions = submissions.filter(grade_record__grade=grade_filter)

    data = []
    for sub in submissions:
        grade = getattr(sub, 'grade_record', None)
        data.append({
            'submission_id': sub.id,
            'student_name': sub.student.user.full_name,
            'matric_number': sub.student.matric_number,
            'department': sub.student.department.name if sub.student.department else '',
            'level': sub.student.level.name if sub.student.level else '',
            'course_code': sub.assignment.course.code,
            'course_title': sub.assignment.course.title,
            'assignment_title': sub.assignment.title,
            'submission_date': sub.date_uploaded.strftime('%Y-%m-%d %H:%M'),
            'status': sub.status,
            'status_display': sub.get_status_display(),
            'grade': grade.grade if grade else None,
            'score': float(grade.score) if grade else None,
            'feedback': grade.feedback if grade else None,
            'graded_by': grade.graded_by.user.full_name if grade and grade.graded_by else None,
            'graded_date': grade.graded_date.strftime('%Y-%m-%d %H:%M') if grade else None,
        })

    return JsonResponse({
        'count': len(data),
        'results': data,
    })


# ---------- Registration & Profile Completion ----------
def register(request):
    if request.user.is_authenticated:
        return redirect('login')

    if request.method == 'POST':
        user_type = request.POST.get('user_type', 'student')
        form = UserRegistrationForm(request.POST)

        if form.is_valid():
            user = form.save(commit=False)
            user.set_password(form.cleaned_data['password1'])
            user.save()

            request.session['new_user_id'] = user.id

            if user_type == 'lecturer':
                LecturerProfile.objects.create(
                    user=user,
                    staff_id=request.POST.get('staff_id', ''),
                    designation=request.POST.get('designation', ''),
                )
                return redirect('complete_lecturer_profile')
            else:
                StudentProfile.objects.create(
                    user=user,
                    matric_number=request.POST.get('matric_number', ''),
                    admission_year=request.POST.get('admission_year') or None,
                    phone_number=request.POST.get('phone_number', ''),
                )
                return redirect('complete_student_profile')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        form = UserRegistrationForm()

    return render(request, 'registration/register.html', {'form': form})



def department_list(request):
    faculty_id = request.GET.get('faculty')
    qs = Department.objects.all()
    if faculty_id:
        qs = qs.filter(faculty_id=faculty_id)
    data = [
        {'id': d.id, 'name': d.name, 'code': d.code, 'faculty_id': d.faculty_id}
        for d in qs.order_by('name')
    ]
    return JsonResponse({'departments': data})

def complete_lecturer_profile(request):
    # 1. Primary: new registration flow via session
    user_id = request.session.get('new_user_id')

    # 2. Fallback: logged-in Google user whose profile is not yet complete
    if not user_id and request.user.is_authenticated and hasattr(request.user, 'lecturer_profile'):
        user_id = request.user.id

    if not user_id:
        return redirect('register')

    user = get_object_or_404(UserProfile, id=user_id)

    # Guard: profile already complete → go to dashboard
    if user.lecturer_profile.department_id and user.lecturer_profile.designation:
        if request.user.is_authenticated and request.user.id == user.id:
            request.session.pop('new_user_id', None)
            return redirect('lecturer_dashboard')
        request.session.pop('new_user_id', None)
        messages.info(request, 'Your profile is already complete. Please log in.')
        return redirect('login')

    if request.method == 'POST':
        form = LecturerProfileForm(request.POST, instance=user.lecturer_profile)
        if form.is_valid():
            form.save()
            user.is_staff = True
            user.save()

            # Only log in fresh if the user was not already authenticated
            if not request.user.is_authenticated:
                login(request, user)

            request.session.pop('new_user_id', None)
            log_activity(user, 'profile_complete', 'Completed lecturer profile', points=25)
            messages.success(request, f'Welcome, {user.full_name}! Your profile is complete.')
            return redirect('lecturer_dashboard')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        form = LecturerProfileForm(instance=user.lecturer_profile)

    context = {
        'user': user,
        'form': form,
        'faculties': Faculty.objects.all(),
        'departments': Department.objects.all(),
    }
    return render(request, 'submissions/complete_lecturer_profile.html', context)

def complete_student_profile(request):
    # 1. Primary: new registration flow via session
    user_id = request.session.get('new_user_id')

    # 2. Fallback: logged-in Google user whose profile is not yet complete
    if not user_id and request.user.is_authenticated and hasattr(request.user, 'student_profile'):
        user_id = request.user.id

    if not user_id:
        return redirect('register')

    user = get_object_or_404(UserProfile, id=user_id)
    current_year = timezone.now().year
    years = [str(year) for year in range(current_year, current_year - 6, -1)]

    # Guard: profile already complete → go to dashboard
    if user.student_profile.department_id and user.student_profile.level_id:
        if request.user.is_authenticated and request.user.id == user.id:
            request.session.pop('new_user_id', None)
            return redirect('student_dashboard')
        request.session.pop('new_user_id', None)
        messages.info(request, 'Your profile is already complete. Please log in.')
        return redirect('login')

    if request.method == 'POST':
        form = StudentProfileForm(request.POST, instance=user.student_profile)
        if form.is_valid():
            form.save()

            # Only log in fresh if the user was not already authenticated
            if not request.user.is_authenticated:
                login(request, user)

            request.session.pop('new_user_id', None)
            log_activity(user, 'profile_complete', 'Completed student profile', points=25)
            messages.success(request, f'Welcome, {user.full_name}! Your profile is complete.')
            return redirect('student_dashboard')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        form = StudentProfileForm(instance=user.student_profile)

    context = {
        'user': user,
        'form': form,
        'faculties': Faculty.objects.all(),
        'departments': Department.objects.all(),
        'levels': Level.objects.all(),
        'years': years,
        'has_pending_dept_request': FacultyDepartmentRequest.objects.filter(
            student=user.student_profile,
            status='pending',
        ).exists(),
    }
    return render(request, 'submissions/complete_student_profile.html', context)

# ---------- Student Views ----------
def _get_student_active_courses(student):
    active_session = AcademicSession.objects.filter(is_active=True).first()
    active_semester = Semester.objects.filter(is_active=True).first()

    qs = Course.objects.filter(
        department=student.department,
        level=student.level,
        is_active=True
    ).select_related('lecturer__user', 'department', 'level', 'session', 'semester')

    if active_session and active_semester:
        filtered = qs.filter(session=active_session, semester=active_semester)
        if filtered.exists():
            return filtered
    return qs


@login_required
@user_passes_test(is_student)
def student_courses(request):
    student = request.user.student_profile
    courses = _get_student_active_courses(student).annotate(
        assignment_count=Count('assignments')
    ).order_by('code')

    active_session = AcademicSession.objects.filter(is_active=True).first()
    active_semester = Semester.objects.filter(is_active=True).first()

    return render(request, 'submissions/student_courses.html', {
        'student': student,
        'courses': courses,
        'active_session': active_session,
        'active_semester': active_semester,
    })


@login_required
@user_passes_test(is_student)
def student_dashboard(request):
    student = request.user.student_profile

    current_courses = _get_student_active_courses(student)

    submissions = Submission.objects.filter(
        student=student
    ).select_related('assignment__course', 'grade_record__graded_by__user')

    total_submissions = submissions.count()
    graded_submissions = submissions.filter(status='graded')
    graded_count = graded_submissions.count()
    pending_count = submissions.filter(status__in=['pending', 'under_review']).count()

    scores = [
        s.grade_record.score
        for s in graded_submissions
        if hasattr(s, 'grade_record') and s.grade_record
    ]
    average_score = round(sum(scores) / len(scores), 1) if scores else 'N/A'

    total_assignments_avail = Assignment.objects.filter(
        course__in=current_courses,
        session__is_active=True
    ).count()
    completion_percentage = (
        (total_submissions / total_assignments_avail * 100)
        if total_assignments_avail > 0 else 0
    )

    recent_submissions = submissions.order_by('-date_uploaded')[:5]

    context = {
        'student': student,
        'courses': current_courses,
        'total_assignments': total_submissions,
        'graded_assignments': graded_count,
        'pending_assignments': pending_count,
        'total_courses': current_courses.count(),
        'completion_percentage': round(completion_percentage),
        'average_grade': average_score,
        'recent_assignments': recent_submissions,
        'submission_rate': round(completion_percentage),
        'performance_data': bool(scores),
    }
    return render(request, 'submissions/student_dashboard.html', context)


@login_required
@user_passes_test(is_student)
def upload_assignment(request):
    student = request.user.student_profile

    current_courses = _get_student_active_courses(student)
    assignments = Assignment.objects.filter(
        course__in=current_courses,
        session__is_active=True,
        semester__is_active=True
    ).select_related('course')

    assignment_id = request.GET.get('assignment_id') or request.POST.get('assignment')
    selected_assignment = None
    if assignment_id:
        selected_assignment = get_object_or_404(
            Assignment, id=assignment_id, course__in=current_courses
        )

    if request.method == 'POST':
        form = SubmissionForm(request.POST, request.FILES)

        if not selected_assignment:
            messages.error(request, 'Please select an assignment before uploading.')
        elif form.is_valid():
            submission, created = Submission.objects.get_or_create(
                assignment=selected_assignment,
                student=student,
                defaults={'file': form.cleaned_data['file']}
            )
            if not created:
                submission.file = form.cleaned_data['file']
                submission.status = 'pending'
                submission.save()

            if selected_assignment.course.lecturer:
                Notification.objects.create(
                    recipient=selected_assignment.course.lecturer.user,
                    sender=request.user,
                    message=(
                        f'New assignment upload: "{selected_assignment.title}" '
                        f'by {student.user.full_name}.'
                    ),
                    link='/lecturer/assignments/'
                )

            log_activity(request.user, 'upload', f'Uploaded "{selected_assignment.title}"', points=20)

            messages.success(
                request,
                f'Submission for "{selected_assignment.title}" uploaded successfully!'
            )
            return redirect('student_dashboard')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        form = SubmissionForm()

    context = {
        'student': student,
        'courses': current_courses,
        'assignments': assignments,
        'selected_assignment': selected_assignment,
        'form': form,
        'recent_uploads': Submission.objects.filter(student=student)
                                        .select_related('assignment__course')
                                        .order_by('-date_uploaded')[:3],
    }
    return render(request, 'submissions/upload_assignment.html', context)


@login_required
@user_passes_test(is_student)
def student_assignments(request):
    student = request.user.student_profile
    submissions = Submission.objects.filter(student=student).select_related(
        'assignment', 'assignment__course', 'grade_record'
    ).order_by('-date_uploaded')

    return render(request, 'submissions/student_assignments.html', {
        'submissions': submissions,
        'student': student
    })


@login_required
@user_passes_test(is_student)
def student_profile(request):
    student = request.user.student_profile
    if request.method == 'POST':
        form = StudentProfileEditForm(request.POST, instance=student)
        if form.is_valid():
            form.save()
            messages.success(request, 'Profile updated successfully!')
            return redirect('student_profile')
    else:
        form = StudentProfileEditForm(instance=student)

    return render(request, 'submissions/student_profile.html', {
        'student': student,
        'form': form
    })


def request_faculty_department(request):
    student_profile = None

    new_user_id = request.session.get('new_user_id')
    if new_user_id:
        user = UserProfile.objects.filter(id=new_user_id).first()
        if user and hasattr(user, 'student_profile'):
            student_profile = user.student_profile

    if not student_profile and request.user.is_authenticated:
        if hasattr(request.user, 'student_profile'):
            student_profile = request.user.student_profile
        else:
            messages.error(request, "Only students can request a faculty or department.")
            return redirect('login')

    if not student_profile:
        return redirect(f"{reverse('login')}?next={request.path}")

    if request.method == 'POST':
        form = FacultyDepartmentRequestForm(request.POST)
        if form.is_valid():
            req = form.save(commit=False)
            req.student = student_profile

            duplicate = FacultyDepartmentRequest.objects.filter(
                student=student_profile,
                status='pending',
                requested_department_name__iexact=req.requested_department_name.strip(),
            ).exists()

            if duplicate:
                messages.warning(
                    request,
                    'You already have a pending request for that department.'
                )
                return redirect('complete_student_profile' if new_user_id else 'student_profile')

            req.save()

            for admin in UserProfile.objects.filter(is_superuser=True):
                Notification.objects.create(
                    recipient=admin,
                    sender=student_profile.user,
                    message=(
                        f'{student_profile.user.full_name} requested a new department: '
                        f'{req.requested_department_name} '
                        f'(Faculty: {req.requested_faculty_name}).'
                    ),
                    link='/admin/submissions/facultydepartmentrequest/',
                )

            messages.success(
                request,
                'Your request has been submitted. An admin will review it shortly.'
            )

            if new_user_id:
                return redirect('complete_student_profile')
            return redirect('student_profile')

    else:
        form = FacultyDepartmentRequestForm()

    return render(
        request,
        'submissions/request_faculty_department.html',
        {'form': form}
    )


# ---------- Lecturer Views ----------
@login_required
@user_passes_test(is_lecturer)
def lecturer_dashboard(request):
    lecturer = request.user.lecturer_profile
    courses = Course.objects.filter(lecturer=lecturer)
    assignments = Assignment.objects.filter(course__in=courses)
    submissions = Submission.objects.filter(assignment__in=assignments).select_related(
        'student__user', 'assignment__course', 'grade_record'
    )

    total_assignments = assignments.count()
    total_submissions = submissions.count()
    graded_submissions = submissions.filter(status='graded').count()
    pending_submissions = submissions.filter(status__in=['pending', 'under_review']).count()
    total_courses = courses.count()

    recent_submissions = submissions.order_by('-date_uploaded')[:10]

    context = {
        'lecturer': lecturer,
        'courses': courses,
        'total_assignments': total_assignments,
        'total_submissions': total_submissions,
        'graded_assignments': graded_submissions,
        'pending_assignments': pending_submissions,
        'total_courses': total_courses,
        'recent_submissions': recent_submissions,
    }
    return render(request, 'submissions/admin_dashboard.html', context)


@login_required
@user_passes_test(is_lecturer)
def lecturer_profile(request):
    lecturer = request.user.lecturer_profile

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip()
        if full_name:
            request.user.full_name = full_name
        if email:
            request.user.email = email
        request.user.save()

        lecturer.office_location = request.POST.get('office_location', lecturer.office_location)
        lecturer.office_hours = request.POST.get('office_hours', lecturer.office_hours)
        lecturer.phone_extension = request.POST.get('phone_extension', lecturer.phone_extension)
        lecturer.bio = request.POST.get('bio', lecturer.bio)
        lecturer.save()

        messages.success(request, 'Profile updated successfully!')
        return redirect('lecturer_profile')

    context = {
        'lecturer': lecturer,
        'courses_count': Course.objects.filter(lecturer=lecturer).count(),
    }
    return render(request, 'submissions/lecturer_profile.html', context)


@login_required
@user_passes_test(is_lecturer)
def create_assignment(request):
    lecturer = request.user.lecturer_profile
    if request.method == 'POST':
        form = AssignmentForm(request.POST, request.FILES, lecturer=lecturer)
        if form.is_valid():
            assignment = form.save(commit=False)
            assignment.created_by = lecturer
            assignment.save()

            students = StudentProfile.objects.filter(
                department=assignment.course.department,
                level=assignment.course.level
            )
            for student in students:
                Notification.objects.create(
                    recipient=student.user,
                    sender=request.user,
                    message=f'New assignment published: "{assignment.title}" in {assignment.course.code}.',
                    link=f'/student/upload/?assignment_id={assignment.id}'
                )

            log_activity(request.user, 'create_assignment', f'Created "{assignment.title}"', points=30)

            messages.success(request, f'Assignment "{assignment.title}" published successfully!')
            return redirect('lecturer_dashboard')
    else:
        form = AssignmentForm(lecturer=lecturer)

    return render(request, 'submissions/create_assignment.html', {
        'form': form,
        'lecturer': lecturer
    })


@login_required
@user_passes_test(is_lecturer)
def lecturer_assignments(request):
    lecturer = request.user.lecturer_profile
    status_filter = request.GET.get('status', 'all')

    courses = Course.objects.filter(lecturer=lecturer)
    submissions = Submission.objects.filter(assignment__course__in=courses)

    if status_filter != 'all':
        submissions = submissions.filter(status=status_filter)

    submissions = submissions.select_related(
        'student__user', 'assignment', 'assignment__course', 'grade_record'
    ).order_by('-date_uploaded')

    return render(request, 'submissions/lecturer_assignments.html', {
        'submissions': submissions,
        'lecturer': lecturer,
        'status_filter': status_filter
    })


@login_required
@user_passes_test(is_lecturer)
def grade_assignment(request, assignment_id):
    lecturer = request.user.lecturer_profile
    submission = get_object_or_404(
        Submission,
        id=assignment_id,
        assignment__course__lecturer=lecturer
    )

    grade_instance = getattr(submission, 'grade_record', None)

    if request.method == 'POST':
        form = GradeAssignmentForm(request.POST, instance=grade_instance)
        if form.is_valid():
            chosen_status = form.cleaned_data.get('status') or submission.status
            grade_value = form.cleaned_data.get('grade')
            score_value = form.cleaned_data.get('score')

            if grade_value and score_value is not None:
                grade_obj = form.save(commit=False)
                grade_obj.submission = submission
                grade_obj.graded_by = lecturer
                grade_obj.save()
            elif grade_instance:
                grade_instance.feedback = form.cleaned_data.get('feedback', grade_instance.feedback)
                grade_instance.graded_by = lecturer
                grade_instance.save()

            submission.status = chosen_status
            submission.save()

            if chosen_status == 'graded':
                message = (
                    f'Your submission for "{submission.assignment.title}" has been graded '
                    f'({grade_value or (grade_instance.grade if grade_instance else "")}).'
                )
            elif chosen_status == 'returned':
                message = f'Your submission for "{submission.assignment.title}" has been returned for revision.'
            elif chosen_status == 'under_review':
                message = f'Your submission for "{submission.assignment.title}" is under review.'
            else:
                message = f'Your submission for "{submission.assignment.title}" has been moved back to pending review.'

            Notification.objects.create(
                recipient=submission.student.user,
                sender=request.user,
                message=message,
                link='/student/assignments/'
            )

            log_activity(request.user, 'grade', f'Graded "{submission.assignment.title}"', points=25)

            messages.success(
                request,
                f'Submission updated for {submission.student.user.full_name} '
                f'(Status: {submission.get_status_display()}).'
            )
            return redirect('lecturer_assignments')
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f"{field}: {error}")
    else:
        initial_status = submission.status
        form = GradeAssignmentForm(
            instance=grade_instance,
            initial={'status': initial_status}
        )

    context = {
        'submission': submission,
        'assignment': submission.assignment,
        'form': form,
        'lecturer': lecturer,
    }
    return render(request, 'submissions/grade_assignment.html', context)


@login_required
@user_passes_test(is_lecturer)
def lecturer_courses(request):
    lecturer = request.user.lecturer_profile
    courses = Course.objects.filter(lecturer=lecturer).select_related('department', 'level')

    return render(request, 'submissions/lecturer_courses.html', {
        'courses': courses,
        'lecturer': lecturer
    })


@login_required
@user_passes_test(is_lecturer)
def lecturer_students(request):
    lecturer = request.user.lecturer_profile
    students = StudentProfile.objects.filter(
        department=lecturer.department
    ).select_related('user', 'level').distinct()

    return render(request, 'submissions/lecturer_students.html', {
        'students': students,
        'lecturer': lecturer
    })


# ---------- Global Search ----------
@login_required
def global_search(request):
    query = request.GET.get('q', '').strip()
    results = {
        'students': [],
        'courses': [],
        'assignments': [],
        'departments': [],
        'lecturers': [],
    }

    if query:
        results['students'] = StudentProfile.objects.filter(
            Q(user__full_name__icontains=query) |
            Q(matric_number__icontains=query) |
            Q(user__email__icontains=query)
        ).select_related('user', 'department', 'level')[:10]

        results['courses'] = Course.objects.filter(
            Q(code__icontains=query) |
            Q(title__icontains=query)
        ).select_related('department', 'lecturer__user')[:10]

        results['assignments'] = Assignment.objects.filter(
            Q(title__icontains=query) |
            Q(description__icontains=query)
        ).select_related('course')[:10]

        results['departments'] = Department.objects.filter(
            Q(name__icontains=query) |
            Q(code__icontains=query)
        )[:10]

        results['lecturers'] = LecturerProfile.objects.filter(
            Q(user__full_name__icontains=query) |
            Q(staff_id__icontains=query) |
            Q(designation__icontains=query)
        ).select_related('user', 'department')[:10]

    return render(request, 'submissions/search_results.html', {
        'query': query,
        'results': results
    })


# ---------- Reports ----------
@login_required
@user_passes_test(lambda u: u.is_staff or u.is_superuser)
def reports_view(request):
    dept_submissions = Department.objects.annotate(
        sub_count=Count('courses__assignments__submissions')
    ).values('name', 'code', 'sub_count')

    grade_distribution = Grade.objects.values('grade').annotate(
        count=Count('id')
    ).order_by('grade')

    student_performance = StudentProfile.objects.annotate(
        avg_score=Avg('submissions__grade_record__score'),
        sub_count=Count('submissions')
    ).values('user__full_name', 'matric_number', 'avg_score', 'sub_count').order_by('-avg_score')[:20]

    export_format = request.GET.get('export', '')
    if export_format == 'csv':
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="student_performance_report.csv"'
        writer = csv.writer(response)
        writer.writerow(['Student Name', 'Matric Number', 'Average Score', 'Submissions Count'])
        for record in student_performance:
            writer.writerow([
                record['user__full_name'],
                record['matric_number'],
                record['avg_score'] or 'N/A',
                record['sub_count']
            ])
        return response

    context = {
        'dept_submissions': dept_submissions,
        'grade_distribution': grade_distribution,
        'student_performance': student_performance,
    }
    return render(request, 'submissions/reports.html', context)


# ---------- Real-Time Notification Polling ----------
@login_required
def notifications_poll(request):
    try:
        after_id = int(request.GET.get('after_id', 0))
    except (ValueError, TypeError):
        after_id = 0

    qs = (
        request.user.notifications
        .filter(id__gt=after_id)
        .select_related('sender')
        .order_by('id')[:20]
    )

    items = []
    latest_id = after_id
    for n in qs:
        items.append({
            'id': n.id,
            'message': n.message,
            'link': n.link or '',
            'sender': n.sender.full_name if n.sender else 'System',
            'sender_type': n.sender.user_type if n.sender else 'system',
            'created_at': n.created_at.strftime('%b %d, %Y • %I:%M %p'),
        })
        latest_id = n.id

    return JsonResponse({
        'count': len(items),
        'latest_id': latest_id,
        'items': items,
    })


@login_required
def unread_notifications_count(request):
    count = request.user.notifications.filter(is_read=False).count()
    return JsonResponse({'unread_count': count})


# ---------- Notifications ----------
@login_required
def notifications_list(request):
    notifications = request.user.notifications.select_related('sender').all()[:100]
    return render(request, 'submissions/notifications.html', {
        'notifications': notifications
    })


@login_required
@require_POST
def mark_notification_read(request, notification_id):
    notification = get_object_or_404(Notification, id=notification_id, recipient=request.user)
    notification.is_read = True
    notification.save()
    return JsonResponse({'status': 'success'})


# ---------- REST API ViewSets ----------
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response


class StudentViewSet(viewsets.ModelViewSet):
    queryset = StudentProfile.objects.all()
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        if hasattr(self.request.user, 'student_profile'):
            return self.queryset.filter(user=self.request.user)
        elif hasattr(self.request.user, 'lecturer_profile'):
            return self.queryset.filter(department=self.request.user.lecturer_profile.department)
        return self.queryset.none()

    @action(detail=True, methods=['get'])
    def assignments(self, request, pk=None):
        student = self.get_object()
        submissions = Submission.objects.filter(student=student)
        return Response([
            {"id": s.id, "assignment": s.assignment.title, "status": s.status}
            for s in submissions
        ])

@login_required
def social_onboarding(request):
    user = request.user

    # Returning user — profile already complete → straight to dashboard
    if user.user_type == 'student' and hasattr(user, 'student_profile'):
        if user.student_profile.department_id and user.student_profile.level_id:
            return redirect('student_dashboard')
    if user.user_type == 'lecturer' and hasattr(user, 'lecturer_profile'):
        if user.lecturer_profile.department_id:
            return redirect('lecturer_dashboard')

    # Already onboarded (has role + profile) but missing academic info →
    # skip the role picker and go straight to the completion form
    if user.user_type == 'student' and hasattr(user, 'student_profile'):
        return redirect('complete_student_profile')
    if user.user_type == 'lecturer' and hasattr(user, 'lecturer_profile'):
        return redirect('complete_lecturer_profile')

    # Brand new Google user (user_type='pending') → show role picker form
    if request.method == 'POST':
        form = SocialOnboardingForm(request.POST, user=user)
        if form.is_valid():
            role = form.cleaned_data['user_type']
            user.user_type = role
            user.save()

            if role == 'student':
                StudentProfile.objects.get_or_create(
                    user=user,
                    defaults={
                        'matric_number': form.cleaned_data['matric_number'].strip().upper(),
                        'admission_year': form.cleaned_data['admission_year'],
                        'phone_number': form.cleaned_data.get('phone_number', ''),
                    }
                )
                request.session['new_user_id'] = user.id
                return redirect('complete_student_profile')

            if role == 'lecturer':
                LecturerProfile.objects.get_or_create(
                    user=user,
                    defaults={
                        'staff_id': form.cleaned_data['staff_id'],
                        'designation': form.cleaned_data['designation'],
                    }
                )
                user.is_staff = True
                user.save()
                request.session['new_user_id'] = user.id
                return redirect('complete_lecturer_profile')
    else:
        form = SocialOnboardingForm(user=user)

    return render(request, 'submissions/social_onboarding.html', {'form': form})

class LecturerViewSet(viewsets.ModelViewSet):
    queryset = LecturerProfile.objects.all()
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        if hasattr(self.request.user, 'lecturer_profile'):
            return self.queryset.filter(user=self.request.user)
        return self.queryset.none()

    @action(detail=True, methods=['get'])
    def courses(self, request, pk=None):
        lecturer = self.get_object()
        courses = Course.objects.filter(lecturer=lecturer)
        return Response([
            {"id": c.id, "code": c.code, "title": c.title}
            for c in courses
        ])


@login_required
def logout_view(request):
    logout(request)
    return redirect('login')

# ---------- Custom Error Handlers ----------
from django.shortcuts import render


def _render_error(request, code, title, description):
    return render(
        request,
        'submissions/error.html',
        {
            'code': code,
            'title': title,
            'description': description,
        },
        status=code,
    )


def custom_400(request, exception=None):
    return _render_error(
        request,
        400,
        'Bad Request',
        'The request could not be understood by the server. Please check the URL or try again from the dashboard.'
    )


def custom_403(request, exception=None):
    return _render_error(
        request,
        403,
        'Access Denied',
        'You don\'t have permission to view this page. If you believe this is a mistake, please contact your administrator.'
    )


def custom_404(request, exception=None):
    return _render_error(
        request,
        404,
        'Page Not Found',
        'The page you\'re looking for doesn\'t exist, was moved, or is temporarily unavailable.'
    )


def custom_500(request):
    return _render_error(
        request,
        500,
        'Server Error',
        'Something went wrong on our end. Our team has been notified and is working to fix it. Please try again shortly.'
    )

def csrf_failure(request, reason=""):
    return _render_error(
        request,
        403,
        'Security Check Failed',
        'Your session expired or the form was submitted from an outdated page. Please refresh and try again.'
    )