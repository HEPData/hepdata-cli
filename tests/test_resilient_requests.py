# -*- coding: utf-8 -*-

import pytest
import requests
from unittest.mock import Mock

import hepdata_cli.resilient_requests as resilient_requests_module
from hepdata_cli.resilient_requests import TimeoutHTTPAdapter, retry_strategy
from hepdata_cli.api import SITE_URL


def test_timeout():
    retry_strategy.total = 2
    adapter = TimeoutHTTPAdapter(max_retries=retry_strategy, timeout=0.0001)
    with requests.Session() as session:
        session.mount("https://", adapter)
        with pytest.raises(requests.exceptions.ConnectionError):
            session.get(SITE_URL + '/ping')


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
