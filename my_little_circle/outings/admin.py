from django.contrib import admin, messages

from .models import (
    Activity,
    ActivityComment,
    ActivityVote,
    Circle,
    CircleIdea,
    CircleInvitation,
    CircleMembership,
    Friendship,
    JoinRequest,
    Notification,
    Outing,
    OutingImage,
    OutingMessage,
    Profile,
)

admin.site.site_header = "Our Little Circle Admin"
admin.site.site_title = "Our Little Circle Admin Portal"
admin.site.index_title = "Welcome to the Our Little Circle Admin Portal"


class OutingImageInline(admin.TabularInline):
    model = OutingImage
    extra = 0
    raw_id_fields = ["uploaded_by"]


class ActivityInline(admin.TabularInline):
    model = Activity
    extra = 0
    fields = ["name", "description", "suggested_by"]


@admin.register(Outing)
class OutingAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "visibility", "status", "proposed_date", "start_time", "end_date", "rsvp_deadline", "max_participants", "location", "archived_at"]
    list_filter = ["visibility", "status", "voting_mode", ("archived_at", admin.EmptyFieldListFilter), "proposed_date"]
    search_fields = ["title", "description", "location", "owner__username", "public_id"]
    filter_horizontal = ["invited_members"]
    raw_id_fields = ["circle"]
    inlines = [OutingImageInline, ActivityInline]
    # Derived from `location` on save; editing them by hand would be overwritten.
    readonly_fields = ["public_id", "previous_outing", "resolved_location_url", "latitude", "longitude", "coordinates_source", "reminder_sent_at", "rsvp_reminder_sent_at"]

    def save_model(self, request, obj, form, change):
        location_changed = "location" in form.changed_data or not change
        if obj.needs_location_sync(location_changed):
            status = obj.sync_location_data()
            if status == "not_found":
                self.message_user(
                    request, "The place name couldn't be geocoded.", level=messages.WARNING
                )
            if status == "unresolved":
                self.message_user(
                    request,
                    "The short map link couldn't be resolved; it has no preview yet.",
                    level=messages.WARNING,
                )
        super().save_model(request, obj, form, change)


@admin.register(Activity)
class ActivityAdmin(admin.ModelAdmin):
    list_display = ["name", "outing", "suggested_by", "created_at"]
    search_fields = ["name", "outing__title"]


@admin.register(ActivityVote)
class ActivityVoteAdmin(admin.ModelAdmin):
    list_display = ["user", "activity", "rank", "created_at"]


@admin.register(ActivityComment)
class ActivityCommentAdmin(admin.ModelAdmin):
    list_display = ["author", "activity", "created_at"]
    search_fields = ["body", "author__username", "activity__name"]


@admin.register(OutingMessage)
class OutingMessageAdmin(admin.ModelAdmin):
    list_display = ["author", "outing", "created_at"]
    search_fields = ["body", "author__username", "outing__title"]
    raw_id_fields = ["outing", "author"]


@admin.register(CircleInvitation)
class CircleInvitationAdmin(admin.ModelAdmin):
    list_display = ["user", "circle", "status", "invited_by", "invited_at", "responded_at"]
    list_filter = ["status"]
    search_fields = ["user__username", "circle__name"]
    raw_id_fields = ["circle", "user", "invited_by"]


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "display_name", "home_area", "email_notifications"]
    search_fields = ["user__username", "display_name"]


@admin.register(Friendship)
class FriendshipAdmin(admin.ModelAdmin):
    list_display = ["from_user", "to_user", "status", "created_at", "responded_at"]
    list_filter = ["status"]


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["recipient", "kind", "message", "created_at", "read_at"]
    list_filter = ["kind"]
    search_fields = ["recipient__username", "message"]


@admin.register(JoinRequest)
class JoinRequestAdmin(admin.ModelAdmin):
    list_display = ["user", "outing", "status", "created_at"]
    list_filter = ["status"]


@admin.register(OutingImage)
class OutingImageAdmin(admin.ModelAdmin):
    list_display = ["outing", "image", "uploaded_by", "alt_text", "position"]
    raw_id_fields = ["outing", "uploaded_by"]


class CircleMembershipInline(admin.TabularInline):
    model = CircleMembership
    fk_name = "circle"
    extra = 0
    raw_id_fields = ["user", "added_by"]


class CircleIdeaInline(admin.TabularInline):
    model = CircleIdea
    extra = 0
    fields = ["title", "notes", "suggested_by", "done_at"]
    raw_id_fields = ["suggested_by"]


@admin.register(Circle)
class CircleAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "created_at"]
    search_fields = ["name", "owner__username", "public_id"]
    readonly_fields = ["public_id"]
    raw_id_fields = ["owner"]
    inlines = [CircleMembershipInline, CircleIdeaInline]
