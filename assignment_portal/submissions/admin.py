from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import (
    UserProfile, StudentProfile, LecturerProfile,
    Faculty, Department, Level, Course, Assignment,
    AcademicSession, Semester, Submission, Grade, Notification,
    FacultyDepartmentRequest,
)


def _unique_code(model, base_code, fallback='GEN'):
    """Generate a unique code for Faculty/Department so approval never fails."""
    base = (base_code or fallback).strip().upper()[:8] or fallback
    code = base
    counter = 1
    while model.objects.filter(code=code).exists():
        suffix = str(counter)
        code = f"{base[:max(1, 8 - len(suffix))]}{suffix}"
        counter += 1
    return code


@admin.register(FacultyDepartmentRequest)
class FacultyDepartmentRequestAdmin(admin.ModelAdmin):
    list_display = (
        'student', 'requested_faculty_name', 'requested_department_name',
        'status', 'created_at', 'reviewed_at',
    )
    list_filter = ('status', 'created_at')
    search_fields = (
        'requested_faculty_name', 'requested_department_name',
        'student__user__full_name', 'student__matric_number',
    )
    readonly_fields = ('created_at', 'reviewed_at', 'reviewed_by')
    actions = ['approve_requests', 'reject_requests']

    def _approve_single(self, req, reviewed_by):
        """Create/find Faculty & Department, assign to student, notify."""
        faculty_name = req.requested_faculty_name.strip()
        dept_name = req.requested_department_name.strip()

        # 1. Find or create Faculty (case-insensitive)
        faculty = Faculty.objects.filter(name__iexact=faculty_name).first()
        if not faculty:
            faculty_code = _unique_code(
                Faculty,
                req.requested_faculty_code or faculty_name[:5],
                fallback='FAC',
            )
            faculty = Faculty.objects.create(
                name=faculty_name,
                code=faculty_code,
            )

        # 2. Find or create Department under that Faculty
        dept = Department.objects.filter(
            faculty=faculty, name__iexact=dept_name
        ).first()
        if not dept:
            dept_code = _unique_code(
                Department,
                req.requested_department_code or dept_name[:4],
                fallback='DEP',
            )
            dept = Department.objects.create(
                faculty=faculty,
                name=dept_name,
                code=dept_code,
            )

        # 3. Auto-assign to the student's profile
        student = req.student
        student.faculty = faculty
        student.department = dept
        student.save(update_fields=['faculty', 'department'])

        # 4. Mark request approved
        req.status = 'approved'
        req.reviewed_by = reviewed_by
        req.reviewed_at = timezone.now()
        req.save()

        # 5. Notify student
        Notification.objects.create(
            recipient=student.user,
            message=(
                f'Your request was approved: "{dept.name}" under "{faculty.name}" '
                f'has been added and assigned to your profile.'
            ),
            link='/student/profile/',
        )
        return faculty, dept

    @admin.action(description='✅ Approve selected requests → move to Faculty & Department')
    def approve_requests(self, request, queryset):
        approved = 0
        errors = []

        for req in queryset.filter(status='pending'):
            try:
                self._approve_single(req, request.user)
                approved += 1
            except Exception as e:
                errors.append(f"{req}: {e}")

        if approved:
            self.message_user(
                request,
                f'{approved} request(s) approved and saved to Faculty & Department modules.',
                messages.SUCCESS,
            )
        if errors:
            self.message_user(
                request,
                'Errors: ' + '; '.join(errors),
                messages.WARNING,
            )

    @admin.action(description='❌ Reject selected requests')
    def reject_requests(self, request, queryset):
        rejected = 0
        for req in queryset.filter(status='pending'):
            req.status = 'rejected'
            req.reviewed_by = request.user
            req.reviewed_at = timezone.now()
            req.save()

            Notification.objects.create(
                recipient=req.student.user,
                message=(
                    f'Your department request for '
                    f'"{req.requested_department_name}" was rejected.'
                ),
                link='/student/profile/',
            )
            rejected += 1
        self.message_user(request, f'{rejected} request(s) rejected.', messages.WARNING)

    def save_model(self, request, obj, form, change):
        """
        Trigger the approval logic if an admin manually sets status='approved'
        in the change form (instead of using the bulk action).
        """
        was_approved = False
        if change and obj.pk:
            old = FacultyDepartmentRequest.objects.filter(pk=obj.pk).first()
            if old and old.status == 'approved':
                was_approved = True

        super().save_model(request, obj, form, change)

        if obj.status == 'approved' and not was_approved:
            self._approve_single(obj, request.user)


# ---------- Inlines ----------
class StudentProfileInline(admin.StackedInline):
    model = StudentProfile
    can_delete = False
    verbose_name_plural = 'Student Profile'
    fk_name = 'user'


class LecturerProfileInline(admin.StackedInline):
    model = LecturerProfile
    can_delete = False
    verbose_name_plural = 'Lecturer Profile'
    fk_name = 'user'


@admin.register(UserProfile)
class CustomUserAdmin(UserAdmin):
    list_display = ('username', 'email', 'full_name', 'user_type', 'is_staff')
    list_filter = ('user_type', 'is_staff', 'is_active')
    search_fields = ('username', 'email', 'full_name')
    ordering = ('-date_joined',)
    readonly_fields = ('date_joined', 'last_login') 

    fieldsets = (
        (None, {'fields': ('username', 'password')}),
        (_('Personal info'), {'fields': ('full_name', 'email', 'user_type')}),
        (_('Permissions'), {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        (_('Important dates'), {'fields': ('last_login', 'date_joined')}),
    )

    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('username', 'email', 'full_name', 'user_type', 'password1', 'password2'),
        }),
    )

    def get_inline_instances(self, request, obj=None):
        if not obj:
            return []
        if obj.user_type == 'student':
            return [StudentProfileInline(self.model, self.admin_site)]
        elif obj.user_type == 'lecturer':
            return [LecturerProfileInline(self.model, self.admin_site)]
        return []


@admin.register(Faculty)
class FacultyAdmin(admin.ModelAdmin):
    list_display = ('name', 'code')
    search_fields = ('name', 'code')


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'faculty', 'head_of_department')
    list_filter = ('faculty',)
    search_fields = ('name', 'code')
    autocomplete_fields = ['head_of_department']


@admin.register(Level)
class LevelAdmin(admin.ModelAdmin):
    list_display = ('name', 'description')
    search_fields = ('name', 'description')


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ('matric_number', 'user', 'faculty', 'department', 'level', 'admission_year')
    list_filter = ('faculty', 'department', 'level')
    search_fields = ('matric_number', 'user__full_name', 'user__email')
    autocomplete_fields = ['user', 'faculty', 'department', 'level']


# ---------- Per-Lecturer Admin Site ----------
class LecturerAdminSite(admin.AdminSite):
    def __init__(self, lecturer_profile, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lecturer_profile = lecturer_profile
        self.name = f'lecturer_{lecturer_profile.staff_id}'

    def has_permission(self, request):
        if request.user.is_superuser:
            return True
        return (
            request.user.is_active
            and request.user.is_staff
            and hasattr(request.user, 'lecturer_profile')
            and request.user.lecturer_profile.id == self.lecturer_profile.id
        )


@admin.register(LecturerProfile)
class LecturerProfileAdmin(admin.ModelAdmin):
    list_display = ('staff_id', 'user', 'faculty', 'department', 'designation', 'is_department_head')
    list_filter = ('faculty', 'department', 'is_department_head')
    search_fields = ('staff_id', 'user__full_name', 'user__email')
    autocomplete_fields = ['user', 'faculty', 'department']

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            obj.user.is_staff = True
            obj.user.save()

@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = (
        'code', 'title', 'department', 'level', 'lecturer',
        'session', 'semester', 'credit_units', 'is_active'
    )
    list_filter = ('department', 'level', 'session', 'semester', 'is_active')
    search_fields = ('code', 'title')
    autocomplete_fields = ['department', 'level', 'lecturer', 'session', 'semester']
    actions = ['mark_active', 'mark_inactive']

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if hasattr(request.user, 'lecturer_profile') and not request.user.is_superuser:
            return qs.filter(lecturer=request.user.lecturer_profile)
        return qs

    @admin.action(description='Activate selected courses for current semester')
    def mark_active(self, request, queryset):
        active_session = AcademicSession.objects.filter(is_active=True).first()
        active_semester = Semester.objects.filter(is_active=True).first()
        count = 0
        for course in queryset:
            course.is_active = True
            if active_session:
                course.session = active_session
            if active_semester:
                course.semester = active_semester
            course.save()
            count += 1
        self.message_user(request, f'{count} course(s) activated and assigned to current semester.')

    @admin.action(description='Deactivate selected courses')
    def mark_inactive(self, request, queryset):
        updated = queryset.update(is_active=False)
        self.message_user(request, f'{updated} course(s) deactivated.')
        
@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ('title', 'course', 'session', 'semester', 'deadline', 'created_by')
    list_filter = ('course', 'session', 'semester', 'deadline')
    search_fields = ('title', 'course__code', 'course__title')
    autocomplete_fields = ['course', 'session', 'semester', 'created_by']

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if hasattr(request.user, 'lecturer_profile') and not request.user.is_superuser:
            return qs.filter(created_by=request.user.lecturer_profile)
        return qs

    def save_model(self, request, obj, form, change):
        if not obj.created_by and hasattr(request.user, 'lecturer_profile'):
            obj.created_by = request.user.lecturer_profile
        super().save_model(request, obj, form, change)


@admin.register(AcademicSession)
class AcademicSessionAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active')
    search_fields = ('name',)


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active')
    search_fields = ('name',)


@admin.register(Submission)
class SubmissionAdmin(admin.ModelAdmin):
    list_display = ('assignment', 'student', 'status', 'date_uploaded')
    list_filter = ('status', 'assignment__course')
    search_fields = ('assignment__title', 'student__matric_number')
    readonly_fields = ('date_uploaded', 'submission_date')
    autocomplete_fields = ['assignment', 'student']


@admin.register(Grade)
class GradeAdmin(admin.ModelAdmin):
    list_display = ('submission', 'grade', 'score', 'graded_by', 'graded_date')
    list_filter = ('grade', 'graded_by')
    search_fields = ('submission__assignment__title', 'submission__student__matric_number')
    autocomplete_fields = ['submission', 'graded_by']


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('recipient', 'message', 'is_read', 'created_at')
    list_filter = ('is_read', 'created_at')
    search_fields = ('recipient__username', 'message')
    autocomplete_fields = ['recipient', 'sender']


def register_lecturer_admin_models(site):
    site.register(Course, CourseAdmin)
    site.register(Assignment, AssignmentAdmin)
    site.register(AcademicSession, AcademicSessionAdmin)
    site.register(Semester, SemesterAdmin)
    site.register(LecturerProfile, LecturerProfileAdmin)
    site.register(Department, DepartmentAdmin)
    site.register(Level, LevelAdmin)
    site.register(StudentProfile, StudentProfileAdmin)
    site.register(UserProfile, CustomUserAdmin)
    site.register(Faculty, FacultyAdmin)
    site.register(Submission, SubmissionAdmin)
    site.register(Grade, GradeAdmin)
    site.register(Notification, NotificationAdmin)