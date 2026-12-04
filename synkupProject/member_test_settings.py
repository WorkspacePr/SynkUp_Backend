"""Fast test-only hashing; optionally exercise real PostgreSQL row locks.

Never use this settings module to serve the application.
"""
import os
import dj_database_url
from .settings import *  # noqa: F403

PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}

if os.environ.get('SYNKUP_TEST_DATABASE_URL'):
    DATABASES = {'default': dj_database_url.parse(os.environ['SYNKUP_TEST_DATABASE_URL'])}
