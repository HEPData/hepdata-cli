# -*- coding: utf-8 -*-

import io
import json
import pytest
import os
import shutil
import tarfile
import tempfile
from unittest.mock import patch

from click.testing import CliRunner

from hepdata_cli.api import SITE_URL, Client, download_url, mkdir
from hepdata_cli.cli import cli


# initial clean up

def cleanup(directory):
    for filename in os.listdir(directory):
        file_path = os.path.join(directory, filename)
        try:
            if os.path.isfile(file_path) or os.path.islink(file_path):
                os.unlink(file_path)
            elif os.path.isdir(file_path):
                shutil.rmtree(file_path)
        except Exception as e:
            print('Failed to delete %s. Reason: %s' % (file_path, e))
    assert len(os.listdir(directory)) == 0
    os.rmdir(directory)


test_download_dir = './.pytest_downloads/'
mkdir(test_download_dir)  # in case it is not there
cleanup(test_download_dir)


# arguments for testing

test_api_download_arguments = [
    (["73322"], "json", "hepdata", ''),
    ("1222326 1694381", "csv", "inspire", ''), # str
    (["1222326"], "csv", "inspire", ''), # list
    ({"1222326"}, "csv", "inspire", ''), # set
    (("1222326"), "csv", "inspire", ''), # tuple
    (["61434"], "yaml", "hepdata", "Table1"),
    (["1762350"], "yoda", "inspire", "Number density and Sum p_T pT>0.15 GeV/c"),
    (["2862529"], "yoda.h5", "inspire", "95% CL upper limit on XSEC times BF"),
    (["2862529"], "yoda.h5", "inspire", '')
]

test_api_find_download_arguments = [
    ("json", "hepdata", str),
    ("csv",  "inspire", list),
    ("yaml", "inspire", set),
    ("yoda",  "hepdata",   tuple),
]

test_cli_download_arguments = [
    (["2862529"], "json", "inspire", ''),
    (["1222326"], "root", "inspire", ''),
    (["61434"], "yaml", "hepdata", "Table2"),
]


# api testing

def download_and_test(client, id_list, file_format, ids, table, test_download_dir):
    path_map = client.download(id_list, file_format, ids, table, test_download_dir)
    file_paths = [fp for fps in path_map.values() for fp in fps]
    assert len(os.listdir(test_download_dir)) > 0
    assert all(os.path.exists(fp) for fp in file_paths)
    cleanup(test_download_dir)

@pytest.mark.parametrize("id_list, file_format, ids, table", test_api_download_arguments)
def test_api_download(id_list, file_format, ids, table):
    test_download_dir = './.pytest_downloads/'
    mkdir(test_download_dir)
    assert len(os.listdir(test_download_dir)) == 0
    client = Client(verbose=True)
    download_and_test(client, id_list, file_format, ids, table, test_download_dir)


@pytest.mark.parametrize('table, redirected, expected', [
    ('95% CL', '95%2525%20CL', '95%25%20CL'),
    ('95% CL', '95%25%20CL', '95%25%20CL'),
    ('literal %25', 'literal%20%2525', 'literal%20%2525'),
    ('literal %25', 'literal%20%252525', 'literal%20%2525'),
    ('A/B 10% + 20%', 'A/B%2010%2525%20+%2020%2525', 'A/B%2010%25%20+%2020%25'),
])
def test_table_redirect_encoding(hepdata_mock, tmp_path, table, redirected, expected):
    path = '/download/table/ins2862529/{}/1/csv'
    hepdata_mock.get(SITE_URL + '/record/ins2862529', status_code=302,
                     headers={'Location': path.format(redirected)})
    if redirected != expected:
        # A correction after following the redirect would be too late.
        hepdata_mock.get(SITE_URL + path.format(redirected), status_code=404)

    files = Client().download(['2862529'], 'csv', 'inspire', table, str(tmp_path))

    assert files['2862529'] == [str(tmp_path / 'HEPData-ins2862529-table.csv')]
    downloads = [r.url for r in hepdata_mock.request_history if '/download/' in r.url]
    assert downloads
    assert set(downloads) == {SITE_URL + path.format(expected)}


def test_percent_table_redirect_preserves_final_json_url(hepdata_mock, tmp_path):
    table_url = SITE_URL + '/download/table/61434/95%25/1/json'
    data_url = SITE_URL + '/record/data/61434/101/1/?label=%2525'
    hepdata_mock.get(SITE_URL + '/record/61434', status_code=302, headers={'Location': table_url})
    hepdata_mock.get(table_url, status_code=302, headers={'Location': data_url})
    hepdata_mock.get(data_url, json={'name': '95%'})

    Client().download(['61434'], 'json', 'hepdata', '95%', str(tmp_path))

    assert hepdata_mock.last_request.url == data_url
    assert json.loads((tmp_path / 'HEPData-61434-v1-101.json').read_text()) == {'name': '95%'}


@pytest.fixture
def table_json_redirects(hepdata_mock):
    """The table data endpoint returns inline JSON without Content-Disposition."""
    tables = {'Table1': 101, 'Table2': 102}
    for table, data_id in tables.items():
        data_url = f'{SITE_URL}/record/data/61434/{data_id}/1/'
        hepdata_mock.get(f'{SITE_URL}/download/table/61434/{table}/1/json',
                         status_code=302, headers={'Location': data_url})
        hepdata_mock.get(data_url, json={'name': table}, headers={'Content-Type': 'application/json'})
    return tables


def test_download_table_json_redirect(table_json_redirects, tmp_path):
    client = Client()
    for table, data_id in table_json_redirects.items():
        files = client.download(['61434'], 'json', 'hepdata', table, str(tmp_path))
        assert files == {'61434': [str(tmp_path / f'HEPData-61434-v1-{data_id}.json')]}

    assert json.loads((tmp_path / 'HEPData-61434-v1-101.json').read_text())['name'] == 'Table1'
    assert json.loads((tmp_path / 'HEPData-61434-v1-102.json').read_text())['name'] == 'Table2'


@pytest.mark.parametrize('path', [
    '/download/table/61434/{table}/1/json',
    '/record/61434?format=json&table={table}',
])
def test_download_url_table_json_redirect(path, table_json_redirects, tmp_path):
    files = {table: download_url(SITE_URL + path.format(table=table), str(tmp_path))
             for table in table_json_redirects}

    for table, data_id in table_json_redirects.items():
        expected = tmp_path / f'HEPData-61434-v1-{data_id}.json'
        assert files[table] == [str(expected)]
        assert json.loads(expected.read_text())['name'] == table


def test_download_url_record_json_redirect(hepdata_mock, tmp_path):
    url = f'{SITE_URL}/record/ins1222326?format=json'
    hepdata_mock.get(url, status_code=302, headers={'Location': f'{SITE_URL}/record/73322?format=json'})

    assert download_url(url, str(tmp_path)) == [str(tmp_path / 'HEPData-ins1222326.json')]


def test_download_url_attachment_redirect(tmp_path):
    url = f'{SITE_URL}/record/61434?format=csv&table=Table1'
    assert download_url(url, str(tmp_path)) == [str(tmp_path / 'HEPData-61434-table.csv')]


@pytest.mark.parametrize("file_format, ids, format", test_api_find_download_arguments)
def test_api_find_download(file_format, ids, format):
    test_download_dir = './.pytest_downloads/'
    mkdir(test_download_dir)
    assert len(os.listdir(test_download_dir)) == 0
    client = Client(verbose=True)
    id_list = client.find('reactions:"P P --> LQ LQ X"', ids=ids, format=format)
    download_and_test(client, id_list, file_format, ids, '', test_download_dir)

# cli testing

@pytest.mark.parametrize("id_list, file_format, ids, table", test_cli_download_arguments)
def test_cli_download(id_list, file_format, ids, table):
    test_download_dir = './.pytest_downloads/'
    mkdir(test_download_dir)
    assert len(os.listdir(test_download_dir)) == 0
    runner = CliRunner()
    result = runner.invoke(cli, ['download'] + id_list + ['-f', file_format, '-i', ids, '-t', table, '-d', test_download_dir])
    assert result.exit_code == 0
    assert len(os.listdir(test_download_dir)) > 0
    cleanup(test_download_dir)


# utility function testing

@pytest.mark.parametrize("files_raises", [{"file": "test.txt", "raises": False},
                                          {"file": "../test.txt", "raises": True},
                                          {"file": None, "raises": True}])
def test_tar_unpack(files_raises):
    """
    Test the unpacking of a tarfile
    """
    filename = files_raises["file"]
    raises = files_raises["raises"]
    exists_patcher = None
    if filename is None:  # To hit FileNotFoundError branch
        filename = 'test.txt'
        real_exists = os.path.exists
        def mock_exists(path):
            if str(path).endswith(filename):
                return False
            return real_exists(path)
        exists_patcher = patch('os.path.exists', mock_exists)
        exists_patcher.start()

    # Create a some tarfile with known content
    with tempfile.NamedTemporaryFile(delete=False, suffix='.tar.gz') as tmp:
        tar_path = tmp.name
    with tarfile.open(tar_path, "w:gz") as tar:
        info = tarfile.TarInfo(name=filename)
        content = b"Hello, World!"
        info.size = len(content)
        temp_content_file = tempfile.NamedTemporaryFile(delete=False)
        try:
            temp_content_file.write(content)
            temp_content_file.close()
            tar.add(temp_content_file.name, arcname=filename)
        finally:
            os.remove(temp_content_file.name)

    test_download_dir = './.pytest_downloads/'
    mkdir(test_download_dir)
    assert len(os.listdir(test_download_dir)) == 0

    # Mock the requests part to return our tarfile
    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests, \
         patch('hepdata_cli.api.getFilename_fromCd', return_value='test.tar.gz'):

        mock_response = mock_requests.return_value
        mock_response.url = 'http://example.com/test.tar.gz'
        mock_response.content = open(tar_path, 'rb').read()
        mock_response.headers = {'content-disposition': 'filename=test.tar.gz'}

        # Test the download_url function
        try:
            if raises:
                with pytest.raises(Exception):
                    files = download_url('http://example.com/test.tar.gz', test_download_dir)
            else:
                files = download_url('http://example.com/test.tar.gz', test_download_dir)
                assert len(files) == 1
                for f in files:
                    assert os.path.exists(f)
                    with open(f, 'rb') as fr:
                        assert fr.read() == b"Hello, World!"
        finally:
            if exists_patcher is not None:
                exists_patcher.stop()
            if os.path.exists(tar_path):
                os.remove(tar_path)
            cleanup(test_download_dir)


def test_tar_unpack_rejects_traversal_before_extraction(tmp_path):
    dl_dir = tmp_path / "downloads"
    escaped = tmp_path / "escaped.txt"

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo(name="../escaped.txt")
        payload = b"escaped"
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))

    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests:
        mock_requests.return_value.url = 'https://example.com/archive.tar.gz'
        mock_requests.return_value.content = buf.getvalue()
        mock_requests.return_value.headers = {'content-disposition': 'filename=archive.tar.gz'}

        with pytest.raises(Exception, match="Attempted path traversal"):
            download_url('https://example.com/archive.tar.gz', str(dl_dir))

    assert not escaped.exists()
    assert not (dl_dir / "archive.tar.gz").exists()


def test_tar_unpack_rejects_symlink_and_hardlink(tmp_path):
    dl_dir = tmp_path / "downloads"

    # Symlink pointing outside extract_dir followed by a file through that symlink
    sym_buf = io.BytesIO()
    with tarfile.open(fileobj=sym_buf, mode="w:gz") as tf:
        link = tarfile.TarInfo(name="escape_link")
        link.type = tarfile.SYMTYPE
        link.linkname = str(tmp_path)
        tf.addfile(link)

        payload = b"through symlink"
        file_info = tarfile.TarInfo(name="escape_link/pwn.txt")
        file_info.size = len(payload)
        tf.addfile(file_info, io.BytesIO(payload))

    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests:
        mock_requests.return_value.url = 'https://example.com/sym.tar.gz'
        mock_requests.return_value.content = sym_buf.getvalue()
        mock_requests.return_value.headers = {'content-disposition': 'filename=sym.tar.gz'}

        with pytest.raises(Exception, match="Unsupported tar member type"):
            download_url('https://example.com/sym.tar.gz', str(dl_dir))

    assert not (tmp_path / "pwn.txt").exists()
    assert not (dl_dir / "escape_link").exists()

    # Hardlink entry
    lnk_buf = io.BytesIO()
    with tarfile.open(fileobj=lnk_buf, mode="w:gz") as tf:
        hlink = tarfile.TarInfo(name="hardlink.txt")
        hlink.type = tarfile.LNKTYPE
        hlink.linkname = "../outside.txt"
        tf.addfile(hlink)

    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests:
        mock_requests.return_value.url = 'https://example.com/lnk.tar.gz'
        mock_requests.return_value.content = lnk_buf.getvalue()
        mock_requests.return_value.headers = {'content-disposition': 'filename=lnk.tar.gz'}

        with pytest.raises(Exception, match="Unsupported tar member type"):
            download_url('https://example.com/lnk.tar.gz', str(dl_dir))

    assert not (dl_dir / "hardlink.txt").exists()


def test_download_url_content_disposition_sanitization(tmp_path):
    dl_dir = tmp_path / "downloads"

    # Missing Content-Disposition filename raises ValueError instead of TypeError
    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests:
        mock_requests.return_value.url = 'https://example.com/file'
        mock_requests.return_value.content = b"data"
        mock_requests.return_value.headers = {}

        with pytest.raises(ValueError, match="Could not determine filename"):
            download_url('https://example.com/file', str(dl_dir))

    # Dot-segment filename ("..") raises ValueError
    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests:
        mock_requests.return_value.url = 'https://example.com/file'
        mock_requests.return_value.content = b"data"
        mock_requests.return_value.headers = {'content-disposition': 'filename=".."'}

        with pytest.raises(ValueError, match="Invalid filename"):
            download_url('https://example.com/file', str(dl_dir))

    # Directory components in Content-Disposition are stripped to basename inside download_dir
    with patch('hepdata_cli.api.is_downloadable', return_value=True), \
         patch('hepdata_cli.api.resilient_requests') as mock_requests:
        mock_requests.return_value.url = 'https://example.com/file'
        mock_requests.return_value.content = b"safe-content"
        mock_requests.return_value.headers = {'content-disposition': 'filename="../../table.csv"'}

        files = download_url('https://example.com/file', str(dl_dir))

    assert files == [os.path.join(str(dl_dir), "table.csv")]
    assert (dl_dir / "table.csv").read_bytes() == b"safe-content"
    assert not (tmp_path / "table.csv").exists()
