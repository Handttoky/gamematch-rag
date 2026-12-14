"""Metadata filters shared by sample and IGDB recommendation paths."""
def eligible(game, request):
    platform_aliases = {
        'PC':('pc','windows'), 'Mac':('mac',), 'Linux':('linux',),
        'Switch':('switch',), 'PlayStation':('playstation',), 'Xbox':('xbox',)}
    text=' '.join(game.platforms).casefold()
    if request.platform!='any' and not any(p in text for p in platform_aliases[request.platform]):return False
    modes=' '.join(game.modes).casefold()
    if request.play_style=='solo' and not any(p in modes for p in ('single','싱글')):return False
    if request.play_style=='coop' and not any(p in modes for p in ('co-operative','co-op','cooperative','협동')):return False
    return True
