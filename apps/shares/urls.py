from django.urls import path

from . import views

urlpatterns = [
    path("share/", views.send_page, name="send"),
    path("access/", views.access_page, name="access"),
    path("s/<str:token>/", views.link_share_page, name="share_link"),
    path("manage/<str:token>/", views.manage_page, name="manage_share"),
    path(
        "content/<uuid:share_id>/zip/",
        views.share_content_zip,
        name="share_content_zip",
    ),
    path(
        "content/<uuid:share_id>/<uuid:item_id>/",
        views.share_content_file,
        name="share_content_file",
    ),
]
