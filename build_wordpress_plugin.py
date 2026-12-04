"""Build a deterministic review-gate ZIP; never install it or connect to WordPress."""
import argparse
import hashlib
import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def package_bytes(root=None):
    root = Path(root) if root is not None else Path(__file__).parent/'wordpress/ponte-affiliate-review'
    if root.is_symlink():
        raise ValueError('Linked plugin source')
    root = root.resolve()
    stream = io.BytesIO()
    with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as archive:
        for name in ('ponte-affiliate-review.php', 'README.md'):
            path = root/name
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError('Unsafe plugin source')
            entry = ZipInfo('ponte-affiliate-review/'+name, (2026,12,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, path.read_bytes())
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    data = package_bytes()
    with args.output.open('xb') as stream:
        stream.write(data)
    print('SHA256', hashlib.sha256(data).hexdigest(), args.output.name)


if __name__ == '__main__':
    main()
