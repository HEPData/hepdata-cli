import errno
import io
import tarfile

import pytest

import hepdata_cli.api as api
from hepdata_cli.api import is_downloadable, getFilename_fromCd


def test_is_downloadable(hepdata_mock):
    hepdata_mock.head('https://www.google.com/', headers={'content-type': 'text/html'})
    assert is_downloadable("https://www.google.com/") is False


def test_getFilename_fromCd_success():
    assert getFilename_fromCd("filename=HEPData-ins1309874-v1-csv.tar.gz") == 'HEPData-ins1309874-v1-csv.tar.gz'


def test_getFilename_fromCd_None1():
    assert getFilename_fromCd("") is None


def test_getFilename_fromCd_None2():
    assert getFilename_fromCd("file=HEPData-ins1309874-v1-csv.tar.gz") is None


def test_mkdir_creates_directory(tmp_path):
    directory = tmp_path / 'created'

    api.mkdir(str(directory))

    assert directory.is_dir()


def test_mkdir_ignores_directory_created_race(monkeypatch, tmp_path):
    directory = str(tmp_path / 'created')

    monkeypatch.setattr(api.os.path, 'exists', lambda path: False)

    def makedirs_with_race(path):
        raise OSError(errno.EEXIST, 'directory already exists', path)

    monkeypatch.setattr(api.os, 'makedirs', makedirs_with_race)

    api.mkdir(directory)


def test_mkdir_raises_on_other_os_error(monkeypatch, tmp_path):
    directory = str(tmp_path / 'created')

    monkeypatch.setattr(api.os.path, 'exists', lambda path: False)

    def makedirs_with_error(path):
        raise OSError(errno.EACCES, 'permission denied', path)

    monkeypatch.setattr(api.os, 'makedirs', makedirs_with_error)

    with pytest.raises(Exception):
        api.mkdir(directory)


def test_download_url_strips_quotes_from_filename(monkeypatch, tmp_path):
    response = type('Response', (), {
        'url': 'https://downloads.example.test/file.txt',
        'headers': {'content-disposition': 'attachment; filename="quoted name.txt"'},
        'content': b'mocked content',
    })()
    monkeypatch.setattr(api, 'is_downloadable', lambda url: True)
    monkeypatch.setattr(api, 'resilient_requests', lambda *args, **kwargs: response)

    files = api.download_url('https://downloads.example.test/file.txt', str(tmp_path))

    assert files == [str(tmp_path / 'quoted name.txt')]
    assert (tmp_path / 'quoted name.txt').read_bytes() == b'mocked content'


def test_download_url_rejects_archive_path_traversal(monkeypatch, tmp_path):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode='w:gz') as tar:
        content = b'outside the download directory'
        info = tarfile.TarInfo('../escaped.txt')
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))

    response = type('Response', (), {
        'url': 'https://downloads.example.test/test.tar.gz',
        'headers': {'content-disposition': 'attachment; filename=test.tar.gz'},
        'content': archive.getvalue(),
    })()
    monkeypatch.setattr(api, 'is_downloadable', lambda url: True)
    monkeypatch.setattr(api, 'resilient_requests', lambda *args, **kwargs: response)
    monkeypatch.setattr(tarfile.TarFile, 'extractall', lambda *args, **kwargs: None)
    archive_path = tmp_path / 'test.tar.gz'

    with pytest.raises(Exception, match='Attempted path traversal'):
        api.download_url('https://downloads.example.test/test.tar.gz', str(tmp_path))

    assert not archive_path.exists()
    assert not (tmp_path.parent / 'escaped.txt').exists()
