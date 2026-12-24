from django.urls import path
from core_upm.views import (
    UserRegistrationAPIView,
    UserLoginAPIView,
    ProjectListCreateAPIView,
    ProjectRetrieveUpdateDestroyAPIView,
    AdminUserListView,
    AdminCreateReviewerView,
    AdminToggleUserActiveView,
    ChangePasswordView,
    OnlineUsersView,
    ReviewerNotifyAdminView,
)
from core_upm.views.github_views import (
    GitHubConnectView,
    GitHubSyncView,
    GitHubWebhookView
)
from core_upm.views.folder_views import (
    FolderListCreateAPIView,
    FolderRetrieveUpdateDestroyAPIView
)
from core_upm.views.folder_upload_proxy import FolderUploadProxyView
from core_upm.views.project_tree_proxy import ProjectTreeProxyView, FileContentProxyView, ProjectVersionsProxyView
from core_upm.views.upload_complete_view import InternalUploadCompleteView
from core_upm.views.task_status_view import TaskStatusView
from core_upm.views.quota_views import QuotaPolicyDetailView, QuotaPolicyListView
from core_upm.views.profile_views import AccountProfilePhotoView, AccountProfileView

from core_upm.views.affected_control_views import ClaimsView, CommitsView, ManifestsView, TombstonesView

urlpatterns = [
    path("account/profile/", AccountProfileView.as_view(), name="account-profile"),
    path("account/profile/photo/", AccountProfilePhotoView.as_view(), name="account-profile-photo"),
    path("internal/f4/claims/", ClaimsView.as_view(), name="f4-claims"),
    path("internal/f4/commits/", CommitsView.as_view(), name="f4-commits"),
    path("internal/f4/manifests/", ManifestsView.as_view(), name="f4-manifests"),
    path("internal/f4/tombstones/", TombstonesView.as_view(), name="f4-tombstones"),

    path('quota/policies/', QuotaPolicyListView.as_view(), name='quota-policy-list'),
    path('quota/policies/<int:policy_id>/', QuotaPolicyDetailView.as_view(), name='quota-policy-detail'),

    # ── Auth ──────────────────────────────────────────────────────────────────
    path('signup/', UserRegistrationAPIView.as_view(), name='register'),
    path('login/',  UserLoginAPIView.as_view(),        name='login'),

    # ── Projects ──────────────────────────────────────────────────────────────
    path('projects/',
         ProjectListCreateAPIView.as_view(),
         name='project-list-create'),
    path('projects/<uuid:project_id>/',
         ProjectRetrieveUpdateDestroyAPIView.as_view(),
         name='project-detail'),
      # الخطوة 1: جيب كل الإصدارات المتاحة (dropdown للمستخدم)
    path('projects/<uuid:project_id>/versions/',
         ProjectVersionsProxyView.as_view(),
         name='project-versions'),
    # الخطوة 2: جيب شجرة إصدار محدد — ?version=N أو بدونه لآخر إصدار    

    # ── رفع الملفات (ملف واحد / ملفات متعددة / ZIP / مجلد كامل) ─────────────
    # POST  → يرفع الملفات ويحفظها في MongoDB/GridFS ويرجع الـ filepaths
    path('projects/<uuid:project_id>/folder-upload/',
         FolderUploadProxyView.as_view(),
         name='folder-upload'),

    # ── شجرة المشروع ──────────────────────────────────────────────────────────
    # GET → يرجع شجرة المجلدات والملفات لرسم الـ sidebar في الفرونت
    # ?version=N → إصدار محدد (بدونه يرجع آخر إصدار)
    path('projects/<uuid:project_id>/tree/',
         ProjectTreeProxyView.as_view(),
         name='project-tree'),

    # ── محتوى ملف واحد ────────────────────────────────────────────────────────
    # GET → يرجع محتوى الملف من GridFS (الـ file_id من response الشجرة)
    path('projects/<uuid:project_id>/files/<str:file_id>/content/',
         FileContentProxyView.as_view(),
         name='file-content'),

    # ── Folders (إدارة المجلدات يدوياً) ───────────────────────────────────────
    path('projects/<uuid:project_id>/folders/',
         FolderListCreateAPIView.as_view(),
         name='folder-list-create'),
    path('folders/<uuid:folder_id>/',
         FolderRetrieveUpdateDestroyAPIView.as_view(),
         name='folder-detail'),
    
    # ── Admin ─────────────────────────────────────────────────────────────────
    path('admin/users/',
         AdminUserListView.as_view(),
         name='admin-user-list'),
    path('admin/users/create-reviewer/',
         AdminCreateReviewerView.as_view(),
         name='admin-create-reviewer'),
    path('admin/users/<int:user_id>/toggle-active/',
         AdminToggleUserActiveView.as_view(),
         name='admin-toggle-active'),

    # ── Account ───────────────────────────────────────────────────────────────
    path('account/change-password/',
         ChangePasswordView.as_view(),
         name='change-password'),
    path('users/online/',
         OnlineUsersView.as_view(),
         name='online-users'),

    # ── Reviewer ──────────────────────────────────────────────────────────────
    path('reviewer/notify-admin/',
         ReviewerNotifyAdminView.as_view(),
         name='reviewer-notify-admin'),

    # ── GitHub ────────────────────────────────────────────────────────────────
    path('projects/<uuid:project_id>/github/connect/',
         GitHubConnectView.as_view(),
         name='github-connect'),
    path('projects/<uuid:project_id>/github/sync/',
         GitHubSyncView.as_view(),
         name='github-sync'),
    path('projects/<uuid:project_id>/github/webhook/',
         GitHubWebhookView.as_view(),
         name='github-webhook'),
    path('tasks/<str:task_id>/',
         TaskStatusView.as_view(), name='task-status'),

    # ── Callback داخلي من Celery (مش للفرونت) ────────────────────────────────
    path('internal/upload-complete/',
         InternalUploadCompleteView.as_view(), name='upload-complete'),

]
