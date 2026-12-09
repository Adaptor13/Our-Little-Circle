from django.urls import path

from . import views

urlpatterns = [
    # Outings
    path("", views.outing_list, name="outing_list"),
    path("add/", views.outing_create, name="outing_create"),
    path("map/", views.outing_map, name="outing_map"),
    path("<uuid:public_id>/", views.outing_detail, name="outing_detail"),
    path("<uuid:public_id>/calendar.ics", views.outing_ics, name="outing_ics"),
    path(
        "<uuid:public_id>/qr.svg",
        views.outing_qr,
        {"fmt": "svg"},
        name="outing_qr_svg",
    ),
    path(
        "<uuid:public_id>/qr.png",
        views.outing_qr,
        {"fmt": "png"},
        name="outing_qr_png",
    ),
    path("<uuid:public_id>/edit/",views.outing_update, name="outing_update"),
    path("<uuid:public_id>/delete/", views.outing_delete, name="outing_delete"),
    path(
        "<uuid:public_id>/images/<int:image_id>/delete/",
        views.outing_image_delete,
        name="outing_image_delete",
    ),
    path(
        "<uuid:public_id>/images/update/",
        views.outing_gallery_update,
        name="outing_gallery_update",
    ),
    path("<uuid:public_id>/status/", views.outing_set_status, name="outing_set_status"),
    path("<uuid:public_id>/archive/", views.outing_archive, name="outing_archive"),
    # Activities and voting
    path(
        "outings/<uuid:public_id>/activities/add/",
        views.activity_create,
        name="activity_create",
    ),
    path(
        "activities/<int:activity_id>/delete/",
        views.activity_delete,
        name="activity_delete",
    ),
    path(
        "activities/<int:activity_id>/vote/",
        views.vote_activity,
        name="vote_activity",
    ),
    path(
        "outings/<uuid:public_id>/rank/",
        views.rank_activities,
        name="rank_activities",
    ),
    path(
        "activities/<int:activity_id>/comments/add/",
        views.comment_create,
        name="comment_create",
    ),
    path(
        "comments/<int:comment_id>/delete/",
        views.comment_delete,
        name="comment_delete",
    ),
    # Membership
    path("outings/<uuid:public_id>/join/", views.join_outing, name="join_outing"),
    path(
        "outings/<uuid:public_id>/requests/",
        views.join_request_list,
        name="join_request_list",
    ),
    path(
        "outings/<uuid:public_id>/requests/<int:join_request_id>/review/",
        views.review_join_request,
        name="review_join_request",
    ),
    path(
        "outings/<uuid:public_id>/invite/",
        views.invite_member,
        name="invite_member",
    ),
    path(
        "outings/<uuid:public_id>/members/<int:user_id>/remove/",
        views.remove_member,
        name="remove_member",
    ),
    # Profiles and friends
    path("members/<str:username>/", views.profile_detail, name="profile_detail"),
    path("profile/edit/", views.profile_edit, name="profile_edit"),
    path("friends/", views.friend_list, name="friend_list"),
    path("friends/add/", views.friend_request_send, name="friend_request_send"),
    path(
        "friends/requests/<int:friendship_id>/respond/",
        views.friend_request_respond,
        name="friend_request_respond",
    ),
    path("friends/<int:user_id>/remove/", views.friend_remove, name="friend_remove"),
    # Notifications
    path("notifications/", views.notification_list, name="notification_list"),
    path(
        "notifications/<int:notification_id>/open/",
        views.notification_open,
        name="notification_open",
    ),
    path(
        "notifications/read-all/",
        views.notification_mark_all_read,
        name="notification_mark_all_read",
    ),
]
