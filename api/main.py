import json
import uuid
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from pathlib import Path
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

from game.engine import GameEngine
from storage import (
    get_sorted_humans_leaderboard,
    pick_bot_names,
    record_human_match_result,
    save_match_record,
)

SESSIONS = {}


def serialize_card(card):
    if card is None:
        return None
    return {
        "label": str(card),
        "rank": card.rank,
        "suit": card.suit,
        "joker_color": card.joker_color,
    }


def advance_bots_until_human_or_end(session):
    engine = session["engine"]
    human = engine.players[0]
    guard = 0

    while engine.winner is None and engine.current_player is not human and guard < 80:
        guard += 1
        bot = engine.current_player

        if engine.pending_draw > 0:
            counter_idx = next(
                (i for i, c in enumerate(bot.hand) if engine.can_play_card(c)),
                None,
            )
            if counter_idx is not None:
                card = bot.hand[counter_idx]
                chosen_suit = "♠" if card.rank == "8" else None
                engine.play_card(bot, counter_idx, chosen_suit=chosen_suit)
            else:
                engine.accept_pending_draw(bot)
            continue

        playable_idx = next(
            (i for i, c in enumerate(bot.hand) if engine.can_play_card(c)),
            None,
        )
        if playable_idx is not None:
            card = bot.hand[playable_idx]
            chosen_suit = None
            if card.rank == "8":
                suits = ["♠", "♥", "♦", "♣"]
                chosen_suit = max(
                    suits, key=lambda s: sum(1 for hc in bot.hand if hc.suit == s)
                )
            engine.play_card(bot, playable_idx, chosen_suit=chosen_suit)
            if len(bot.hand) == 1:
                bot.call_carte()
                engine.logs.append(f"{bot.name} annonce : CARTE !")
        else:
            drawn = engine.draw_cards(bot, 1)
            if drawn and engine.can_play_card(drawn[-1]):
                chosen_suit = None
                if drawn[-1].rank == "8":
                    suits = ["♠", "♥", "♦", "♣"]
                    chosen_suit = max(suits, key=lambda s: sum(1 for hc in bot.hand if hc.suit == s))
                engine.play_card(bot, len(bot.hand) - 1, chosen_suit=chosen_suit)
                if len(bot.hand) == 1:
                    bot.call_carte()
                    engine.logs.append(f"{bot.name} annonce : CARTE !")
            else:
                engine.current_idx = engine.next_player_index(1)

        # Vérifie si un joueur vulnérable à 1 carte peut être contré
        for other in engine.players:
            if other is not bot and len(other.hand) == 1 and other.vulnerable_to_counter:
                engine.counter_player(bot, other)
                break

    if engine.winner is not None and not session["round_recorded"]:
        session["round_recorded"] = True
        winner_name = engine.winner.name
        session["scores"][winner_name] = session["scores"].get(winner_name, 0) + 1
        if session["scores"][winner_name] >= session["target_wins"]:
            session["match_winner"] = winner_name
            human_name = human.name
            record_human_match_result(
                human_name,
                won_match=(winner_name == human_name),
                rounds_won=session["scores"].get(human_name, 0),
            )
            save_match_record(
                {
                    "human_player": human_name,
                    "bots": [p.name for p in engine.players if p.is_bot],
                    "scores": session["scores"],
                    "match_winner": winner_name,
                }
            )



def compute_counter_state(engine):
    import time
    if engine.winner is not None:
        return False, 0.0
    human = engine.players[0]
    if len(human.hand) == 1 and not human.card_called:
        return False, 0.0
    now = time.monotonic()
    best_remaining = 0.0
    for target in engine.players:
        if target is human:
            continue
        if engine.can_be_countered(target, human, now=now):
            if engine.is_human_only_multiplayer:
                best_remaining = max(best_remaining, 6.0)
            elif target.one_card_timestamp is not None:
                rem = max(0.0, 6.0 - (now - target.one_card_timestamp))
                best_remaining = max(best_remaining, round(rem, 1))
    return best_remaining > 0.0, best_remaining


def serialize_state(game_id, session, message=None):
    engine = session["engine"]
    human = engine.players[0]
    cur = engine.current_player
    return {
        "game_id": game_id,
        "message": message,
        "mode": session["mode"],
        "target_wins": session["target_wins"],
        "round_number": engine.round_number,
        "scores": session["scores"],
        "match_winner": session["match_winner"],
        "round_winner": engine.winner.name if engine.winner else None,
        "current_turn": cur.name if cur else None,
        "is_human_turn": engine.winner is None and cur is human,
        "can_pass": engine.winner is None and cur is human and engine.pending_draw == 0 and engine.has_drawn_this_turn,
        "top_card": serialize_card(engine.top_card),
        "active_suit": engine.active_suit,
        "pending_draw": engine.pending_draw,
        "attack_type": engine.attack_type,
        "hand": [
            {
                "index": idx,
                "label": str(card),
                "rank": card.rank,
                "suit": card.suit,
                "joker_color": card.joker_color,
                "playable": engine.can_play_card(card),
            }
            for idx, card in enumerate(human.hand)
        ],
        "players": [
            {
                "name": p.name,
                "is_bot": p.is_bot,
                "cards_count": len(p.hand),
                "card_called": p.card_called,
            }
            for p in engine.players
        ],
        "logs": engine.logs[-12:],
    }



WEB_INDEX = Path(__file__).resolve().parent.parent / "web" / "index.html"


async def home(request):
    return FileResponse(WEB_INDEX, media_type="text/html; charset=utf-8")



async def pass_turn_action(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)
    engine = session["engine"]
    human = engine.players[0]
    ok, msg = engine.pass_turn(human)
    if ok:
        advance_bots_until_human_or_end(session)
    return JSONResponse(serialize_state(game_id, session, message=msg))


async def call_carte_action(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)
    engine = session["engine"]
    human = engine.players[0]
    if human.call_carte():
        engine.logs.append(f"{human.name} annonce : CARTE !")
        msg = "Annonce CARTE enregistrée !"
    else:
        msg = "Tu dois avoir exactement 1 carte pour annoncer CARTE."
    return JSONResponse(serialize_state(game_id, session, message=msg))


async def counter_action(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)
    engine = session["engine"]
    human = engine.players[0]
    countered_any = False
    for target in engine.players:
        if target is not human and engine.counter_player(human, target):
            countered_any = True
    if countered_any:
        advance_bots_until_human_or_end(session)
        msg = "Contre réussi (+2 cartes de pénalité) !"
    else:
        msg = "Aucun adversaire vulnérable à contrer pour le moment."
    return JSONResponse(serialize_state(game_id, session, message=msg))



async def next_round_action(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)
    engine = session["engine"]
    if engine.winner is None or session["match_winner"] is not None:
        return JSONResponse(serialize_state(game_id, session, message="Manche suivante indisponible."))
    human = engine.players[0]
    bot_names = [pl.name for pl in engine.players if pl.is_bot]
    next_round_num = engine.round_number + 1
    new_engine = GameEngine(
        bot_names=bot_names,
        cards_per_player=engine.cards_per_player,
        player_name=human.name,
        round_number=next_round_num,
    )
    session["engine"] = new_engine
    session["round_recorded"] = False
    advance_bots_until_human_or_end(session)
    return JSONResponse(serialize_state(game_id, session, message=f"Manche {next_round_num} lancée !"))


async def surrender_action(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)
    engine = session["engine"]
    human = engine.players[0]
    bots = [pl.name for pl in engine.players if pl.is_bot]
    winner_name = bots[0] if bots else "Adversaire"
    session["match_winner"] = winner_name
    record_human_match_result(
        human.name,
        won_match=False,
        rounds_won=session["scores"].get(human.name, 0),
    )
    save_match_record(
        {
            "human_player": human.name,
            "bots": bots,
            "scores": session["scores"],
            "match_winner": winner_name,
            "surrendered": True,
        }
    )
    return JSONResponse(serialize_state(game_id, session, message="Tu as abandonné la partie classée."))


async def health(request):
    return JSONResponse({"status": "ok", "game": "8 Américain"})


async def leaderboard(request):
    humans, champion = get_sorted_humans_leaderboard()
    podium = []
    for idx, player in enumerate(humans, start=1):
        role = (
            "Champion"
            if idx == 1
            else ("Second" if idx == 2 else ("Troisième" if idx == 3 else None))
        )
        podium.append({**player, "rank": idx, "podium_role": role})
    return JSONResponse({"champion": champion, "players": podium})


async def create_game(request):
    try:
        payload = await request.json()
    except json.JSONDecodeError:
        payload = {}

    player_name = str(payload.get("player_name") or "Ange").strip() or "Ange"
    mode = "ranked" if payload.get("mode") == "ranked" else "quick"
    target_wins = 1 if mode == "quick" else 5
    try:
        num_bots = int(payload.get("num_bots", 2))
    except (TypeError, ValueError):
        num_bots = 2
    num_bots = max(1, min(3, num_bots))

    bot_names = pick_bot_names(num_bots, exclude_names=[player_name])
    engine = GameEngine(bot_names=bot_names, player_name=player_name, round_number=1)

    game_id = str(uuid.uuid4())[:8]
    scores = {player_name: 0}
    for b in bot_names:
        scores[b] = 0

    session = {
        "engine": engine,
        "mode": mode,
        "target_wins": target_wins,
        "scores": scores,
        "match_winner": None,
        "round_recorded": False,
    }
    SESSIONS[game_id] = session
    advance_bots_until_human_or_end(session)
    return JSONResponse(serialize_state(game_id, session, message="Nouvelle partie lancée."))


async def get_game(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)
    return JSONResponse(serialize_state(game_id, session))


async def play_turn_card(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)

    try:
        payload = await request.json()
    except json.JSONDecodeError:
        payload = {}

    try:
        card_index = int(payload.get("card_index", -1))
    except (TypeError, ValueError):
        card_index = -1

    chosen_suit = payload.get("chosen_suit")
    engine = session["engine"]
    human = engine.players[0]

    if 0 <= card_index < len(human.hand) and human.hand[card_index].rank == "8":
        if chosen_suit not in ("♠", "♥", "♦", "♣"):
            chosen_suit = engine.active_suit or "♠"

    ok, msg = engine.play_card(human, card_index, chosen_suit=chosen_suit)
    if ok:
        advance_bots_until_human_or_end(session)
    return JSONResponse(serialize_state(game_id, session, message=msg))


async def draw_turn_card(request):
    game_id = request.path_params["game_id"]
    session = SESSIONS.get(game_id)
    if not session:
        return JSONResponse({"error": "Partie introuvable"}, status_code=404)

    engine = session["engine"]
    human = engine.players[0]

    if engine.winner is not None:
        return JSONResponse(serialize_state(game_id, session, message="La manche est terminée."))

    if engine.current_player is not human:
        return JSONResponse(serialize_state(game_id, session, message="Ce n'est pas ton tour."))

    if engine.pending_draw > 0:
        _, msg = engine.accept_pending_draw(human)
    else:
        drawn = engine.draw_cards(human, 1)
        if drawn:
            engine.has_drawn_this_turn = True
            engine.last_drawn_index = len(human.hand) - 1
            if engine.can_play_card(drawn[-1]):
                msg = f"Tu as pioché {drawn[-1]} : tu peux la jouer ou cliquer sur Passer."
            else:
                msg = f"Tu as pioché {drawn[-1]} : joue une carte valide ou clique sur Passer."
        else:
            engine.current_idx = engine.next_player_index(1)
            msg = "Aucune carte disponible dans la pioche, tour passé."

    advance_bots_until_human_or_end(session)
    return JSONResponse(serialize_state(game_id, session, message=msg))


app = Starlette(
    debug=True,
    routes=[
        Route("/", home, methods=["GET"]),
        Route("/health", health, methods=["GET"]),
        Route("/leaderboard", leaderboard, methods=["GET"]),
        Route("/games", create_game, methods=["POST"]),
        Route("/games/{game_id}", get_game, methods=["GET"]),
        Route("/games/{game_id}/play", play_turn_card, methods=["POST"]),
        Route("/games/{game_id}/draw", draw_turn_card, methods=["POST"]),
        Route("/games/{game_id}/pass", pass_turn_action, methods=["POST"]),
        Route("/games/{game_id}/call-carte", call_carte_action, methods=["POST"]),
        Route("/games/{game_id}/counter", counter_action, methods=["POST"]),
        Route("/games/{game_id}/next-round", next_round_action, methods=["POST"]),
        Route("/games/{game_id}/surrender", surrender_action, methods=["POST"]),
    ],
    middleware=[
        Middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_methods=["*"],
            allow_headers=["*"],
        )
    ],
)
