# -*- coding: utf-8 -*-

from .version import __version__
from .resilient_requests import resilient_requests

import tarfile
import sys
import re
import os
import errno
import math
from functools import partial
from urllib.parse import unquote, urlsplit

SITE_URL = "https://www.hepdata.net"
# SITE_URL = "http://localhost:5000"

UPLOAD_MAX_SIZE = 52000000  # Upload limit in bytes
ALLOWED_FORMATS = ['csv', 'root', 'yaml', 'yoda', 'yoda1', 'yoda.h5', 'json']

MAX_MATCHES, MATCHES_PER_PAGE = (10000, 10) if "pytest" not in sys.modules else (144, 12)


def _fix_table_redirect(table_name, response, **kwargs):
    """Correct HEPData's extra percent escaping before requests follows the redirect."""
    if not response.is_redirect:
        return
    location = urlsplit(response.headers['Location'])
    match = re.fullmatch(r'(/download/table/[^/]+/)(.+)(/\d+/[^/]+)', location.path)
    if not match:
        return
    prefix, name, suffix = match.groups()
    # A literal "%25" also appears as "%2525" in a correctly encoded URL.
    # Only undo an extra escape when the result matches the requested table.
    corrected = name.replace('%2525', '%25')
    if corrected != name and unquote(corrected) == table_name:
        response.headers['Location'] = location._replace(path=prefix + corrected + suffix).geturl()


class Client(object):
    """API class to handle all queries to HEPData."""

    def __init__(self, verbose=False):
        """
        Initialises the client object.

        :param verbose: prints additional output.
        """
        self.verbose = verbose
        self.version = __version__
        # check service availability
        resilient_requests('get', SITE_URL + '/ping')

    def find(self, query, keyword=None, ids=None, max_matches=MAX_MATCHES, matches_per_page=MATCHES_PER_PAGE, format=str):
        """
        Search function for the hepdata database. Calls hepdata.net search function.

        :param query: string passed to hepdata.net search function. See advanced search tips at hepdata.net.
        :param keyword: filters return dictionary for given keyword. Exact match is first attempted, otherwise partial match is accepted.
        :param ids: accepts one of ("arxiv", "inspire", "hepdata").
        :param max_matches: maximum number of matches to return. Default is 10,000.
        :param matches_per_page: number of matches per page. Default is 10.
        :param format: specifies the return format if 'ids' is specified. Allowed formats are: str, list, set, tuple. Default is str.

        :return: returns a list of (filtered if 'keyword' is specified) dictionaries for the search matches. If 'ids' is specified it instead returns a list of ids in the format 'format'.
        """
        find_results = []
        if matches_per_page <= 0:
            raise ValueError("matches_per_page must be positive.")
        if max_matches > 0:
            effective_size = min(max_matches, matches_per_page)
            num_pages = math.ceil(max_matches / effective_size)
            for counter in range(1, num_pages + 1):
                response = self._query(query, page=counter, size=effective_size)
                data = response.json()
                if len(data['results']) == 0:
                    break
                elif keyword is None and ids is None:
                    # return full list of dictionary
                    find_results += data['results']
                else:
                    assert ids in [None, "arxiv", "inspire", "hepdata", "id"], "allowed ids are: arxiv, inspire and hepdata"
                    if ids is not None:
                        if ids == "hepdata":
                            ids = "id"
                        keyword = ids
                    # return specific dictionary entry (exact match)
                    if any([keyword in result.keys() for result in data['results']]):
                        if ids is None:
                            find_results += [{keyword: result[keyword]} for result in data['results'] if keyword in result.keys()]
                        else:
                            find_results += [str(result[keyword]).replace("arXiv:", "") for result in data['results'] if keyword in result.keys()]
                    # return specific dictionary entry (partial match)
                    elif any([any([keyword in key for key in result.keys()]) for result in data['results']]):
                        if ids is None:
                            find_results += [{key: result[key] for key in result.keys() if keyword in key} for result in data['results']]
                        else:
                            find_results += [[str(result[key]).replace("arXiv:", "") for key in result.keys() if keyword in key][0]
                                             if len([result[key] for key in result.keys() if keyword in key]) > 0 else "" for result in data['results']]
                if len(find_results) >= max_matches or len(data['results']) < effective_size:
                    break
            find_results = find_results[:max_matches]
        if ids is None:
            return find_results
        else:
            if format == str:
                return ' '.join(find_results)
            elif format==list:
                return find_results
            elif format in (set, tuple):
                return format(find_results)
            else:
                raise TypeError(f"Cannot return results in specified format: {format}. Allowed formats are: {str}, {list}, {set}, {tuple}.")

    def download(self, id_list, file_format=None, ids=None, table_name='', download_dir='./hepdata-downloads'):
        """
        Downloads from the hepdata database the specified records.

        :param id_list: list of ids to download. These can be obtained by the find function.
        :param file_format: accepts one of ('csv', 'root', 'yaml', 'yoda', 'yoda1', 'yoda.h5', 'json'). Specifies the download file format.
        :param ids: accepts one of ('inspire', 'hepdata'). It specifies what type of ids have been passed.
        :param table_name: restricts download to specific tables.
        :param download_dir: defaults to ./hepdata-downloads. Specifies where to download the files.

        :return: dictionary mapping id to list of downloaded files.
        :rtype: dict[int, list[str]]
        """

        url_map = self._build_urls(id_list, file_format, ids, table_name)
        file_map = {}
        for record_id, url in url_map.items():
            if self.verbose is True:
                print("Downloading: " + url)
            files_downloaded = download_url(url, download_dir)
            file_map[record_id] = files_downloaded
        return file_map

    def fetch_names(self, id_list, ids=None):
        """
        Returns the names of the tables in the provided records. These are the possible inputs of table_name parameter in download function.

        :param id_list: list of id of records of which to return table names.
        :param ids: accepts one of ('inspire', 'hepdata'). It specifies what type of ids have been passed.
        """
        url_map = self._build_urls(id_list, 'json', ids, '')
        table_names = []
        for url in url_map.values():
            response = resilient_requests('get', url)
            json_dict = response.json()
            table_names += [[data_table['name'] for data_table in json_dict['data_tables']]]
        return table_names

    def upload(self, path_to_file, email, recid=None, invitation_cookie=None, sandbox=True, password=None):
        """
        Upload record.

        :param path_to_file: path of file to be uploaded.
        :param email: email address of existing HEPData user.
        :recid: HEPData ID (not the INSPIRE ID) of an existing record.
        :invitation_cookie: token sent in the invitation email for a non-sandbox record.
        :sandbox: True (default) or False if the file should be uploaded to the sandbox.
        :password: password of existing HEPData user (prompt if not specified).
        """
        file_size = os.path.getsize(path_to_file)
        assert file_size < UPLOAD_MAX_SIZE,\
            '{} too large ({} bytes > {} bytes)'.format(path_to_file, file_size, UPLOAD_MAX_SIZE)
        files = {'hep_archive': open(path_to_file, 'rb')}
        data = {'email': email, 'recid': recid, 'invitation_cookie': invitation_cookie, 'sandbox': sandbox, 'pswd': password}
        resilient_requests('post', SITE_URL + '/record/cli_upload', data=data, files=files)
        # print upload location
        if sandbox is True and recid is None:
            print('Uploaded ' + path_to_file + ' to a new record at ' + SITE_URL + '/record/sandbox')
        elif sandbox is True and recid is not None:
            print('Uploaded ' + path_to_file + ' to ' + SITE_URL + '/record/sandbox/' + str(recid))
        else:
            print('Uploaded ' + path_to_file + ' to ' + SITE_URL + '/record/' + str(recid))

    def _build_urls(self, id_list, file_format, ids, table_name):
        """
        Builds urls for download and fetch_names, given the specified parameters.
        
        :param id_list: list of ids to download. Format is tuple, list, set or space-separated string.
        :param file_format: accepts one of ('csv', 'root', 'yaml', 'yoda', 'yoda1', 'yoda.h5', 'json').
        :param ids: accepts one of ('inspire', 'hepdata').
        :param table_name: restricts download to specific tables.
        
        :return: dictionary mapping id to url.
        """
        if isinstance(id_list, str):
            id_list = id_list.split()
        assert len(id_list) > 0, 'Ids are required.'
        assert file_format in ALLOWED_FORMATS, f"allowed formats are: {ALLOWED_FORMATS}"
        assert ids in ['inspire', 'hepdata'], "allowed ids are: inspire and hepdata."
        if table_name == '':
            params = {'format': file_format}
        else:
            params = {'format': file_format, 'table': table_name}
        hooks = {}
        if table_name and '%' in table_name:
            hooks['response'] = partial(_fix_table_redirect, table_name)
        url_mapping = {}
        for id_entry in id_list:
            record_url = SITE_URL + '/record/' + ('ins' if ids == 'inspire' else '') + id_entry
            url_mapping[id_entry] = resilient_requests('get', record_url, params=params, hooks=hooks).url
        return url_mapping

    def _query(self, query, page, size):
        """Builds the search query passed to hepdata.net."""
        params = {'q': query, 'format': 'json', 'page': page, 'size': size}
        response = resilient_requests('get', SITE_URL + '/search/', params=params)
        if self.verbose is True:
            print(f'Looking up: {response.url}')
        return response


def mkdir(directory):
    if not os.path.exists(directory):
        try:
            os.makedirs(directory)
        except OSError as exc:   # Guard against race condition (directory created between os.path.exists and os.makedirs)
            if exc.errno != errno.EEXIST:
                raise Exception


def download_url(url, download_dir):
    """Download file and if necessary extract it."""
    files_downloaded = []
    assert is_downloadable(url), "Given url is not downloadable: {}".format(url)
    response = resilient_requests('get', url, allow_redirects=True)
    # Table JSON redirects to an inline response with no attachment filename.
    table = re.fullmatch(r'/record/data/(\d+)/(\d+)/(\d+)/?', urlsplit(response.url).path)
    if table:
        record_id, table_id, version = table.groups()
        filename = f'HEPData-{record_id}-v{version}-{table_id}.json'
    elif url[-4:] == 'json':
        filename = 'HEPData-' + url.split('/')[-1].split("?")[0] + ".json"
    else:
        filename = getFilename_fromCd(response.headers.get('content-disposition'))
    if not filename:
        raise ValueError(f"Could not determine filename for URL: {url}")
    filename = filename.strip()
    if len(filename) >= 2 and filename[0] == '"' and filename[-1] == '"':
        filename = filename[1:-1]
    filename = os.path.basename(filename.replace("\\", "/"))
    if not filename or filename in (".", ".."):
        raise ValueError(f"Invalid filename for URL {url}: {filename!r}")
    filepath = os.path.join(download_dir, filename)
    mkdir(os.path.dirname(filepath))
    with open(filepath, 'wb') as f:
        f.write(response.content)
    if filepath.endswith("tar.gz") or filepath.endswith("tar"):
        tar = None
        try:
            tar = tarfile.open(filepath, "r:gz" if filepath.endswith("tar.gz") else "r:")
            extract_dir = os.path.realpath(os.path.dirname(filepath))
            members = tar.getmembers()
            file_members = []
            for member in members:
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError(f"Unsupported tar member type for {member.name}")
                target_path = os.path.realpath(os.path.join(extract_dir, member.name))
                is_inside = os.path.commonpath([extract_dir, target_path]) == extract_dir
                if not is_inside or (member.isfile() and target_path == extract_dir):
                    raise ValueError(f"Attempted path traversal for file {member.name}")
                if member.isfile():
                    file_members.append((member, target_path))
            tar.extractall(path=extract_dir, members=members)
            for member, target_path in file_members:
                if os.path.exists(target_path):
                    files_downloaded.append(target_path)
                else:
                    raise FileNotFoundError(f"Extracted file {member.name} not found")
        except Exception as e:
            raise Exception(f"Failed to extract {filepath}: {str(e)}")
        finally:
            if tar:
                tar.close()
            if os.path.exists(filepath):
                os.remove(filepath)
    else:
        files_downloaded.append(filepath)
    return files_downloaded


def getFilename_fromCd(cd):
    """Get filename from content-disposition."""
    if not cd:
        return None
    fname = re.findall('filename=(.+)', cd)
    if len(fname) == 0:
        return None
    return fname[0]


def is_downloadable(url):
    """Does the url contain a downloadable resource?"""
    header = resilient_requests('head', url, allow_redirects=True).headers
    content_type = header.get('content-type')
    if 'html' in content_type.lower():
        return False
    return True
