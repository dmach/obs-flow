import base64
import hashlib
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models


class UserManager(BaseUserManager):
    def create_user(self, username, password=None, **extra_fields):
        if not username:
            raise ValueError("The Username field must be set")
        user = self.model(username=username, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.password = None
        user.save(using=self._db)
        return user

    def create_superuser(self, username, password=None, **extra_fields):
        return self.create_user(username, password, **extra_fields)


class User(AbstractBaseUser):
    class AccountType(models.TextChoices):
        HUMAN = "human", "Human"
        BOT = "bot", "Bot"
        SYSTEM = "system", "System"

    username = models.CharField(max_length=150, unique=True)
    username_lower = models.CharField(max_length=150, unique=True)
    password = models.CharField(max_length=128, null=True, blank=True)
    email = models.EmailField(unique=True, null=True, blank=True)
    full_name = models.CharField(max_length=255, null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    oidc_sub = models.CharField(max_length=255, unique=True, null=True, blank=True)
    is_local_account = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    account_type = models.CharField(
        max_length=10,
        choices=AccountType.choices,
        default=AccountType.HUMAN,
    )

    objects = UserManager()

    USERNAME_FIELD = "username"
    REQUIRED_FIELDS = []

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(is_local_account=True) | models.Q(is_local_account=False, password__isnull=True),
                name="external_users_must_have_null_password"
            )
        ]

    def has_usable_password(self):
        if self.password is None:
            return False
        return super().has_usable_password()

    def check_password(self, raw_password):
        if self.password is None:
            return False
        return super().check_password(raw_password)

    @property
    def implicit_personal_org(self):
        from core.models import Org
        org, _ = Org.objects.get_or_create(
            user=self,
            defaults={"name": f"~{self.username}"},
        )
        return org

    def save(self, *args, **kwargs):
        self.username_lower = self.username.lower()
        super().save(*args, **kwargs)

    @property
    def theme_preference(self):
        try:
            return self.preferences.theme
        except UserPreferences.DoesNotExist:
            return "auto"

    @property
    def font_size_preference(self):
        try:
            return self.preferences.font_size
        except UserPreferences.DoesNotExist:
            return 14

    @property
    def page_size(self):
        try:
            return self.preferences.page_size
        except UserPreferences.DoesNotExist:
            return 100

    def __str__(self):
        return self.username


class Group(models.Model):
    name = models.CharField(max_length=150)
    name_lower = models.CharField(max_length=150, unique=True)
    email = models.EmailField(null=True, blank=True)
    description = models.TextField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        self.name_lower = self.name.lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class UserGroup(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="user_groups")
    group = models.ForeignKey(Group, on_delete=models.CASCADE, related_name="group_users")

    class Meta:
        unique_together = ("user", "group")

    def __str__(self):
        return f"{self.user.username} in {self.group.name}"


class Token(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="tokens")
    last_eight = models.CharField(max_length=8)
    token_hash = models.CharField(max_length=64, unique=True)
    description = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Token for {self.user.username} (flow-...{self.last_eight})"


class UserPreferences(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="preferences")
    theme = models.CharField(
        max_length=10,
        choices=[("auto", "Auto"), ("light", "Light"), ("dark", "Dark")],
        default="auto",
    )
    font_size = models.IntegerField(default=14)
    page_size = models.IntegerField(default=100)

    def __str__(self):
        return f"Preferences for {self.user.username}"


class SSHKey(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ssh_keys")
    name = models.CharField(max_length=255)
    public_key = models.TextField()
    fingerprint = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        key_parts = self.public_key.strip().split()
        if len(key_parts) < 2:
            raise ValidationError("Invalid SSH public key format (expected '<type> <base64-key>')")
        _key_type, b64_key = key_parts[0], key_parts[1]
        try:
            key_bytes = base64.b64decode(b64_key)
            fp = hashlib.sha256(key_bytes).digest()
            self.fingerprint = f"SHA256:{base64.b64encode(fp).decode('ascii').rstrip('=')}"
        except Exception as e:
            raise ValidationError(f"Invalid SSH public key: {e}")

    def save(self, *args, **kwargs):
        if not self.fingerprint:
            self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user.username} - {self.name} ({self.fingerprint})"


from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender=User)
def create_user_personal_org(sender, instance, created, raw=False, **kwargs):
    if created and not raw:
        from core.models import Org
        Org.objects.get_or_create(
            user=instance,
            defaults={"name": f"~{instance.username}"},
        )


