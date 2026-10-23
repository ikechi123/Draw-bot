"""Explicit scope and season metadata; no inferred calendar-year competitions."""
LEAGUES = {
    'IT2': {'name': 'Italy — Serie B', 'source': 'it.2', 'division': 'I2', 'active': True},
    'FR2': {'name': 'France — Ligue 2', 'source': 'fr.2', 'division': 'F2', 'active': True},
    'EN2': {'name': 'England — Championship', 'source': 'en.2', 'division': 'E1', 'active': True},
    'IR1': {'name': 'Iran — Persian Gulf Pro League', 'active': False},
    'AR2': {'name': 'Argentina — Primera Nacional', 'active': False},
    'AR4': {'name': 'Argentina — Primera C', 'active': False},
    'IT3A': {'name': 'Italy — Serie C, Group A', 'active': False},
    'ZA1': {'name': 'South Africa — Premier Soccer League', 'active': False},
    'KE1': {'name': 'Kenya — Premier League', 'active': False},
}
SEASONS = {
    f'{year}-{str(year+1)[2:]}': {
        'start': f'{year}-07-01',
        'end': '2020-09-15' if year == 2019 else f'{year+1}-07-01'
    } for year in range(2018, 2027)
}

def require_league(league, active=False):
    if league not in LEAGUES:
        raise ValueError(f'Unsupported competition: {league}')
    if active and not LEAGUES[league]['active']:
        raise ValueError(f'{league} pending: verified training coverage unavailable')
    return LEAGUES[league]
