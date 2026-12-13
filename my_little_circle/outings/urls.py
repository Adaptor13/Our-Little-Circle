from django.urls import path

from . import chat_views, circle_views, memory_views, views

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
    # Shared Memories album (participants; opens after the outing)
    path("<uuid:public_id>/memories/add/", memory_views.memory_add, name="outing_memory_add"),
    path(
        "<uuid:public_id>/memories/<int:image_id>/caption/",
        memory_views.memory_caption,
        name="outing_memory_caption",
    ),
    path(
        "<uuid:public_id>/memories/<int:image_id>/delete/",
        memory_views.memory_delete,
        name="outing_memory_delete",
    ),
    path("<uuid:public_id>/status/", views.outing_set_status, name="outing_set_status"),
    path("<uuid:public_id>/archive/", views.outing_archive, name="outing_archive"),
    path("<uuid:public_id>/plan-next/", views.outing_plan_next, name="outing_plan_next"),
    # Participant-only chat (JSON + polling; see chat_views.py)
    path(
        "<uuid:public_id>/chat/messages/",
        chat_views.chat_messages,
        name="outing_chat_messages",
    ),
    path("<uuid:public_id>/chat/send/", chat_views.chat_send, name="outing_chat_send"),
    path(
        "<uuid:public_id>/chat/<int:message_id>/delete/",
        chat_views.chat_delete,
        name="outing_chat_delete",
    ),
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
    # Circles (members only; see circle_views.py)
    path("circles/", circle_views.circle_list, name="circle_list"),
    path("circles/new/", circle_views.circle_create, name="circle_create"),
    path("circles/<uuid:public_id>/", circle_views.circle_detail, name="circle_detail"),
    path("circles/<uuid:public_id>/edit/", circle_views.circle_update, name="circle_update"),
    path("circles/<uuid:public_id>/delete/", circle_views.circle_delete, name="circle_delete"),
    path(
        "circles/<uuid:public_id>/members/add/",
        circle_views.circle_add_members,
        name="circle_add_members",
    ),
    path(
        "circles/<uuid:public_id>/invitation/accept/",
        circle_views.circle_invite_accept,
        name="circle_invite_accept",
    ),
    path(
        "circles/<uuid:public_id>/invitation/decline/",
        circle_views.circle_invite_decline,
        name="circle_invite_decline",
    ),
    path(
        "circles/<uuid:public_id>/invitations/<int:user_id>/cancel/",
        circle_views.circle_invite_cancel,
        name="circle_invite_cancel",
    ),
    path(
        "circles/<uuid:public_id>/members/<int:user_id>/remove/",
        circle_views.circle_remove_member,
        name="circle_remove_member",
    ),
    path(
        "circles/<uuid:public_id>/ideas/add/",
        circle_views.circle_idea_create,
        name="circle_idea_create",
    ),
    path(
        "circles/<uuid:public_id>/ideas/<int:idea_id>/toggle/",
        circle_views.circle_idea_toggle,
        name="circle_idea_toggle",
    ),
    path(
        "circles/<uuid:public_id>/ideas/<int:idea_id>/delete/",
        circle_views.circle_idea_delete,
        name="circle_idea_delete",
    ),
    path(
        "circles/<uuid:public_id>/outings/new/",
        circle_views.circle_outing_create,
        name="circle_outing_create",
    ),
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
