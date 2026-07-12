##!./venv/bin/python

import os
import logging
import time
import threading
import argparse
import requests
from mastodon import StreamListener

from lib.shared import base_folder, tootsFetchSettings, toots_folder
try:
    from lib.mastodon_auth import get_auth_user
except Exception as e:
    logging.warning(f"Mastodon auth not configured: {e}")
    get_auth_user = None
from lib.mastodon_base import writeTootToFolder, writeTootToArchive, readTootFromFolder, deleteTootFromFolder
from lib.TootForest import TootForest
from lib.bluesky_base import BlueSkyStreamListener

# fedi.buzz exposes a Mastodon-compatible streaming API aggregated from many
# instances via its ActivityPub relay (https://relay.fedi.buzz/), giving much
# broader coverage than a single instance's public timeline.
FEDIBUZZ_URL = 'https://fedi.buzz'

# Parse command line arguments
parser = argparse.ArgumentParser(description='Social Media Listener')
parser.add_argument('--platforms', type=str, default='all',
                    help='Platforms to listen to: all, mastodon, fedibuzz, bluesky, or comma-separated list (e.g., mastodon,fedibuzz)')
parser.add_argument('--mastodon-only', action='store_true', help='Listen only to Mastodon (own instance stream)')
parser.add_argument('--bluesky-only', action='store_true', help='Listen only to Bluesky')
args = parser.parse_args()

# Determine which platforms to enable
if args.mastodon_only:
    enabled_platforms = {'mastodon'}
elif args.bluesky_only:
    enabled_platforms = {'bluesky'}
elif args.platforms.lower() == 'all':
    enabled_platforms = {'mastodon', 'fedibuzz', 'bluesky'}
else:
    enabled_platforms = {p.strip().lower() for p in args.platforms.split(',')}

enable_mastodon = 'mastodon' in enabled_platforms
enable_fedibuzz = 'fedibuzz' in enabled_platforms
enable_bluesky = 'bluesky' in enabled_platforms

mastodon = get_auth_user() if get_auth_user and enable_mastodon else None

keyword = tootsFetchSettings['listen']
folder = tootsFetchSettings['folder']

dir_path = os.path.join(toots_folder, folder)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(os.path.join(base_folder, 'log/listener.log')),
        logging.StreamHandler()
    ]
)

searchString = tootsFetchSettings['listen']

# Listeners run in multiple threads (Mastodon instance, fedi.buzz, Bluesky),
# all of which mutate the shared state below and rewrite the API file.
state_lock = threading.RLock()

def list_existing_ids():
    return [os.path.splitext(f)[0] for f in os.listdir(dir_path) if f.endswith('.json')]

existing_ids = list_existing_ids()

def load_existing_uris():
    # Status ids are instance-local: the same toot arrives with different ids
    # from the own-instance stream and from fedi.buzz. The ActivityPub uri is
    # globally unique, so cross-stream deduplication has to key on it.
    uris = {}
    for id in existing_ids:
        try:
            toot = readTootFromFolder(id, folder)
            if toot.get('uri'):
                uris[toot['uri']] = id
        except Exception as e:
            logging.warning('Could not read toot {} while indexing uris: {}'.format(id, e))
    return uris

existing_uris = load_existing_uris()

def matches_keyword(content):
    return keyword.lower() in (content or '').lower()

def update():
    global existing_ids
    with state_lock:
        forest = TootForest.fromFolder(folder)
        forest.saveApiJson(tootsFetchSettings['file'])

        # Update the global existing_ids variable
        existing_ids = list_existing_ids()

def resolve_story_root(post, account_id):
    """If post is a self-reply onto a captured post with a matching link,
    walk up the chain of self-replies and return the story's root id."""
    if not (post.get('in_reply_to_id') and post.get('in_reply_to_account_id')):
        return None
    if str(account_id) != str(post['in_reply_to_account_id']):
        return None

    parent_id = str(post['in_reply_to_id'])
    if parent_id not in existing_ids:
        return None

    try:
        parent_toot = readTootFromFolder(parent_id, folder)
        if not matches_keyword(parent_toot.get('content', '')):
            return None

        # Find the root of the story by following the chain
        root_id = parent_id
        while True:
            try:
                root_toot = readTootFromFolder(root_id, folder)
                if (root_toot.get('in_reply_to_id') and
                        str(root_toot.get('in_reply_to_account_id')) == str(account_id) and
                        str(root_toot['in_reply_to_id']) in existing_ids):
                    root_id = str(root_toot['in_reply_to_id'])
                else:
                    break
            except Exception:
                break
        return root_id
    except Exception as e:
        logging.warning('Error checking story threading: {}'.format(e))
        return None

def save_matched_post(post, account_id, source):
    global existing_ids
    id = str(post['id'])
    uri = post.get('uri')
    with state_lock:
        if uri and existing_uris.get(uri, id) != id:
            logging.info('[{}] Skipping duplicate post (uri already captured as {}): {}'.format(
                source, existing_uris[uri], uri))
            return

        root_id = resolve_story_root(post, account_id)
        if root_id:
            post['story'] = root_id
            logging.info('[{}] Added story field: {} -> {}'.format(source, id, root_id))

        writeTootToFolder(post, folder)
        if id not in existing_ids:
            existing_ids.append(id)
        if uri:
            existing_uris[uri] = id
        update()

def archive_post(post_id, source):
    global existing_ids
    with state_lock:
        if post_id not in existing_ids:
            # Not a post we captured, ignore
            return
        logging.info('[{}] Archiving post (id: {})!'.format(source, post_id))
        toot = readTootFromFolder(post_id, folder)
        archive_dir = os.path.join(dir_path, 'archive')
        os.makedirs(archive_dir, exist_ok=True)

        writeTootToArchive(toot, folder)
        deleteTootFromFolder(post_id, folder)
        existing_ids.remove(post_id)
        uri = toot.get('uri')
        if uri and existing_uris.get(uri) == post_id:
            del existing_uris[uri]
        update()

def handle_bluesky_post(bluesky_post):
    """Handle incoming Bluesky posts, converting them to toot format and saving"""
    if matches_keyword(bluesky_post['content']):
        logging.info('Listener got new Bluesky post: {}'.format(bluesky_post['id']))
        save_matched_post(bluesky_post, bluesky_post.get('account', {}).get('acct'), 'bluesky')

def handle_bluesky_deletion(post_id):
    """Handle Bluesky post deletions - only archive posts we have captured"""
    archive_post(str(post_id), 'bluesky')


class MastodonStreamListener(StreamListener):
    def __init__(self, mastodon, name):
        self.mastodon = mastodon
        self.name = name
        self.receivedHeartbeat = False

    def stream_once(self):
        self.mastodon.stream_public(self)

    def stream_with_reconnection(self):
        retry_delay = 10
        max_retries = 10
        retry_count = 0

        while retry_count < max_retries:
            try:
                self.stream_once()
                retry_count = 0
                break
            except Exception as e:
                self.receivedHeartbeat = False
                logging.warning(f"[{self.name}] Error: {e}")
                logging.info("[{}] Trying to reconnect after {} seconds.".format(self.name, retry_delay))
                retry_count += 1
                time.sleep(retry_delay)

    def _dispatch(self, event):
        # Servers may send a blank line right after a heartbeat comment,
        # which Mastodon.py would dispatch as an empty event and abort on.
        if not event:
            return
        super()._dispatch(event)

    def on_update(self, toot):
        if matches_keyword(toot['content']):
            logging.info('[{}] Listener got new toot: {}'.format(self.name, toot['id']))
            save_matched_post(toot, toot.get('account', {}).get('id'), self.name)

    def on_status_update(self, toot):
        if matches_keyword(toot['content']):
            logging.info('[{}] Listener got update of toot: {}'.format(self.name, toot['id']))
            save_matched_post(toot, toot.get('account', {}).get('id'), self.name)

    def on_delete(self, status_id):
        archive_post(str(status_id), self.name)

    def handle_heartbeat(self):
        if not self.receivedHeartbeat:
            logging.info("[{}] Connected to server. Listening.".format(self.name))
            self.receivedHeartbeat = True

    def on_abort(self, status_code):
        # Empty keepalive events are already filtered out in _dispatch, but
        # keep missing-event errors at DEBUG in case a server sends other
        # malformed keepalives.
        args = getattr(status_code, 'args', ())
        if len(args) >= 2 and args[0] == 'Missing field' and args[1] == 'event':
            logging.debug('[{}] Listener got missing event field (harmless): {}'.format(self.name, status_code))
        else:
            logging.warning('[{}] Listener got error, status code: {}'.format(self.name, status_code))
        self.stream_with_reconnection()


class FediBuzzStreamListener(MastodonStreamListener):
    """Streams the fedi.buzz public firehose. fedi.buzz only implements the
    streaming endpoint itself (no /api/v1/instance), so Mastodon.py's client
    can't be used directly - we open the SSE stream with requests and feed it
    to Mastodon.py's stream parser."""
    def __init__(self):
        super().__init__(None, 'fedi.buzz')

    def stream_once(self):
        url = FEDIBUZZ_URL + '/api/v1/streaming/public'
        with requests.get(url, stream=True, timeout=(10, 120)) as r:
            r.raise_for_status()
            self.handle_stream(r)

logging.info('Init Listener:')
logging.info('  - Toots Folder: \'{}\''.format(folder))
logging.info('  - Search String: \'{}\''.format(searchString))
logging.info('  - Enabled Platforms: Mastodon={}, FediBuzz={}, Bluesky={}'.format(
    enable_mastodon, enable_fedibuzz, enable_bluesky))

listener = MastodonStreamListener(mastodon, 'mastodon') if mastodon and enable_mastodon else None

# fedi.buzz needs no authentication, it serves a public firehose
fedibuzz_listener = FediBuzzStreamListener() if enable_fedibuzz else None

# Initialize Bluesky listener if enabled
# Use the same keyword as Mastodon for consistency
keywords = [searchString]  # Keep the full search string as one keyword
bluesky_listener = BlueSkyStreamListener(keywords, handle_bluesky_post) if enable_bluesky else None

# Set up deletion callback for Bluesky
if bluesky_listener:
    bluesky_listener.set_deletion_callback(handle_bluesky_deletion)

logging.info('Init Toots API File ...')
update()

logging.info('Start Listeners ...')

# Start fedi.buzz listener in a separate thread if enabled
if fedibuzz_listener:
    fedibuzz_thread = threading.Thread(target=fedibuzz_listener.stream_with_reconnection, daemon=True)
    fedibuzz_thread.start()
    logging.info('fedi.buzz listener started in background thread')
else:
    logging.info('fedi.buzz listener disabled')

# Start Bluesky listener in a separate thread if enabled
if bluesky_listener:
    bluesky_thread = threading.Thread(target=bluesky_listener.start_stream, daemon=True)
    bluesky_thread.start()
    logging.info('Bluesky listener started in background thread')
else:
    logging.info('Bluesky listener disabled')

# Start Mastodon listener (blocks) if enabled
if listener:
    logging.info('Starting Mastodon listener...')
    try:
        listener.stream_with_reconnection()
    except KeyboardInterrupt:
        logging.info('Shutting down listeners...')
        if bluesky_listener:
            bluesky_listener.stop_stream()
        raise
else:
    logging.info('Mastodon listener disabled')
    if fedibuzz_listener or bluesky_listener:
        logging.info('Press Ctrl+C to stop')
        try:
            # Keep the main thread alive for the background listeners
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            logging.info('Shutting down listeners...')
            if bluesky_listener:
                bluesky_listener.stop_stream()
    else:
        logging.error('No listeners enabled! Use --help for usage information.')
