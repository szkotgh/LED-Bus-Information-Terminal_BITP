def weather(client, station_id):
    return client.get('weather/weather', stationId=station_id)


def air(client):
    return client.get('weather/airpollution')
