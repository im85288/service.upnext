"""Runs kodi-addon-checker with Kodi's add-on lists fetched here first.

The checker asks Kodi's address for the list of every Kodi version in one go. The address refuses quick asks (429)
and the checker waits longer after each refusal, up to minutes for one list. Here the address is asked for one list:
it answers with a mirror, which then gives them all. A mirror that fails is left for another, and the last good copy
(the workflow keeps the folder) stands in for a list none gave.

    python3 addon_check.py omega plugin.video.example/
"""
import gzip
import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zlib

LISTS = os.path.abspath(os.environ.get('KODI_LISTS') or 'kodi-lists')
TOTAL = 120  # seconds the lists may take, for the last mirror's to be started
ROUNDS = 8   # asks at most, once only lists of Kodi versions not checked are missing
PAUSE = 3    # seconds between asks of Kodi's address: it refuses quicker ones
NO_ADDONS = gzip.compress(b'<addons/>')
CURL = ['curl', '-s', '--connect-timeout', '5', '--max-time']


def mirror_of(address):
    """Where Kodi's address sends us for the file, or None: refused, or no answer."""
    answer = subprocess.run(CURL + ['10', '-o', os.devnull, '-w', '%{http_code} %{redirect_url}', address],
                            stdout=subprocess.PIPE).stdout.decode().split()
    if answer[:1] == ['200']:
        return address
    return answer[1] if len(answer) == 2 and answer[0].startswith('3') else None


def download(addresses):
    """{name: file} of what a mirror gave of {name: address}, over one connection (some stop answering after a few
    quick ones), up to the first that doesn't come within 20 seconds. A page saying it isn't there counts as given."""
    with tempfile.TemporaryDirectory() as folder:
        wanted = [part for name, address in addresses.items() for part in ('-o', os.path.join(folder, name), address)]
        try:
            subprocess.run(CURL + ['20', '-L', '--fail-early'] + wanted, timeout=60)
        except subprocess.TimeoutExpired:
            pass
        files = {}
        for name in os.listdir(folder):
            with open(os.path.join(folder, name), 'rb') as handle:
                files[name] = handle.read()
        return files


def is_list(data):
    try:
        return ET.fromstring(gzip.decompress(data)).tag == 'addons'
    except (OSError, EOFError, zlib.error, ET.ParseError):
        return False


def fetch(versions, kodi, source, folder=LISTS, find=mirror_of, get=download, clock=time.time, sleep=time.sleep):
    """Puts each version's list in the folder; what to say of them. source: their address, {branch} the version."""
    def path(version):
        return os.path.join(folder, version + '.xml.gz')
    left = [kodi] + [v for v in versions if v != kodi]  # the one that matters first
    end, rounds = clock() + TOTAL, 0
    while left and clock() < end and (kodi in left or rounds < ROUNDS):
        if rounds:
            sleep(PAUSE)
        rounds += 1
        mirror = find(source.format(branch=left[0]))
        name = '/%s/' % left[0]
        if not mirror or name not in mirror:
            continue
        given = get({version: mirror.replace(name, '/%s/' % version) for version in left})
        for version in [v for v in left if is_list(given.get(v) or b'')]:
            with open(path(version) + '.new', 'wb') as handle:
                handle.write(given[version])
            os.replace(path(version) + '.new', path(version))
            left.remove(version)
    said = ["Kodi's add-on lists: %d of %d fetched, asks of its address: %d" % (len(versions) - len(left), len(versions), rounds)]
    for version in left:
        if os.path.exists(path(version)):
            said.append("::warning::No mirror gave Kodi %s's list: the last copy is used" % version)
        elif version == kodi:  # nothing to check against
            raise SystemExit("::error::No mirror gave Kodi %s's list, and there is no earlier copy" % version)
        else:  # it only says whether the add-on is in that version's repository
            said.append("::warning::No mirror gave Kodi %s's list: taken as empty" % version)
    return said


def serve(folder):
    """The folder's lists at the address given back; one that isn't there (never kept as a copy) is an empty list."""
    class Lists(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            path = os.path.join(folder, os.path.basename(self.path))
            data = NO_ADDONS
            if os.path.exists(path):
                with open(path, 'rb') as handle:
                    data = handle.read()
            self.send_response(200)
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Lists)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return 'http://127.0.0.1:%d/{branch}.xml.gz' % server.server_port


def main(kodi, addon):
    from kodi_addon_checker import ValidKodiVersions, __main__ as checker, check_addon
    source = getattr(check_addon, 'ROOT_URL', None)
    if source:
        os.makedirs(LISTS, exist_ok=True)
        print('\n'.join(fetch(ValidKodiVersions, kodi, source)), flush=True)
        check_addon.ROOT_URL = serve(LISTS)
    else:
        print('::warning::kodi-addon-checker has changed: it fetches the lists itself', flush=True)
    sys.argv = ['kodi-addon-checker', '--branch=' + kodi, addon]
    checker.main()


if __name__ == '__main__':
    main(*sys.argv[1:3])
