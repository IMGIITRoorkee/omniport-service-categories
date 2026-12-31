import logging

import swapper
from django.db import models, transaction

from formula_one.models.base import Model
from categories.redisdb import Subscription

logger = logging.getLogger('categories')


class UserSubscription(Model):
    """
    Store subscription of a person to an app's subcategory
    """

    person = models.ForeignKey(
        to=swapper.get_model_name('kernel', 'Person'),
        db_index=True,
        on_delete=models.CASCADE,
    )
    category = models.ForeignKey(
        to='categories.Category',
        on_delete=models.CASCADE,
    )
    action = models.CharField(
        max_length=127,
    )

    class Meta:
        """
        Meta class for 'UserSubscription' model
        """

        unique_together = ('person', 'category', 'action')

    def __str__(self):
        return f'{self.action}' \
            f': {self.person.full_name} ' \
            f'- {self.category.slug}'

    def _grant_delivery(self, created):
        """
        Add the person to the communication store
        :param created: whether subscribing created the row, which is then
        removed on a failure, as settings never subscribes to a stored row again
        :return: success True/False
        """

        row = self.__class__.objects.filter(
            person=self.person,
            category=self.category,
            action=self.action,
        )
        try:
            # The same transaction may have unsubscribed the person again
            if row.exists():
                Subscription(
                    category_slug=self.category.slug,
                    person_id=self.person.id,
                    action=self.action,
                ).save()
        except Exception:
            logger.exception(
                'Could not subscribe person %s to %s for %s',
                self.person_id, self.category.slug, self.action,
            )
            if created:
                row.delete()
            return False

        return True

    def subscribe(self):
        """
        Custom create method to sync database and communication-store
        entries
        :return: success True/False, not counting the communication store
        when called inside a transaction, as that is written on its commit
        """

        # Delivery is granted on commit of the outermost transaction, never
        # earlier, so that a rollback cannot leave someone being delivered to
        # with no row behind it
        granted = []
        try:
            with transaction.atomic():
                _, created = self.__class__.objects.get_or_create(
                    person=self.person,
                    category=self.category,
                    action=self.action,
                )
                transaction.on_commit(
                    lambda: granted.append(self._grant_delivery(created))
                )
        except Exception:
            logger.exception(
                'Could not subscribe person %s to %s for %s',
                self.person_id, self.category.slug, self.action,
            )
            return False

        return all(granted)

    def unsubscribe(self):
        """
        Custom delete method to sync sync database and communication-store
        entries
        :return: success True/False
        """

        try:
            with transaction.atomic():
                self.__class__.objects.filter(
                    person=self.person,
                    category=self.category,
                    action=self.action,
                ).delete()
                Subscription(
                    person_id=self.person.id,
                    category_slug=self.category.slug,
                    action=self.action,
                ).delete()
        except Exception:
            logger.exception(
                'Could not unsubscribe person %s from %s for %s',
                self.person_id, self.category.slug, self.action,
            )
            return False

        return True
