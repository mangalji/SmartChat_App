import signal
import time

from django.core.management.base import BaseCommand

from scheduler import updater


class Command(BaseCommand):
    help = 'Run the scheduled-message worker in the foreground (dedicated worker process).'

    def handle(self, *args, **options):
        updater.start()
        self.stdout.write(self.style.SUCCESS('Scheduled-message worker running. Ctrl+C to stop.'))
        signal.signal(signal.SIGTERM, lambda *a: (_ for _ in ()).throw(KeyboardInterrupt()))
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            self.stdout.write('Stopping.')
