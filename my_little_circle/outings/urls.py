from django.urls import path

from . import views

urlpatterns = [
    # Outings
    path("", views.outing_list, name="outing_list"),
    path("add/", views.outing_create, name="outing_create"),
    path("map/", views.outing_map, name="outing_map"),
    path("<int:outing_id>/", views.outing_detail, name="outing_detail"),
    path("<int:outing_id>/calendar.ics", views.outing_ics, name="outing_ics"),
    path("<int:outing_id>/edit/", views.outing_update, name="outing_update"),
    path("<int:outing_id>/delete/", views.outing_delete, name="outing_delete"),
    path(
        "<int:outing_id>/images/<int:image_id>/delete/",
        views.outing_image_delete,
        name="outing_image_delete",
    ),
    # Activities and voting
    path(
        "outings/<int:outing_id>/activities/add/",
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
    # Membership
    path("outings/<int:outing_id>/join/", views.join_outing, name="join_outing"),
    path(
        "outings/<int:outing_id>/requests/",
        views.join_request_list,
        name="join_request_list",
    ),
    path(
        "outings/<int:outing_id>/requests/<int:join_request_id>/review/",
        views.review_join_request,
        name="review_join_request",
    ),
    path(
        "outings/<int:outing_id>/invite/",
        views.invite_member,
        name="invite_member",
    ),
    path(
        "outings/<int:outing_id>/members/<int:user_id>/remove/",
        views.remove_member,
        name="remove_member",
    ),
]
