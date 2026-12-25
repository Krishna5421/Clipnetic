from django.urls import path

from . import views

urlpatterns = [
    path("shares/", views.ShareInitView.as_view(), name="api_share_init"),
    path("shares/<uuid:share_id>/", views.ShareDetailView.as_view(), name="api_share_detail"),
    path(
        "shares/<uuid:share_id>/items/text/",
        views.ShareTextItemView.as_view(),
        name="api_share_text_item",
    ),
    path(
        "shares/<uuid:share_id>/items/<uuid:item_id>/",
        views.ShareItemDetailView.as_view(),
        name="api_share_item_detail",
    ),
    path("uploads/authorize/", views.UploadAuthorizeView.as_view(), name="api_upload_authorize"),
    path(
        "uploads/<uuid:upload_id>/complete/",
        views.UploadCompleteView.as_view(),
        name="api_upload_complete",
    ),
    path("uploads/<uuid:upload_id>/", views.UploadAbortView.as_view(), name="api_upload_abort"),
    path(
        "shares/<uuid:share_id>/finalize/",
        views.ShareFinalizeView.as_view(),
        name="api_share_finalize",
    ),
    path("retrieve/", views.RetrieveView.as_view(), name="api_retrieve"),
    path("link/<str:token>/", views.LinkRetrieveView.as_view(), name="api_link_retrieve"),
    path("manage/<str:token>/revoke/", views.ManagementRevokeView.as_view(), name="api_manage_revoke"),
    path("manage/<str:token>/", views.ManagementInfoView.as_view(), name="api_manage"),
    path("account/shares/<uuid:share_id>/", views.AccountShareRevokeView.as_view(), name="api_account_share"),
    path("account/", views.AccountView.as_view(), name="api_account"),
    path("cron/cleanup/", views.CronCleanupView.as_view(), name="api_cron_cleanup"),
]
