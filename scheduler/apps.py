import os
import sys

from django.apps import AppConfig
from django.conf import settings


class SchedulerConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'scheduler'
    verbose_name = 'Scheduler'

    def ready(self):
        if not getattr(settings, 'SCHEDULER_ENABLED', True) or _is_non_server_process():
            return
        from . import updater
        updater.start()


def _is_non_server_process():
    """
    True for processes that must NOT run the worker: migrate, shell, tests, collectstatic, the
    autoreloader's parent process... The worker runs under Daphne/uvicorn/gunicorn and under
    `runserver` (reloader child only). Duplicate runners on several instances are harmless
    (see scheduler.tasks) -- and `manage.py run_scheduler` can be used as a dedicated worker.
    """
    argv = sys.argv
    if not argv or not os.path.basename(argv[0]).startswith('manage'):
        return False                       # daphne / gunicorn / uvicorn entry point
    command = argv[1] if len(argv) > 1 else ''
    if command != 'runserver':
        return True
    return '--noreload' not in argv and os.environ.get('RUN_MAIN') != 'true'
