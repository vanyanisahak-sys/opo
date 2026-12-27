import unittest

from pydantic import SecretStr, ValidationError

from usiar.server.config import Settings


class ProductionRedisConfigurationTests(unittest.TestCase):
    def make_settings(self, redis_url: str) -> Settings:
        return Settings(
            environment="production",
            service_name="usiar-api",
            database_url="postgresql+psycopg://app:db-password@db.example.com/usiar?sslmode=verify-full",
            redis_url=redis_url,
            object_store_endpoint="https://objects.example.com",
            object_store_access_key=SecretStr("production-access"),
            object_store_secret_key=SecretStr("production-secret"),
            object_store_secure=True,
            object_store_server_side_encryption="AES256",
            api_key_pepper=SecretStr("p" * 32),
            metrics_token=SecretStr("m" * 32),
        )

    def test_accepts_authenticated_tls_redis(self):
        settings = self.make_settings("rediss://usiar:redis-password@redis.example.com:6380/0")
        self.assertEqual(settings.redis_url, "rediss://usiar:redis-password@redis.example.com:6380/0")

    def test_rejects_plaintext_redis_even_with_password(self):
        with self.assertRaisesRegex(ValidationError, "authenticated rediss"):
            self.make_settings("redis://usiar:redis-password@redis.example.com:6379/0")

    def test_rejects_tls_redis_without_password(self):
        with self.assertRaisesRegex(ValidationError, "authenticated rediss"):
            self.make_settings("rediss://redis.example.com:6380/0")

    def test_rejects_malformed_redis_url(self):
        with self.assertRaises(ValidationError):
            self.make_settings("rediss://[invalid")

    def test_rejects_redis_url_that_disables_certificate_verification(self):
        unsafe_urls = (
            "rediss://usiar:redis-password@redis.example.com:6380/0?ssl_cert_reqs=none",
            "rediss://usiar:redis-password@redis.example.com:6380/0?ssl_check_hostname=false",
            "rediss://usiar:redis-password@redis.example.com:6380/0?ssl_cert_reqs=optional",
        )
        for redis_url in unsafe_urls:
            with self.subTest(redis_url=redis_url):
                with self.assertRaisesRegex(ValidationError, "certificate and hostname verification"):
                    self.make_settings(redis_url)


    def test_rejects_duplicate_or_downgraded_postgres_ssl_mode(self):
        common = {
            "environment": "production",
            "service_name": "usiar-api",
            "redis_url": "rediss://usiar:redis-password@redis.example.com:6380/0",
            "object_store_endpoint": "https://objects.example.com",
            "object_store_access_key": SecretStr("production-access"),
            "object_store_secret_key": SecretStr("production-secret"),
            "object_store_secure": True,
            "object_store_server_side_encryption": "AES256",
            "api_key_pepper": SecretStr("p" * 32),
            "metrics_token": SecretStr("m" * 32),
        }
        unsafe_urls = (
            "postgresql+psycopg://app:password@db.example.com/usiar?sslmode=verify-full&sslmode=disable",
            "postgresql+psycopg://app:password@db.example.com/usiar?sslmode=disable",
            "postgresql+psycopg://app:password@db.example.com/usiar",
        )
        for database_url in unsafe_urls:
            with self.subTest(database_url=database_url):
                with self.assertRaisesRegex(ValidationError, "exactly one sslmode=verify-full"):
                    Settings(database_url=database_url, **common)



if __name__ == "__main__":
    unittest.main()
