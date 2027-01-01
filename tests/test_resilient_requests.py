# -*- coding: utf-8 -*-

from unittest.mock import Mock, patch, sentinel

import pytest
from requests.adapters import HTTPAdapter
from requests.exceptions import HTTPError

import hepdata_cli.resilient_requests as resilient_requests_module
from hepdata_cli.api import SITE_URL
from hepdata_cli.resilient_requests import DEFAULT_TIMEOUT, TimeoutHTTPAdapter


@pytest.mark.parametrize('body', ['{"detail": "Not found"}', '[]', 'null', 'Not found'])
def test_http_error_without_message_preserves_status(hepdata_mock, body):
    url = SITE_URL + '/record/123'
    hepdata_mock.get(url, status_code=404, text=body)

    with pytest.raises(HTTPError, match='404') as exc:
        resilient_requests_module.resilient_requests('get', url)

    assert exc.value.response.status_code == 404
    assert exc.value.request.url == url
    assert 'Reason:' not in str(exc.value)


def test_http_error_with_message_preserves_response(hepdata_mock):
    url = SITE_URL + '/search/'
    hepdata_mock.get(url, status_code=400, json={'message': 'Invalid query'})

    with pytest.raises(HTTPError, match='Reason: Invalid query') as exc:
        resilient_requests_module.resilient_requests('get', url)

    assert exc.value.response.status_code == 400
    assert exc.value.request.url == url


def test_timeout_adapter_applies_default_timeout():
    adapter = TimeoutHTTPAdapter()
    request = Mock()
    with patch.object(HTTPAdapter, 'send', return_value=sentinel.response) as send:
        assert adapter.send(request) is sentinel.response

    send.assert_called_once_with(request, timeout=DEFAULT_TIMEOUT)


def test_timeout_adapter_uses_configured_timeout():
    adapter = TimeoutHTTPAdapter(timeout=17)
    request = Mock()
    with patch.object(HTTPAdapter, 'send', return_value=sentinel.response) as send:
        assert adapter.send(request) is sentinel.response

    send.assert_called_once_with(request, timeout=17)


def test_timeout_adapter_preserves_explicit_timeout():
    adapter = TimeoutHTTPAdapter()
    request = Mock()
    with patch.object(HTTPAdapter, 'send', return_value=sentinel.response) as send:
        assert adapter.send(request, timeout=3) is sentinel.response

    send.assert_called_once_with(request, timeout=3)


def test_exception_handler_prints_without_debug(monkeypatch, capsys):
    monkeypatch.setattr(resilient_requests_module, 'DEBUG_FLAG', False)
    exception = ValueError('request failed')

    resilient_requests_module.exception_handler(ValueError, exception, None)

    assert capsys.readouterr().out == 'ValueError: request failed\n'


def test_exception_handler_calls_debug_hook(monkeypatch):
    monkeypatch.setattr(resilient_requests_module, 'DEBUG_FLAG', True)
    debug_hook = Mock()
    exception = ValueError('request failed')
    traceback = object()

    resilient_requests_module.exception_handler(ValueError, exception, traceback, debug_hook)

    debug_hook.assert_called_once_with(ValueError, exception, traceback)
