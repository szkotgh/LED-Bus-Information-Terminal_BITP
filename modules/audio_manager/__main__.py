"""Play a one-off bus announcement via the configured BITMS server."""
import argparse
import subprocess

from modules import config, info_manager
from modules.audio_manager import play_wav
from modules.info_manager.apis.network import BitmsError, Client


def main():
    parser = argparse.ArgumentParser(description='BITMS에서 노선 안내 음성을 받아 현재 장치에서 한 번 재생합니다.')
    parser.add_argument('routes', nargs='+', help='한 번에 최대 4개 노선 번호')
    parser.add_argument('--minutes', type=int, help='도착까지 남은 분. 생략하면 곧 도착할 버스로 안내합니다.')
    args = parser.parse_args()
    try:
        client = Client(config.BITMS_URL, config.BITMS_TOKEN)
        screen = next((s for s in info_manager.presets(client) if s.command == 'bus_station_arrival'), None)
        play_wav(client.arrival_audio(args.routes, args.minutes, screen_id=screen.id if screen else None))
    except (BitmsError, ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'안내방송 시험 실패. {error}\n')


if __name__ == '__main__':
    main()
