"""Signing credentials, owner configuration and durable signed ingress."""
import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core_upm.models import Project, Repository, ScmBinding, ScmIngress
from core_upm.services.affected_control import ControlConflict


def _cipher():
    key = settings.F4_WEBHOOK_ENCRYPTION_KEY
    if not key:
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)


def encrypt_secret(secret):
    return _cipher().encrypt(secret.encode())


def decrypt_secret(ciphertext):
    return _cipher().decrypt(bytes(ciphertext)).decode()


def _signature_matches(ciphertext, signature, body):
    if not ciphertext or not isinstance(signature, str) or not re.fullmatch(r"sha256=[a-f0-9]{64}", signature):
        return False
    try:
        secret = decrypt_secret(ciphertext)
    except (ValueError, InvalidToken):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@transaction.atomic
def configure_binding(project_id, owner_id, repository_id, *, new_repository=False,
                      provision=False, rotate=False, retire=False, enabled=None, token=None):
    project = Project.objects.select_for_update().get(pk=project_id)
    if project.user_id != owner_id:
        raise ControlConflict("project_access_denied")
    repo = Repository.objects.get(pk=repository_id, project=project)
    binding, created = ScmBinding.objects.select_for_update().get_or_create(
        project=project, defaults={"repository": repo, "tracked_ref": f"refs/heads/{repo.branch}",
                                  "billing_user_id": owner_id, "signed_only": new_repository}
    )
    if binding.repository_id != repo.pk or binding.tracked_ref != f"refs/heads/{repo.branch}":
        raise ControlConflict("binding_mismatch")
    if rotate and not binding.signing_secret:
        raise ControlConflict("signing_not_provisioned")
    if rotate and binding.previous_signing_secret and binding.previous_secret_expires_at > timezone.now():
        raise ControlConflict("rotation_in_progress")
    if retire:
        if not binding.current_secret_verified_at:
            raise ControlConflict("signing_not_verified")
        binding.previous_signing_secret = None
        binding.previous_secret_expires_at = None
    plaintext = None
    if created or provision or rotate:
        if not binding.signing_secret or rotate:
            plaintext = secrets.token_urlsafe(32)
            if rotate and binding.signed_only:
                binding.previous_signing_secret = binding.signing_secret
                binding.previous_secret_expires_at = timezone.now() + timedelta(seconds=settings.F4_SECRET_OVERLAP_SECONDS)
                binding.current_secret_verified_at = None
            binding.signing_secret = encrypt_secret(plaintext)
    if token:
        binding.credential_ref = base64.urlsafe_b64encode(encrypt_secret(token)).decode()
        binding.last_error = ""
        binding.poll_failure_count = 0
        binding.poll_etag = ""
        binding.next_poll_at = None
    if enabled is not None:
        if enabled and (not settings.F4_ROLLOUT_ENABLED or not binding.signed_only or not binding.signed_verified_at):
            raise ControlConflict("binding_not_ready")
        if enabled and not binding.f4_enabled:
            jitter = int(hashlib.sha256(str(binding.pk).encode()).hexdigest()[:8], 16) % settings.F4_POLL_INTERVAL_SECONDS
            binding.next_poll_at = timezone.now() + timedelta(seconds=jitter)
        binding.f4_enabled = enabled
    binding.billing_user_id = owner_id
    binding.control_revision += 1
    binding.save()
    return binding, plaintext


def github_token(binding):
    if not binding.credential_ref:
        return None
    return decrypt_secret(base64.urlsafe_b64decode(binding.credential_ref))


def binding_response(binding, plaintext=None):
    result = {
        "binding_id": str(binding.pk), "f4_enabled": binding.f4_enabled,
        "signing_mode": "signed_only" if binding.signed_only else "legacy_migration",
        "signed_verified": bool(binding.signed_verified_at),
    }
    if plaintext is not None:
        result["webhook_secret"] = plaintext
        result["webhook_setup"] = "Set this secret on the existing GitHub webhook; send a signed delivery."
    return result


@transaction.atomic
def authenticate_signed(binding_id, signature, body):
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    current = _signature_matches(binding.signing_secret, signature, body)
    previous = (
        binding.previous_secret_expires_at is not None
        and binding.previous_secret_expires_at > timezone.now()
        and _signature_matches(binding.previous_signing_secret, signature, body)
    )
    if not current and not previous:
        raise ControlConflict("invalid_signature")
    if current and (not binding.signed_only or not binding.current_secret_verified_at):
        binding.signed_only = True
        binding.signed_verified_at = binding.signed_verified_at or timezone.now()
        binding.current_secret_verified_at = timezone.now()
        binding.control_revision += 1
        binding.save(update_fields=["signed_only", "signed_verified_at", "current_secret_verified_at", "control_revision"])
    return binding


def parse_tracked_push(binding, event, delivery, body):
    if event != "push":
        return None
    try:
        payload = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise ControlConflict("invalid_request")
    if not isinstance(payload, dict):
        raise ControlConflict("invalid_request")
    if payload.get("ref") != binding.tracked_ref or payload.get("deleted") is True:
        return None
    head = payload.get("after", "")
    if head == "0" * 40:
        return None
    if not isinstance(head, str) or not re.fullmatch("[a-f0-9]{40}", head) or not delivery or len(delivery) > 110:
        raise ControlConflict("invalid_request")
    before = payload.get("before", "")
    if not isinstance(before, str) or not re.fullmatch("[a-f0-9]{40}", before):
        before = ""
    return head, before, payload.get("forced") is True


@transaction.atomic
def _record_delivery(binding_id, delivery, head, before, force_push):
    binding = ScmBinding.objects.select_for_update().get(pk=binding_id)
    ingress, _ = ScmIngress.objects.get_or_create(
        binding=binding, delivery_id=f"github:{delivery}",
        defaults={"head_commit": head, "before_commit": before, "force_push": force_push,
                  "f4_requested": binding.f4_enabled and settings.F4_ROLLOUT_ENABLED},
    )
    if ingress.head_commit != head or ingress.before_commit != before or ingress.force_push != force_push:
        raise ControlConflict("delivery_conflict")
    return ingress.pk


def enqueue_signed_push(binding_id, delivery, head, before, force_push, enqueue):
    ingress_id = _record_delivery(binding_id, delivery, head, before, force_push)
    with transaction.atomic():
        ScmBinding.objects.select_for_update().get(pk=binding_id)
        ingress = ScmIngress.objects.select_for_update().get(pk=ingress_id)
        if ingress.accepted_at or ingress.processed_at:
            return ingress, False
        # The ingress row survives a broker failure; the accepted marker does not.
        enqueue(ingress.pk)
        ingress.accepted_at = timezone.now()
        ingress.save(update_fields=["accepted_at"])
        return ingress, True
