import io
import json
import re
import tarfile
from urllib.parse import parse_qs, quote, urlsplit

import pytest
import requests_mock

from hepdata_cli.api import SITE_URL


def _search_results(query, page, size):
    result_count = 12 if query == 'reactions:"P P --> LQ LQ X"' else 2
    start = (page - 1) * size
    results = []
    for index in range(start, min(start + size, result_count)):
        results.append({
            'id': str(73322 + index),
            'inspire_id': str(1222326 + index),
            'arxiv_id': 'arXiv:2301.{:04d}'.format(index + 1),
            'year': 2024,
            'title': 'Mock HEPData result {}'.format(index + 1),
        })
    return results


def _archive_content(record_id, file_format):
    archive_content = io.BytesIO()
    with tarfile.open(fileobj=archive_content, mode='w:gz') as archive:
        content = b'mocked download content'
        member = tarfile.TarInfo('HEPData-{}.{}'.format(record_id, file_format))
        member.size = len(content)
        archive.addfile(member, io.BytesIO(content))
    return archive_content.getvalue()


@pytest.fixture(autouse=True)
def hepdata_mock():
    with requests_mock.Mocker() as mocker:
        mocker.get(SITE_URL + '/ping', status_code=200)

        def search_response(request, context):
            query = parse_qs(urlsplit(request.url).query)
            results = _search_results(
                query.get('q', [''])[0],
                int(query.get('page', ['1'])[0]),
                int(query.get('size', ['12'])[0]),
            )
            return json.dumps({'results': results})

        mocker.register_uri('GET', re.compile(r'^https://www\.hepdata\.net/search/'), text=search_response)

        def record_response(request, context):
            parsed_url = urlsplit(request.url)
            request_params = parse_qs(parsed_url.query, keep_blank_values=True)
            record_ref = parsed_url.path.rsplit('/', 1)[-1]
            record_id = record_ref[3:] if record_ref.startswith('ins') else record_ref
            file_format = request_params.get('format', ['json'])[0]
            table = request_params.get('table', [None])[0]

            if file_format == 'json' and table is None:
                context.headers['Content-Type'] = 'application/json'
                context.headers['Content-Disposition'] = 'attachment; filename=HEPData-{}.json'.format(record_id)
                return json.dumps({'data_tables': [{'name': 'Table 1'}, {'name': 'Table 2'}]})

            if table is None:
                location = '{}/download/submission/{}/1/{}'.format(SITE_URL, record_id, file_format)
            else:
                location = '{}/download/table/{}/{}/1/{}'.format(
                    SITE_URL, record_id, quote(table, safe=''), file_format
                )
            context.status_code = 302
            context.headers['Location'] = location
            return ''

        record_url = re.compile(r'^https://www\.hepdata\.net/record/')
        mocker.register_uri('GET', record_url, text=record_response)

        def record_head_response(request, context):
            context.headers['Content-Type'] = 'application/json'
            return ''

        mocker.register_uri('HEAD', record_url, text=record_head_response)

        download_url = re.compile(r'^https://www\.hepdata\.net/download/')

        def download_head_response(request, context):
            context.headers['Content-Type'] = 'application/octet-stream'
            return ''

        mocker.register_uri('HEAD', download_url, text=download_head_response)

        def download_response(request, context):
            path_parts = urlsplit(request.url).path.split('/')
            if path_parts[2] == 'submission':
                record_id = path_parts[3]
                file_format = path_parts[-1]
                context.headers['Content-Disposition'] = (
                    'attachment; filename=HEPData-{}-v1-{}.tar.gz'.format(record_id, file_format)
                )
                return _archive_content(record_id, file_format)

            record_id = path_parts[3]
            file_format = path_parts[-1]
            context.headers['Content-Disposition'] = (
                'attachment; filename=HEPData-{}-table.{}'.format(record_id, file_format)
            )
            return b'mocked download content'

        mocker.register_uri('GET', download_url, content=download_response)
        yield mocker