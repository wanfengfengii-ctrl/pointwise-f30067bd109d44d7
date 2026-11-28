import base64
import json
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile


class InvalidPhotoReference(ValueError):
    pass


@dataclass(frozen=True)
class PhotoCatalog:
    images: dict[str, bytes]

    def resolve(self, reference: str) -> str:
        if reference not in self.images:
            raise InvalidPhotoReference(f'相册中没有照片 {reference}。')
        return reference

    def read_image(self, reference: str) -> bytes:
        return self.images[self.resolve(reference)]


def load_catalog(manifest_path: Path, manifest: dict | None = None) -> PhotoCatalog:
    manifest_path = Path(manifest_path)
    if manifest is None:
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    archive_name = manifest['archive']
    if Path(archive_name).name != archive_name:
        raise ValueError('照片包应位于相册清单旁。')
    encoded = manifest_path.with_name(archive_name).read_bytes()
    archive = base64.b64decode(b''.join(encoded.split()), validate=True)
    images = {}
    with ZipFile(BytesIO(archive)) as package:
        for reference, member in manifest['album'].items():
            if not reference or not reference.isprintable():
                raise ValueError('相册引用须是非空可打印文本。')
            content = package.read(member)
            if not content.startswith(b'\x89PNG\r\n\x1a\n'):
                raise ValueError(f'相册照片 {reference} 应为 PNG。')
            images[reference] = content
    return PhotoCatalog(images)
