"""
Loads the service into a small Django project, with a database and a Redis
that live in memory, so that the tests run its real code
"""

import importlib.util
import pathlib
import sys
import types

import django
import django_redis
import fakeredis
from django.apps import AppConfig
from django.conf import settings
from django.core.management import call_command
from django.db import models

SERVICE_PATH = pathlib.Path(__file__).resolve().parent.parent

redis_server = fakeredis.FakeServer()
redis = fakeredis.FakeStrictRedis(server=redis_server)


class CategoriesConfig(AppConfig):
    """
    Stands in for apps.py, which needs the backend
    """

    name = 'categories'


settings.configure(
    INSTALLED_APPS=[
        'django.contrib.auth',
        'django.contrib.contenttypes',
        'mptt',
        'service.CategoriesConfig',
    ],
    DATABASES={
        'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'},
    },
    DEFAULT_AUTO_FIELD='django.db.models.AutoField',
    KERNEL_PERSON_MODEL='auth.User',
    # The tables come from the models, as formula_one's columns are missing
    MIGRATION_MODULES={'categories': None},
)

django_redis.get_redis_connection = lambda alias: redis
sys.modules['formula_one'] = types.ModuleType('formula_one')
sys.modules['formula_one.models'] = types.ModuleType('formula_one.models')
sys.modules['formula_one.models.base'] = types.SimpleNamespace(Model=models.Model)

# The checkout can have any folder name, but the code imports itself by this one
_spec = importlib.util.spec_from_file_location(
    'categories',
    SERVICE_PATH / '__init__.py',
    submodule_search_locations=[str(SERVICE_PATH)],
)
sys.modules['categories'] = importlib.util.module_from_spec(_spec)

django.setup()
call_command('migrate', run_syncdb=True, verbosity=0)
