import os

from celery import Celery


os.environ.setdefault("DJANGO_SETTINGS_MODULE", "renais_gin.settings")

app = Celery("renais_gin")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
