# -*- coding: utf-8 -*-

from urllib.parse import parse_qs, urlparse

import pytest

from click.testing import CliRunner

from hepdata_cli.api import Client, SITE_URL
from hepdata_cli.cli import cli


# arguments for testing

test_api_find_arguments = [
    ('reactions:"P P --> LQ LQ X"', None, None, None),
    ('reactions:"P P --> LQ LQ"', 'year', None, None),
    ('phrases:"(diffractive AND elastic)"', None, 'arxiv', str),
    ('phrases:"(diffractive AND elastic)"', None, 'hepdata', list),
    ('reactions:"P P --> LQ LQ X"', None, 'arxiv', set),
    ('reactions:"P P --> LQ LQ X"', None, 'inspire', tuple),
    ('reactions:"P P --> LQ LQ X"', None, 'inspire', int), # should raise TypeError
]

test_cli_find_arguments = [
    ('reactions:"P P --> gamma gamma"', 'arxiv', None),
    ('abstract:"baryon production"', 'arxiv', 'hepdata'),
    ('abstract:"charmed baryon production"', 'arxiv', 'arxiv'),
]

# api test

@pytest.mark.parametrize("query, keyword, ids, format", test_api_find_arguments)
def test_api_find(query, keyword, ids, format):
    client = Client(verbose=True)

    if format is int:
        with pytest.raises(TypeError, match=f"Cannot return results in specified format: {format}."):
            search_result = client.find(query, keyword, ids, format=format)
        return

    search_result = client.find(query, keyword, ids, format=format)
    if ids is None:
        assert type(search_result) is list
        if len(search_result) > 0:
            assert all([type(entry) is dict for entry in search_result])
    else:
        assert type(search_result) is format

# cli testing

@pytest.mark.parametrize("query, keyword, ids", test_cli_find_arguments)
def test_cli_find(query, keyword, ids):
    runner = CliRunner()
    result = runner.invoke(cli, ['find', query, '-kw', keyword, '-i', ids])
    assert result.exit_code == 0


def test_find_max_matches_less_than_page_size(requests_mock):
    requests_mock.get(SITE_URL + '/ping', text='OK')

    def search_callback(request, context):
        size = int(parse_qs(urlparse(request.url).query)['size'][0])
        return {'results': [{'id': i} for i in range(size)]}

    requests_mock.get(SITE_URL + '/search/', json=search_callback)
    client = Client()

    results = client.find('higgs', max_matches=5, matches_per_page=10)
    assert len(results) == 5
    search_reqs = [req for req in requests_mock.request_history if '/search/' in req.url]
    assert len(search_reqs) == 1
    qs = parse_qs(urlparse(search_reqs[0].url).query)
    assert qs['page'] == ['1']
    assert qs['size'] == ['5']


def test_find_non_multiple_max_matches_and_bounds(requests_mock):
    requests_mock.get(SITE_URL + '/ping', text='OK')

    def search_callback(request, context):
        qs = parse_qs(urlparse(request.url).query)
        page = int(qs['page'][0])
        size = int(qs['size'][0])
        offset = (page - 1) * size
        return {'results': [{'id': offset + i} for i in range(size)]}

    requests_mock.get(SITE_URL + '/search/', json=search_callback)
    client = Client()

    results = client.find('higgs', max_matches=15, matches_per_page=10)
    assert [r['id'] for r in results] == list(range(15))
    search_reqs = [req for req in requests_mock.request_history if '/search/' in req.url]
    assert len(search_reqs) == 2
    assert parse_qs(urlparse(search_reqs[0].url).query)['page'] == ['1']
    assert parse_qs(urlparse(search_reqs[1].url).query)['page'] == ['2']
    assert parse_qs(urlparse(search_reqs[1].url).query)['size'] == ['10']

    assert client.find('higgs', max_matches=0, matches_per_page=10) == []
    with pytest.raises(ValueError, match="matches_per_page must be positive"):
        client.find('higgs', max_matches=5, matches_per_page=0)


def test_query_url_encodes_reserved_characters(requests_mock):
    requests_mock.get(SITE_URL + '/ping', text='OK')
    requests_mock.get(SITE_URL + '/search/', json={'results': []})
    client = Client(verbose=True)

    query = 'reactions:"E+ E- --> H #1" & 100%'
    client._query(query, page=1, size=10)

    search_req = requests_mock.request_history[-1]
    assert '#' not in search_req.url
    parsed = urlparse(search_req.url)
    assert '%2B' in parsed.query
    assert '%23' in parsed.query
    assert '%26' in parsed.query
    qs = parse_qs(parsed.query)
    assert qs['q'] == [query]
    assert qs['format'] == ['json']
    assert qs['page'] == ['1']
    assert qs['size'] == ['10']
