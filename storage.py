import json
import os
import random
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LEADERBOARD_FILE = os.path.join(BASE_DIR, "leaderboard.json")
BOT_MEMORY_FILE = os.path.join(BASE_DIR, "bot_memory.json")
MATCHES_FILE = os.path.join(BASE_DIR, "matches_history.json")

AFRICAN_BOT_NAMES = [
    "Kofi", "Ama", "Chidi", "Ngozi", "Kwame", "Amina",
    "Oumar", "Fatou", "Moussa", "Zainab", "Tariq", "Imani",
    "Benoit", "Essi", "Kodjo", "Adama", "Salimata", "Yaw",
    "Thabo", "Lerato", "Bakary", "Mariama", "Junior", "Awa"
]


def pick_bot_names(count: int, exclude_names=None):
    """Tire `count` prénoms africains réalistes et distincts."""
    excluded = {n.lower() for n in (exclude_names or [])}
    pool = [n for n in AFRICAN_BOT_NAMES if n.lower() not in excluded]
    random.shuffle(pool)
    if count <= len(pool):
        return pool[:count]
    return [f"Bot_{i+1}" for i in range(count)]


def _read_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return default


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_bot_memory():
    default_mem = {
        "weights": {
            "save_special_when_many_cards": 1.0,
            "attack_when_opponent_low": 1.2,
            "counter_one_card_penalty_avoid": 1.2,
            "stack_attack_when_possible": 1.3,
        },
        "games_observed": 0,
        "mistakes_logged": 0,
    }
    data = _read_json(BOT_MEMORY_FILE, default_mem)
    if "weights" not in data:
        data["weights"] = default_mem["weights"]
    return data


def update_bot_learning(bot_decisions_log, won_round: bool, caught_one_card: bool):
    """Ajuste les poids tactiques des bots selon les erreurs et résultats de la manche."""
    mem = load_bot_memory()
    w = mem["weights"]
    mem["games_observed"] = mem.get("games_observed", 0) + 1

    step = 0.12
    for decision in bot_decisions_log:
        kind = decision.get("kind")
        if kind == "wasted_8_or_joker_early":
            # Erreur : avoir posé un 8 ou un Joker alors qu'on avait plein de cartes et pas d'urgence
            w["save_special_when_many_cards"] = min(3.0, w.get("save_special_when_many_cards", 1.0) + step)
            mem["mistakes_logged"] = mem.get("mistakes_logged", 0) + 1
        elif kind == "missed_low_hand_attack":
            # Erreur : ne pas avoir attaqué (+3/+4) alors qu'un adversaire avait <= 2 cartes
            w["attack_when_opponent_low"] = min(3.0, w.get("attack_when_opponent_low", 1.2) + step)
            mem["mistakes_logged"] = mem.get("mistakes_logged", 0) + 1
        elif kind == "missed_stack_counter":
            # Erreur : avoir encaissé au lieu de contrer un cumul alors qu'on avait la carte
            w["stack_attack_when_possible"] = min(3.0, w.get("stack_attack_when_possible", 1.3) + step)
            mem["mistakes_logged"] = mem.get("mistakes_logged", 0) + 1

    if caught_one_card:
        w["counter_one_card_penalty_avoid"] = min(3.0, w.get("counter_one_card_penalty_avoid", 1.2) + step)
        mem["mistakes_logged"] = mem.get("mistakes_logged", 0) + 1

    if won_round:
        # Légère consolidation des réflexes gagnants
        for k in w:
            w[k] = min(3.0, round(w[k] + 0.03, 3))
    else:
        for k in w:
            w[k] = max(0.5, round(w[k] - 0.02, 3))

    _write_json(BOT_MEMORY_FILE, mem)
    return mem


def record_human_match_result(human_name: str, won_match: bool, rounds_won: int):
    """Met à jour le classement UNIQUEMENT pour les joueurs humains."""
    board = _read_json(LEADERBOARD_FILE, {})
    key = human_name.strip()
    if not key:
        return board

    player_stats = board.get(key, {
        "name": key,
        "matches_played": 0,
        "match_wins": 0,
        "rounds_won": 0,
        "last_played": None,
    })

    player_stats["matches_played"] += 1
    if won_match:
        player_stats["match_wins"] += 1
    player_stats["rounds_won"] += rounds_won
    player_stats["last_played"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    board[key] = player_stats
    _write_json(LEADERBOARD_FILE, board)
    return board


def save_match_record(match_summary: dict):
    history = _read_json(MATCHES_FILE, [])
    history.append(match_summary)
    _write_json(MATCHES_FILE, history)


def get_sorted_humans_leaderboard():
    board = _read_json(LEADERBOARD_FILE, {})
    humans = list(board.values())
    # Tri par victoires de matchs, puis manches gagnées, puis ratio/matchs joués
    humans.sort(
        key=lambda x: (
            x.get("match_wins", 0),
            x.get("rounds_won", 0),
            -x.get("matches_played", 0),
        ),
        reverse=True,
    )
    champion = humans[0]["name"] if humans and humans[0].get("match_wins", 0) > 0 else None
    return humans, champion


def print_leaderboard():
    humans, champion = get_sorted_humans_leaderboard()
    reset = "\033[0m"
    gold = "\033[93m"
    silver = "\033[96m"
    bronze = "\033[33m"
    print("\n" + "═" * 58)
    print("🏆  CLASSEMENT DES JOUEURS  🏆".center(58))
    print("═" * 58)
    if not humans:
        print("Aucun joueur enregistré pour le moment.")
        print("═" * 58 + "\n")
        return

    for rank, p in enumerate(humans, start=1):
        stats = (
            f"Matchs: {p['match_wins']}/{p['matches_played']} | "
            f"Manches: {p['rounds_won']}"
        )
        if rank == 1:
            print(f"{gold}  👑 [CHAMPION]   {p['name']} — {stats}{reset}")
        elif rank == 2:
            print(f"{silver}  🥈 [SECOND]     {p['name']} — {stats}{reset}")
        elif rank == 3:
            print(f"{bronze}  🥉 [TROISIÈME]  {p['name']} — {stats}{reset}")
        else:
            print(f"  #{rank:<2}            {p['name']} — {stats}")
    print("═" * 58 + "\n")
