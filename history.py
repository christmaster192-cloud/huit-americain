import json
import os
from datetime import datetime

HISTORY_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "historique.json")


def load_history():
    """Charge la liste des parties enregistrées depuis historique.json."""
    if not os.path.exists(HISTORY_FILE):
        return []
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_game_record(engine):
    """Enregistre le résumé d'une partie terminée dans historique.json."""
    if engine.winner is None:
        return None

    history = load_history()
    record = {
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "player_name": engine.players[0].name,
        "num_bots": sum(1 for p in engine.players if p.is_bot),
        "players": [p.name for p in engine.players],
        "winner": engine.winner.name,
        "moves_count": len(engine.logs),
        "last_events": engine.logs[-3:],
    }
    history.append(record)

    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)

    return record


def print_history(limit=10):
    """Affiche les dernières parties jouées."""
    history = load_history()
    print("\n" + "=" * 54)
    print("📜 HISTORIQUE DES PARTIES")
    print("=" * 54)

    if not history:
        print("Aucune partie enregistrée pour le moment.")
        print("=" * 54)
        return

    recent = history[-limit:]
    wins_by_player = {}
    for item in history:
        w = item.get("winner", "Inconnu")
        wins_by_player[w] = wins_by_player.get(w, 0) + 1

    print("Victoires cumulées :", " | ".join(f"{k}: {v}" for k, v in wins_by_player.items()))
    print("-" * 54)

    for idx, item in enumerate(recent, start=max(1, len(history) - len(recent) + 1)):
        joueurs = ", ".join(item.get("players", []))
        print(f"#{idx} | {item.get('date')} | Gagnant : {item.get('winner')} | Joueurs : {joueurs}")

    print("=" * 54)
