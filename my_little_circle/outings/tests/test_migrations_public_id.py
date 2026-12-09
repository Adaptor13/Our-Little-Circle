"""Migrations 0016–0019 backfill unique public_ids onto existing outings and
rewrite stored notification links, as they must on the live SQLite database."""

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

BEFORE = [("outings", "0015_create_missing_profiles")]
AFTER = [("outings", "0019_notification_urls_public_id")]


class PublicIdMigrationTests(TransactionTestCase):
    def migrate(self, targets):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(targets)
        return executor.loader.project_state(targets).apps

    def setUp(self):
        old_apps = self.migrate(BEFORE)
        # Always leave the schema at the latest state for the following tests.
        self.addCleanup(self.migrate, executor_latest_targets())

        User = old_apps.get_model("auth", "User")
        Outing = old_apps.get_model("outings", "Outing")
        Notification = old_apps.get_model("outings", "Notification")

        owner = User.objects.create(username="legacy-owner")
        self.outings = [
            Outing.objects.create(title=f"Legacy {i}", owner=owner) for i in range(3)
        ]
        first, second = self.outings[0], self.outings[1]
        self.notes = {
            "detail": Notification.objects.create(
                recipient=owner, kind="activity_added", message="m",
                outing=first, url=f"/{first.pk}/#activities",
            ),
            "requests": Notification.objects.create(
                recipient=owner, kind="join_requested", message="m",
                outing=second, url=f"/outings/{second.pk}/requests/",
            ),
            "friend": Notification.objects.create(
                recipient=owner, kind="friend_request", message="m", url="/friends/",
            ),
        }

    def test_backfills_unique_uuids_and_rewrites_links(self):
        new_apps = self.migrate(AFTER)
        Outing = new_apps.get_model("outings", "Outing")
        Notification = new_apps.get_model("outings", "Notification")

        rows = list(Outing.objects.order_by("pk").values_list("pk", "public_id"))
        self.assertEqual([pk for pk, _ in rows], [o.pk for o in self.outings])
        ids = [public_id for _, public_id in rows]
        self.assertNotIn(None, ids)
        self.assertEqual(len(set(ids)), len(ids))

        by_pk = dict(rows)
        first, second = self.outings[0].pk, self.outings[1].pk
        self.assertEqual(
            Notification.objects.get(pk=self.notes["detail"].pk).url,
            f"/{by_pk[first]}/#activities",
        )
        self.assertEqual(
            Notification.objects.get(pk=self.notes["requests"].pk).url,
            f"/outings/{by_pk[second]}/requests/",
        )
        self.assertEqual(Notification.objects.get(pk=self.notes["friend"].pk).url, "/friends/")

        # The new field is enforced as unique and required after the migration.
        field = Outing._meta.get_field("public_id")
        self.assertTrue(field.unique)
        self.assertFalse(field.null)

    def test_reverse_migration_restores_integer_links(self):
        self.migrate(AFTER)
        old_apps = self.migrate([("outings", "0018_outing_public_id_unique")])
        Notification = old_apps.get_model("outings", "Notification")
        self.assertEqual(
            Notification.objects.get(pk=self.notes["detail"].pk).url,
            f"/{self.outings[0].pk}/#activities",
        )


def executor_latest_targets():
    executor = MigrationExecutor(connection)
    return executor.loader.graph.leaf_nodes()
