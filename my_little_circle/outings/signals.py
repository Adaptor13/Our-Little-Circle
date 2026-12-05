from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Profile


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="outings_create_profile")
def create_profile(sender, instance, created, raw=False, **kwargs):
    """Every user gets a Profile (migration 0015 backfilled existing users)."""
    if created and not raw:
        Profile.objects.get_or_create(user=instance)
