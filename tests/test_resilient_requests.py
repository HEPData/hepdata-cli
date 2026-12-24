# -*- coding: utf-8 -*-

from unittest.mock import Mock, patch, sentinel

import hepdata_cli.resilient_requests as resilient_requests_module
from requests.adapters import HTTPAdapter

from hepdata_cli.resilient_requests import DEFAULT_TIMEOUT, TimeoutHTTPAdapter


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
