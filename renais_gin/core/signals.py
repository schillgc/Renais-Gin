"""
Signal handlers for automatic model creation and stored-file lifecycle.
"""

from django.contrib.auth import get_user_model
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import (
    Bottle,
    GeneratedReport,
    HolidayImageCache,
    UserPDFDocument,
    UserProfile,
)

User = get_user_model()


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    """Create a profile when a new user is created."""
    if created:
        UserProfile.objects.create(user=instance)


def _delete_stored_file(instance, field_name):
    """Remove a model-owned file when its database row is deleted."""
    field_file = getattr(instance, field_name, None)
    if field_file and field_file.name:
        field_file.storage.delete(field_file.name)


@receiver(post_delete, sender=Bottle)
def delete_bottle_qr_code(sender, instance, **kwargs):
    _delete_stored_file(instance, "qr_code")


@receiver(post_delete, sender=UserPDFDocument)
def delete_user_pdf(sender, instance, **kwargs):
    _delete_stored_file(instance, "pdf_file")


@receiver(post_delete, sender=GeneratedReport)
def delete_generated_report_pdf(sender, instance, **kwargs):
    _delete_stored_file(instance, "pdf_file")


@receiver(post_delete, sender=HolidayImageCache)
def delete_holiday_image_file(sender, instance, **kwargs):
    _delete_stored_file(instance, "image_file")
