import logging

from django.conf import settings
from django.test.runner import DiscoverRunner


class ShopTestRunner(DiscoverRunner):
    """Test runner with a fast password hasher and quiet application logs.

    Production hashing (PBKDF2, ~1s per hash here) is unchanged; only the test
    process swaps it. Tests that assert on logs use ``assertLogs``, which
    works regardless of the root level set here.
    """

    def setup_test_environment(self, **kwargs):
        super().setup_test_environment(**kwargs)
        self._old_hashers = settings.PASSWORD_HASHERS
        settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
        self._old_level = logging.getLogger().level
        logging.getLogger().setLevel(logging.ERROR)
        logging.getLogger("django.security.csrf").setLevel(logging.ERROR)

    def teardown_test_environment(self, **kwargs):
        settings.PASSWORD_HASHERS = self._old_hashers
        logging.getLogger().setLevel(self._old_level)
        super().teardown_test_environment(**kwargs)
