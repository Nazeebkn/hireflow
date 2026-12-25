from django.db import transaction

from subscription_app.models import AICreditPack


class AICreditPackRepository:
    @staticmethod
    def get_all():
        return AICreditPack.objects.all().order_by("credits", "pk")

    @staticmethod
    def get_by_id(pack_id, for_update=False):
        packs = AICreditPack.objects.all()
        if for_update:
            packs = packs.select_for_update()
        return packs.filter(pk=pack_id).first()

    @staticmethod
    @transaction.atomic
    def create(**data):
        return AICreditPack.objects.create(**data)

    @staticmethod
    @transaction.atomic
    def update(pack, **data):
        for field, value in data.items():
            setattr(pack, field, value)
        pack.save(update_fields=list(data) + ["updated_at"])
        return pack

    @staticmethod
    @transaction.atomic
    def delete(pack):
        pack.delete()
