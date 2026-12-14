from src.config import data_dir, read_json, write_json
from src.models import Game, SourceDoc
from src.services.match import load_sample


def load_data(mode):
    if mode == 'sample':
        return load_sample()[:2]
    folder = data_dir(mode)
    games = [Game.model_validate(g) for g in read_json(folder / 'games.json', [])]
    docs = [SourceDoc.model_validate(d) for d in read_json(folder / 'documents.json', [])]
    return games, docs


def save_games(games):
    write_json(data_dir('live') / 'games.json', [g.model_dump() for g in games])


def statistics(games, docs):
    linked = {d.game_id for d in docs if d.own and d.text.strip()}
    return {'games': len(games), 'documents': len(docs),
            'linked_games': sum(g.id in linked for g in games),
            'missing_game_ids': [g.id for g in games if g.id not in linked]}
