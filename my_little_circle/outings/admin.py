from django.contrib import admin, messages

from .models import Activity, ActivityVote, JoinRequest, Outing, OutingImage

admin.site.site_header = "Our Little Circle Admin"
admin.site.site_title = "Our Little Circle Admin Portal"
admin.site.index_title = "Welcome to the Our Little Circle Admin Portal"


class OutingImageInline(admin.TabularInline):
    model = OutingImage
    extra = 0


class ActivityInline(admin.TabularInline):
    model = Activity
    extra = 0
    fields = ["name", "description", "suggested_by"]


@admin.register(Outing)
class OutingAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "visibility", "proposed_date", "end_date", "location", "created_at"]
    list_filter = ["visibility", "proposed_date"]
    search_fields = ["title", "description", "location", "owner__username"]
    filter_horizontal = ["invited_members"]
    inlines = [OutingImageInline, ActivityInline]
    # Derived from `location` on save; editing them by hand would be overwritten.
    readonly_fields = ["resolved_location_url", "latitude", "longitude"]

    def save_model(self, request, obj, form, change):
        location_changed = "location" in form.changed_data or not change
        if obj.needs_location_sync(location_changed):
            status = obj.sync_location_data()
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
    list_display = ["user", "activity", "created_at"]


@admin.register(JoinRequest)
class JoinRequestAdmin(admin.ModelAdmin):
    list_display = ["user", "outing", "status", "created_at"]
    list_filter = ["status"]


@admin.register(OutingImage)
class OutingImageAdmin(admin.ModelAdmin):
    list_display = ["outing", "image", "position"]
