from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core.models import Bottle


TERROIR_OPTIONS = (
    {
        "region": "Chablis",
        "vintage": "2022",
        "soil_type": "Kimmeridgian limestone",
        "grapes": "Chardonnay",
        "harvest_date": "2022-09-15",
        "elevation": "150m",
        "climate": "Cool continental",
        "rainfall": "650mm",
        "sun_exposure": "South-facing",
    },
    {
        "region": "Burgundy",
        "vintage": "2021",
        "soil_type": "Clay-limestone",
        "grapes": "Pinot Noir",
        "harvest_date": "2021-09-20",
        "elevation": "200m",
        "climate": "Temperate continental",
        "rainfall": "700mm",
        "sun_exposure": "East-facing",
    },
    {
        "region": "Champagne",
        "vintage": "2020",
        "soil_type": "Chalk",
        "grapes": "Pinot Meunier",
        "harvest_date": "2020-09-10",
        "elevation": "100m",
        "climate": "Cool continental",
        "rainfall": "600mm",
        "sun_exposure": "South-facing",
    },
)

BATCH_IDS = ("BATCH_001", "BATCH_002", "BATCH_003")


class Command(BaseCommand):
    help = "Add synthetic bottle records to a disposable local SQLite database"

    def add_arguments(self, parser):
        parser.add_argument(
            "--count",
            type=int,
            default=10,
            help="Number of synthetic bottles to create (default: 10)",
        )

    def handle(self, *args, **options):
        count = options["count"]
        if count < 0:
            raise CommandError("--count must be a non-negative integer.")
        if (
            not settings.DEBUG
            or settings.DATABASES["default"]["ENGINE"] != "django.db.backends.sqlite3"
        ):
            raise CommandError(
                "Synthetic bottles may only be added with DEBUG enabled and SQLite."
            )
        if count == 0:
            self.stdout.write("No bottles requested.")
            return

        user, user_created = User.objects.get_or_create(
            username="test_user",
            defaults={"email": "test@example.invalid"},
        )
        if user_created or user.password == "testpassword123":
            user.set_unusable_password()
            user.save(update_fields=["password"])
        if user_created:
            self.stdout.write(self.style.SUCCESS(f"Created test user: {user.username}"))

        created_registered = 0
        created_unregistered = 0
        skipped_existing = 0
        for index in range(count):
            is_registered = index % 2 == 1
            bottle_id = f"TEST_{index + 1:03d}"
            _, created = Bottle.objects.get_or_create(
                bottle_id=bottle_id,
                defaults={
                    "batch_id": BATCH_IDS[index % len(BATCH_IDS)],
                    "production_date": date.today()
                    - timedelta(days=30 + (index * 37) % 701),
                    "terroir_data": TERROIR_OPTIONS[index % len(TERROIR_OPTIONS)],
                    "registered": is_registered,
                    "registered_to": user if is_registered else None,
                    "registration_date": timezone.now() if is_registered else None,
                },
            )
            if not created:
                skipped_existing += 1
            elif is_registered:
                created_registered += 1
            else:
                created_unregistered += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Created {created_registered} registered and "
                f"{created_unregistered} unregistered bottles; "
                f"skipped {skipped_existing} existing IDs."
            )
        )
