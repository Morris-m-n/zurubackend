import os
from celery import Celery
from celery.schedules import crontab

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'core.settings')

app = Celery('zuru')
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks()

app.conf.beat_schedule = {
    'release-overdue-stay-and-go-escrows': {
        'task': 'wallets.tasks.process_automated_escrow_releases',
        'schedule': crontab(minute='*/15'),
    },
}