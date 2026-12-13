"""Memories: the photo album everyone who went shares, on the outing page.

It opens once the outing is completed or over (``Outing.memories_unlocked``).
That is worked out on every request and never stored, so moving an outing back
to Planned just stops new uploads: nothing here, or anywhere else, deletes
photos because a status or date changed.

Every view starts from ``plannable_by()``: participants who can still see the
outing. Anyone else gets 404. All three work as plain POST + redirect.
"""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from .forms import MemoryCaptionForm, MemoryUploadForm
from .models import Outing, OutingImage
from .views import archived_redirect, delete_files_on_commit, outing_url


def back_to_album(outing):
    return redirect(outing_url(outing, "memories"))


def participant_outing(request, public_id):
    return get_object_or_404(Outing.objects.plannable_by(request.user), public_id=public_id)


def managed_photo(request, outing, image_id):
    """A photo in this outing that the user uploaded or, as organizer, manages."""
    photo = get_object_or_404(outing.images.select_related("outing"), pk=image_id)
    if not photo.can_manage(request.user):
        raise Http404
    return photo


def add_memories(outing, user, images, caption=""):
    """Append ``images`` to the album, as many as still fit. Returns how many.

    The free slots are counted again under a row lock, so two people uploading
    at once can't go over the limit (SQLite ignores the lock, but it also
    allows only one writer at a time).
    """
    with transaction.atomic():
        outing = Outing.objects.select_for_update().get(pk=outing.pk)
        images = images[: outing.remaining_memory_slots()]
        last = outing.images.order_by("-position").values_list("position", flat=True).first()
        start = 0 if last is None else last + 1
        for offset, image in enumerate(images):
            photo = OutingImage.objects.create(
                outing=outing, image=image, alt_text=caption, uploaded_by=user, position=start + offset
            )
            photo.generate_thumbnail()
    return len(images)


@login_required
@require_POST
def memory_add(request, public_id):
    outing = participant_outing(request, public_id)
    if response := archived_redirect(request, outing):
        return response
    if not outing.memories_unlocked:
        messages.info(request, _("The album opens after the outing, or once the organizer marks it as completed."))
        return back_to_album(outing)
    if not outing.remaining_memory_slots():
        messages.error(request, _("This album is full. Remove a photo to add another."))
        return back_to_album(outing)

    form = MemoryUploadForm(request.POST, request.FILES, outing=outing)
    if not form.is_valid():
        # Browsers can't refill a file input, so there is no form to show again.
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return back_to_album(outing)

    added = add_memories(outing, request.user, form.cleaned_data["photos"], form.cleaned_data["caption"])
    if added:
        messages.success(
            request,
            ngettext("%(n)s photo added to the album.", "%(n)s photos added to the album.", added) % {"n": added},
        )
    if added < len(form.cleaned_data["photos"]):
        messages.error(request, _("Some photos didn't fit: the album is full."))
    return back_to_album(outing)


@login_required
@require_POST
def memory_caption(request, public_id, image_id):
    outing = participant_outing(request, public_id)
    photo = managed_photo(request, outing, image_id)
    if response := archived_redirect(request, outing):
        return response
    form = MemoryCaptionForm(request.POST, instance=photo)
    if form.is_valid():
        form.save()
        messages.success(request, _("Caption saved."))
    else:
        for error in form.errors.get("alt_text", []):
            messages.error(request, error)
    return back_to_album(outing)


@login_required
@require_POST
def memory_delete(request, public_id, image_id):
    """Allowed while locked or archived too: people can always take a photo down."""
    outing = participant_outing(request, public_id)
    photo = managed_photo(request, outing, image_id)
    with transaction.atomic():
        files = photo.media_files()
        photo.delete()
        delete_files_on_commit(files)
    messages.success(request, _("Photo removed."))
    return back_to_album(outing)
