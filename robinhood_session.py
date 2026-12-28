# Unattended login to Robinhood (used by the cron job)

import os
import signal

import pyotp
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from robin_stocks import robinhood as rs
from robin_stocks.robinhood import authentication
from robin_stocks.robinhood.globals import SESSION

REQUEST_TIMEOUT = 30    # seconds; robin_stocks sets no timeout on GET requests
MAX_RETRY_AFTER = 60    # longest we'll wait when the server sends a Retry-After header
LOGIN_TIMEOUT = 300     # robin_stocks waits forever if a device approval is never tapped


class CappedRetry(Retry):
    def get_retry_after(self, response):
        retry_after = super().get_retry_after(response)
        return min(retry_after, MAX_RETRY_AFTER) if retry_after else retry_after


class TimeoutAdapter(HTTPAdapter):
    def send(self, request, **kwargs):
        if kwargs.get('timeout') is None:
            kwargs['timeout'] = REQUEST_TIMEOUT
        return super().send(request, **kwargs)


def add_retries():
    # Only GETs are retried, so a login or push notification is never sent twice.
    retry = CappedRetry(
        total=5,
        backoff_factor=2,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=['GET'],
        raise_on_status=False,
    )
    SESSION.mount('https://', TimeoutAdapter(max_retries=retry))


def _login_timed_out(signum, frame):
    raise TimeoutError('no device approval within ' + str(LOGIN_TIMEOUT) + ' seconds')


def login():
    add_retries()

    # robin_stocks makes up a new device token whenever it has no saved session. Render
    # cron jobs have no persistent disk, so every run would look like a brand new device
    # and need approving in the app. A fixed token lets Robinhood recognise this job.
    device_token = os.getenv('ROBINHOOD_DEVICE_TOKEN')
    if device_token:
        authentication.generate_device_token = lambda: device_token
    else:
        print('WARNING: ROBINHOOD_DEVICE_TOKEN is not set, so this run may need approval in the Robinhood app')

    signal.signal(signal.SIGALRM, _login_timed_out)
    signal.alarm(LOGIN_TIMEOUT)
    try:
        result = rs.login(username=os.getenv('ROBINHOOD_USERNAME'),
                          password=os.getenv('ROBINHOOD_PASSWORD'),
                          expiresIn=86400,
                          mfa_code=pyotp.TOTP(os.getenv('TOTP')).now())
    finally:
        signal.alarm(0)

    # rs.login() prints errors and returns None rather than raising
    if not result or 'access_token' not in result:
        raise RuntimeError('Robinhood login failed, see the messages above')
