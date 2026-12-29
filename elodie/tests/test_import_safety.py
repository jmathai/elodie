import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from PIL import Image


CLI = Path(__file__).resolve().parents[2] / 'elodie.py'


def run_import(source, destination, state, *options):
    state.mkdir(exist_ok=True)
    env = dict(os.environ, ELODIE_APPLICATION_DIRECTORY=str(state))
    return subprocess.run(
        [sys.executable, str(CLI), 'import', '--destination', str(destination),
         *options, str(source)],
        env=env, capture_output=True, text=True,
    )


def make_photo(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new('RGB', (12, 12), color)
    exif = image.getexif()
    exif[36867] = '2020:03:04 05:06:07'
    image.save(path, exif=exif)
    os.utime(path, (1583298367, 1583298367))


def test_import_read_only_source(tmp_path):
    source = tmp_path / 'camera' / 'IMG_0001.jpg'
    make_photo(source, 'red')
    destination = tmp_path / 'library'
    state = tmp_path / 'state'
    original = source.read_bytes()
    source.chmod(0o444)
    source.parent.chmod(0o555)
    before = source.stat()

    try:
        result = run_import(
            source, destination, state, '--album-from-folder', '--time', '2021-01-02'
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert source.read_bytes() == original
        after = source.stat()
        assert (after.st_ino, after.st_mtime_ns, after.st_ctime_ns) == (
            before.st_ino, before.st_mtime_ns, before.st_ctime_ns
        )
        assert list(source.parent.iterdir()) == [source]

        paths = list(destination.rglob('*.jpg'))
        assert len(paths) == 1
        assert paths[0].parent.name == 'camera'
        assert paths[0].name.startswith('2021-01-02_')
        stored = json.loads((state / 'hash.json').read_text())
        assert stored[hashlib.sha256(original).hexdigest()] == str(paths[0])
    finally:
        source.parent.chmod(0o755)
        source.chmod(0o644)


def test_import_preserves_filename_collisions_and_skips_duplicate(tmp_path):
    first = tmp_path / 'backup1' / 'IMG_0001.jpg'
    second = tmp_path / 'backup2' / first.name
    duplicate = tmp_path / 'duplicate.jpg'
    make_photo(first, 'red')
    make_photo(second, 'blue')
    shutil.copyfile(first, duplicate)
    destination = tmp_path / 'library'
    state = tmp_path / 'state'

    result = run_import(first, destination, state)
    assert result.returncode == 0, result.stdout + result.stderr
    original_import, = destination.rglob('*.jpg')
    original_bytes = original_import.read_bytes()

    result = run_import(second, destination, state)
    assert result.returncode == 0, result.stdout + result.stderr
    assert original_import.read_bytes() == original_bytes
    stored = json.loads((state / 'hash.json').read_text())
    second_checksum = hashlib.sha256(second.read_bytes()).hexdigest()
    second_import = Path(stored[second_checksum])
    assert second_import.stem == original_import.stem + '-' + second_checksum[:12]
    with Image.open(second) as original, Image.open(second_import) as imported:
        assert imported.tobytes() == original.tobytes()

    result = run_import(duplicate, destination, state)
    assert result.returncode == 1, result.stdout + result.stderr
    assert set(destination.rglob('*.jpg')) == {original_import, second_import}
    assert json.loads((state / 'hash.json').read_text()) == stored
