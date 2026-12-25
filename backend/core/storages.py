from cloudinary_storage.storage import (
    MediaCloudinaryStorage,  # type: ignore[import-not-found]
)


class RawCloudinaryStorage(MediaCloudinaryStorage):

    def _get_resource_type(self, name):
        return "raw"


class OfferLetterCloudinaryStorage(RawCloudinaryStorage):
    pass


class AudioCloudinaryStorage(RawCloudinaryStorage):
    pass