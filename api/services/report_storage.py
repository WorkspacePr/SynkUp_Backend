"""Private report storage boundary.

Only this module knows where report objects live. Deployments can replace
``REPORT_STORAGE_CLASS`` with an object-storage backend without touching views.
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage, default_storage


def get_report_storage():
    storage_class = getattr(settings, 'REPORT_STORAGE_CLASS', None)
    if storage_class:
        from django.utils.module_loading import import_string
        return import_string(storage_class)()
    # Deliberately outside MEDIA_ROOT: Django's development media URL must not
    # expose exports without the authenticated download endpoint.
    return FileSystemStorage(location=getattr(settings, 'REPORT_STORAGE_ROOT', settings.BASE_DIR / 'private_reports'))
