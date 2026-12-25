from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from subscription_app.models import AICreditPack
from subscription_app.repositories.ai_credit_pack_repository import (
    AICreditPackRepository,
)


class AICreditPackInUseError(Exception):
    pass


class AICreditPackConflictError(Exception):
    pass


class AICreditPackService:
    @staticmethod
    def get_all():
        return AICreditPackRepository.get_all()

    @staticmethod
    def get_by_id(pack_id, for_update=False):
        pack = AICreditPackRepository.get_by_id(
            pack_id,
            for_update=for_update,
        )
        if pack is None:
            raise ValidationError("AI credit package not found.")
        return pack

    @staticmethod
    def _ensure_unique_name(name, pack_id=None):
        duplicates = AICreditPack.objects.filter(name__iexact=name)
        if pack_id is not None:
            duplicates = duplicates.exclude(pk=pack_id)
        if duplicates.exists():
            raise ValidationError(
                {"name": "A package with this name already exists."}
            )

    @staticmethod
    def create(**data):
        AICreditPackService._ensure_unique_name(data["name"])
        try:
            return AICreditPackRepository.create(**data)
        except IntegrityError as error:
            raise AICreditPackConflictError from error

    @staticmethod
    @transaction.atomic
    def update(pack_id, **data):
        pack = AICreditPackService.get_by_id(pack_id, for_update=True)
        if "name" in data:
            AICreditPackService._ensure_unique_name(
                data["name"],
                pack_id=pack.pk,
            )
        try:
            return AICreditPackRepository.update(pack, **data)
        except IntegrityError as error:
            raise AICreditPackConflictError from error

    @staticmethod
    @transaction.atomic
    def delete(pack_id):
        pack = AICreditPackService.get_by_id(pack_id, for_update=True)
        purchase_count = pack.payment_records.count()
        if purchase_count:
            raise AICreditPackInUseError(
                "This package has payment history and cannot be deleted. "
                "Deactivate it instead."
            )
        AICreditPackRepository.delete(pack)
