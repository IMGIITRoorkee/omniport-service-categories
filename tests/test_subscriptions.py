"""
Tests for storing what a person ticks on the settings page

Run from the service folder with
    python -m unittest discover --start-directory tests
"""

import logging
import unittest
from unittest import mock

import service
from django.contrib.auth.models import User
from django.db import DatabaseError, connection, transaction
from django.db.models import QuerySet
from django.test import TransactionTestCase

from categories.models import Category, UserSubscription
from categories.redisdb import Subscription
from categories.utils.get_subscription import GetSubscription

ACTION = 'emails'


class SubscriptionTestCase(TransactionTestCase):
    """
    An app with a group of two categories, and a category of its own
    """

    def setUp(self):
        service.redis.flushall()
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

        self.person = User.objects.create(username='student')
        app = Category.objects.create(name='App', slug='app')
        group = Category.objects.create(name='Group', slug='group', parent=app)
        Category.objects.create(name='A', slug='a', parent=group)
        Category.objects.create(name='B', slug='b', parent=group)
        Category.objects.create(name='Other', slug='other', parent=app)

    def redis_down(self):
        service.redis_server.connected = False
        self.addCleanup(setattr, service.redis_server, 'connected', True)

    def subscription(self, slug):
        return UserSubscription(
            person=self.person,
            category=Category.objects.get(slug=slug),
            action=ACTION,
        )

    def save_settings(self, *ticked):
        """
        Save the settings page the way the emails and notifications views do
        """

        slugs = Category.objects.values_list('slug', flat=True)
        subscribe, unsubscribe = GetSubscription(
            list(ticked),
            [slug for slug in slugs if slug not in ticked],
            self.person,
            ACTION,
        ).get_should_subscribe()
        for category in unsubscribe:
            self.subscription(category.slug).unsubscribe()
        for category in subscribe:
            self.subscription(category.slug).subscribe()

    def assertStored(self, *slugs):
        self.assertCountEqual(
            UserSubscription.objects.filter(
                person=self.person, action=ACTION
            ).values_list('category__slug', flat=True),
            slugs,
        )

    def assertDelivered(self, *slugs):
        self.assertCountEqual(
            [
                slug for slug in ('a', 'b', 'other')
                if str(self.person.id) in Subscription.fetch_people(slug, ACTION)
            ],
            slugs,
        )


class SettingsTestCase(SubscriptionTestCase):
    """
    A node whose children are all ticked is stored in their place
    """

    def test_ticking_some_children_stores_those_children(self):
        self.save_settings('a', 'other')

        self.assertStored('a', 'other')
        self.assertDelivered('a', 'other')

    def test_ticking_every_child_stores_the_group(self):
        self.save_settings('a', 'b')

        self.assertStored('group')
        self.assertDelivered('a', 'b')

    def test_ticking_everything_stores_the_app(self):
        self.save_settings('a', 'b', 'other')

        self.assertStored('app')
        self.assertDelivered('a', 'b', 'other')

    def test_unticking_one_keeps_the_others(self):
        self.save_settings('a', 'b', 'other')
        self.save_settings('b', 'other')

        self.assertStored('b', 'other')
        self.assertDelivered('b', 'other')

    def test_unticking_everything_stores_nothing(self):
        self.save_settings('a', 'b')
        self.save_settings()

        self.assertStored()
        self.assertDelivered()


class WriteTestCase(SubscriptionTestCase):
    """
    The database and Redis change together or not at all
    """

    def test_subscribing_twice_stores_one_row(self):
        self.assertTrue(self.subscription('group').subscribe())
        self.assertTrue(self.subscription('group').subscribe())

        self.assertStored('group')
        self.assertDelivered('a', 'b')

    def test_unsubscribing_without_a_row_succeeds(self):
        self.assertTrue(self.subscription('group').unsubscribe())

    def test_a_failed_subscribe_leaves_no_row(self):
        self.redis_down()

        self.assertFalse(self.subscription('a').subscribe())

        self.assertStored()

    def test_a_failed_unsubscribe_keeps_the_row(self):
        self.subscription('a').subscribe()
        self.redis_down()

        self.assertFalse(self.subscription('a').unsubscribe())

        self.assertStored('a')

    def test_saving_again_repairs_a_failed_save(self):
        self.redis_down()
        self.save_settings('a')
        service.redis_server.connected = True

        self.save_settings('a')

        self.assertStored('a')
        self.assertDelivered('a')

    def test_a_failed_commit_delivers_nothing(self):
        with mock.patch.object(connection, 'commit', side_effect=DatabaseError):
            self.assertFalse(self.subscription('a').subscribe())

        self.assertStored()
        self.assertDelivered()

    def test_a_failed_delete_changes_nothing(self):
        self.subscription('a').subscribe()

        with mock.patch.object(QuerySet, 'delete', side_effect=DatabaseError):
            self.assertFalse(self.subscription('a').unsubscribe())

        self.assertStored('a')
        self.assertDelivered('a')


class OuterTransactionTestCase(SubscriptionTestCase):
    """
    A caller that is in a transaction of its own
    """

    def test_a_rollback_delivers_nothing(self):
        with transaction.atomic():
            self.subscription('a').subscribe()
            transaction.set_rollback(True)

        self.assertStored()
        self.assertDelivered()

    def test_unsubscribing_after_subscribing_delivers_nothing(self):
        with transaction.atomic():
            self.subscription('a').subscribe()
            self.subscription('a').unsubscribe()

        self.assertStored()
        self.assertDelivered()

    def test_a_failed_subscribe_does_not_fail_the_caller(self):
        self.redis_down()

        with transaction.atomic():
            self.subscription('a').subscribe()

        self.assertStored()


if __name__ == '__main__':
    unittest.main()
