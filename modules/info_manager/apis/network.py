import socket
from urllib.parse import urlsplit

import requests

from modules import config


class BitmsError(Exception):
    def __init__(self, message, status=0):
        super().__init__(message)
        self.status = status


class Client:
    def __init__(self, url, token):
        parts = urlsplit(url)
        if parts.scheme not in ('http', 'https') or not parts.hostname or parts.query or parts.fragment:
            raise ValueError("BITMS_URL을 확인하세요.")
        if not token:
            raise ValueError("BITP .env 파일의 BITMS_TOKEN에 단말기 인증 토큰을 입력하세요.")
        self.url = url.rstrip('/')
        self.is_internet_connected = False
        self.wan_ip = 'N/A'
        self.lan_ip = 'N/A'
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.connect((parts.hostname, parts.port or 80))
                self.lan_ip = sock.getsockname()[0]
        except OSError:
            pass
        self.headers = {'Authorization': f'Bearer {token}'}

    def arrival_audio(self, routes, minutes=None, *, screen_id=None):
        payload = {'routes': routes, 'minutes': minutes}
        if screen_id is not None:
            payload['screenId'] = screen_id
        try:
            response = requests.post(
                self.url + '/api/tts/arrival', headers=self.headers,
                json=payload,
                timeout=(3, 15), allow_redirects=False,
            )
        except requests.RequestException:
            raise BitmsError('BITMS 음성 요청 실패') from None
        if response.status_code != 200:
            hint = {
                400: '노선 번호와 도착 시간을 확인하세요.',
                401: '단말기 인증 정보를 확인하세요.',
                429: 'BITMS 일일 합성 한도에 도달했습니다.',
                502: 'Google 음성 합성 요청이 실패했습니다.',
                503: 'BITMS의 Google TTS 키와 한도 설정을 확인하세요.',
            }.get(response.status_code, 'BITMS 음성 응답 오류')
            raise BitmsError(f'{hint} (HTTP {response.status_code})', response.status_code)
        wav = response.content
        if len(wav) <= 44 or wav[:4] != b'RIFF' or wav[8:12] != b'WAVE':
            raise BitmsError('BITMS 음성 형식 오류')
        return wav

    def get(self, path, **params):
        try:
            response = requests.get(self.url + '/api/' + path, headers=self.headers, params=params,
                                    timeout=(3, config.OPTIONS['api_timeout']), allow_redirects=False)
            if response.status_code != 200:
                raise BitmsError(f'BITMS HTTP {response.status_code}', response.status_code)
            if path == 'terminal/screen_preset':
                self.wan_ip = response.headers.get('X-BITMS-Client-IP', 'N/A')
            payload = response.json()
            if payload['code'] != 200 or not isinstance(payload['data'], (list, dict)):
                raise BitmsError('BITMS 응답 오류')
            return payload['data']
        except (requests.RequestException, ValueError, KeyError, TypeError):
            raise BitmsError('BITMS 연결 오류') from None
