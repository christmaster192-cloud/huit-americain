import os, sys
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import random
import select
import sys
import time
from datetime import datetime
from game.cards import SUITS, RED_SUITS
from game.engine import GameEngine
from storage import (
    load_bot_memory,
    pick_bot_names,
    print_leaderboard,
    record_human_match_result,
    save_match_record,
    update_bot_learning,
)

target_wins = 5


def colorize_card_text(text):
    reset = "\033[0m"
    red = "\033[91m"
    gold = "\033[93m"
    cyan = "\033[96m"

    if "✨" in text or "CHAMPION" in text:
        return f"{gold}{text}{reset}"
    if any(s in text for s in RED_SUITS) or "ROUGE" in text:
        return f"{red}{text}{reset}"
    if "JOKER" in text or "8" in text:
        return f"{cyan}{text}{reset}"
    return text


def timed_prompt(prompt_text, timeout=2.5):
    print(prompt_text, end="", flush=True)
    ready, _, _ = select.select([sys.stdin], [], [], timeout)
    if ready:
        line = sys.stdin.readline()
        return line.strip().lower()
    print("\n(Temps écoulé)")
    return ""


def check_carte_and_counter(engine: GameEngine, actor, weights: dict):
    human = engine.players[0]

    # Si un bot est à 1 carte sans avoir dit "Carte", l'humain peut le contrer
    for p in engine.players:
        if p.is_bot and len(p.hand) == 1 and p.vulnerable_to_counter and p is not actor:
            choice = timed_prompt(f"⚡ {p.name} n'a plus qu'1 carte ! Tape 'x' pour CONTRER (+2) : ", timeout=2.2)
            if choice == "x":
                engine.counter_player(human, p)
                return
            p.call_carte()
            engine.logs.append(f"✨ {p.name} annonce 'CARTE !' (dernière carte brillante).")

    # Si l'humain est à 1 carte sans avoir dit "Carte", les bots sont vigilants !
    if len(human.hand) == 1 and human.vulnerable_to_counter:
        choice = timed_prompt("🔥 Il te reste 1 carte ! Tape 'c' vite pour dire 'CARTE' : ", timeout=2.2)
        if choice == "c":
            human.call_carte()
            engine.logs.append("✨ Tu as annoncé 'CARTE !' — ta dernière carte brille et est protégée !")
        else:
            # Plus le poids d'apprentissage est haut, plus les bots réagissent vite
            counter_chance = min(0.95, 0.65 + (weights.get("counter_one_card_penalty_avoid", 1.2) - 1.0) * 0.15)
            if random.random() < counter_chance:
                bot_counter = random.choice([b for b in engine.players if b.is_bot])
                engine.counter_player(bot_counter, human)
            else:
                human.call_carte()
                engine.logs.append("✨ Tu as échappé au contre de justesse !")


def choose_suit_cli():
    mapping = {"1": "♠", "2": "♥", "3": "♦", "4": "♣"}
    while True:
        print("Choisis la couleur demandée : 1) ♠  2) ♥  3) ♦  4) ♣")
        ans = input("Ton choix (1-4) : ").strip()
        if ans in mapping:
            return mapping[ans]
        print("Choix invalide.")


def bot_best_suit(bot):
    counts = {s: 0 for s in SUITS}
    for c in bot.hand:
        if c.suit in counts:
            counts[c.suit] += 1
    return max(SUITS, key=lambda s: (counts[s], random.random()))


def choose_bot_card_index(engine: GameEngine, bot, weights: dict):
    playable = [i for i, c in enumerate(bot.hand) if engine.can_play_card(c)]
    if not playable:
        return None

    # Contre d'attaque en cours
    if engine.pending_draw > 0:
        return playable[0]

    next_p = engine.players[engine.next_player_index(1)]
    opponent_threat = len(next_p.hand) <= 2

    # Détection d'opportunité d'attaque (As ou Joker) quand l'adversaire est dangereux
    attacks = [i for i in playable if bot.hand[i].rank == "A" or bot.hand[i].is_joker()]
    if attacks and opponent_threat:
        return attacks[0]

    # Sinon éviter de gaspiller un 8 ou un Joker si on a d'autres cartes et pas de menace
    non_specials = [
        i for i in playable
        if bot.hand[i].rank != "8" and not bot.hand[i].is_joker()
    ]
    if non_specials and not opponent_threat:
        save_prob = min(0.9, 0.5 + (weights.get("save_special_when_many_cards", 1.0) - 1.0) * 0.2)
        if len(bot.hand) >= 4 and random.random() < save_prob:
            return random.choice(non_specials)

    # Si le bot pose un 8 ou Joker avec >= 5 cartes sans menace, on note une erreur potentielle
    chosen_idx = non_specials[0] if non_specials else playable[0]
    chosen_card = bot.hand[chosen_idx]
    if (chosen_card.rank == "8" or chosen_card.is_joker()) and len(bot.hand) >= 5 and not opponent_threat:
        engine.bot_decisions.append({"bot": bot.name, "kind": "wasted_8_or_joker_early"})

    # Log si l'adversaire suivant avait <= 2 cartes et qu'une attaque n'a pas été lancée
    if opponent_threat and chosen_card.rank != "A" and not chosen_card.is_joker():
        has_attack_in_hand = any(c.rank == "A" or c.is_joker() for c in bot.hand)
        if has_attack_in_hand:
            engine.bot_decisions.append({"bot": bot.name, "kind": "missed_low_hand_attack"})

    return chosen_idx


def bot_turn(engine: GameEngine, bot, weights: dict):
    idx = choose_bot_card_index(engine, bot, weights)
    if idx is not None:
        card = bot.hand[idx]
        chosen = bot_best_suit(bot) if card.rank == "8" else None
        engine.play_card(bot, idx, chosen_suit=chosen)
        check_carte_and_counter(engine, bot, weights)
    else:
        if engine.pending_draw > 0:
            # Vérifie s'il avait un contre possible non joué
            if engine.attack_type == "JOKER" and any(c.is_joker() and c.joker_color == engine.active_color_family() for c in bot.hand):
                engine.bot_decisions.append({"bot": bot.name, "kind": "missed_stack_counter"})
            elif engine.attack_type == "AS" and any(c.rank == "A" for c in bot.hand):
                engine.bot_decisions.append({"bot": bot.name, "kind": "missed_stack_counter"})
            engine.accept_pending_draw(bot)
        else:
            engine.draw_cards(bot, 1)
            if engine.can_play_card(bot.hand[-1]):
                last_idx = len(bot.hand) - 1
                card = bot.hand[last_idx]
                chosen = bot_best_suit(bot) if card.rank == "8" else None
                engine.play_card(bot, last_idx, chosen_suit=chosen)
                check_carte_and_counter(engine, bot, weights)
            else:
                engine.current_idx = engine.next_player_index(1)


def print_status(engine: GameEngine, scores: dict):
    print("\n" + "=" * 58)
    score_line = " | ".join(f"{name}: {pts}/{target_wins} manches" for name, pts in scores.items())
    print(f"Manche {engine.round_number} (1er à {target_wins}) — {score_line}")
    top_disp = colorize_card_text(str(engine.top_card))
    suit_disp = colorize_card_text(str(engine.active_suit))
    joker_info = f" | Couleur Joker : {engine.active_color_family()}" if "JOKER" in str(engine.top_card).upper() else ""
    print(f"Dessus : [{top_disp}]{joker_info} | Pioche : {len(engine.deck)}")
    if engine.pending_draw > 0:
        print(f"⚠️  ATTAQUE EN COURS ({engine.attack_type}) : +{engine.pending_draw} cartes à piocher (ou contrer !)")
    print("Joueurs :", " | ".join(
        f"{p.name}: {len(p.hand)}c" + (colorize_card_text(" ✨CARTE!") if p.card_called else "")
        for p in engine.players
    ))
    for line in engine.logs[-4:]:
        print("  •", colorize_card_text(line))
    print("=" * 58)


def play_single_round(bot_names, player_name, round_number, scores, weights, target_wins=5):
    engine = GameEngine(bot_names=bot_names, cards_per_player=7, player_name=player_name, round_number=round_number)
    human = engine.players[0]

    while engine.winner is None:
        print_status(engine, scores)
        current = engine.current_player
        if not current.is_bot and not any(engine.can_play_card(c) for c in current.hand):
            if engine.pending_draw > 0:
                engine.accept_pending_draw(current)
            else:
                drawn = engine.draw_cards(current, 1)
                if drawn and engine.can_play_card(drawn[0]):
                    print(f"Croupière : pioche auto {drawn[0]} — coup possible.")
                else:
                    engine.current_idx = engine.next_player_index(1)
            continue

        if current.is_bot:
            time.sleep(0.55)
            bot_turn(engine, current, weights)
            continue

        hand_items = []
        for i, c in enumerate(human.hand):
            label = f"[{i}] {c}"
            if len(human.hand) == 1 and human.card_called:
                label += " ✨"
            hand_items.append(colorize_card_text(label))
        print("Ta main :", "  ".join(hand_items))

        if engine.pending_draw > 0:
            print(f"Tape l'index d'une carte pour CONTRER (+{engine.pending_draw}), ou 'p' pour ENCAISSER et piocher {engine.pending_draw} cartes.")
        else:
            print("Tape l'index d'une carte pour jouer, 'p' pour piocher, ou 'c' si tu es à 1 carte.")

        action = input("Action : ").strip().lower()

        if action == "c":
            if human.call_carte():
                print("✨ 'CARTE' validé ! Ta dernière carte est brillante.")
            else:
                print("Tu n'as pas exactement 1 carte en main.")
            continue

        if action == "p":
            if engine.pending_draw > 0:
                engine.accept_pending_draw(human)
            else:
                drawn = engine.draw_cards(human, 1)
                if drawn:
                    print(f"Tu as pioché : {colorize_card_text(str(drawn[0]))}")
                    if engine.can_play_card(drawn[0]):
                        ans = input("Veux-tu jouer cette carte tout de suite ? (o/n) : ").strip().lower()
                        if ans == "o":
                            chosen = choose_suit_cli() if drawn[0].rank == "8" else None
                            ok, msg = engine.play_card(human, len(human.hand) - 1, chosen_suit=chosen)
                            if not ok:
                                print("Erreur :", msg)
                            else:
                                check_carte_and_counter(engine, human, weights)
                            continue
                engine.current_idx = engine.next_player_index(1)
            continue

        if action.isdigit():
            idx = int(action)
            if 0 <= idx < len(human.hand):
                card = human.hand[idx]
                chosen = choose_suit_cli() if card.rank == "8" else None
                ok, msg = engine.play_card(human, idx, chosen_suit=chosen)
                if not ok:
                    print("⚠️ ", msg)
                else:
                    check_carte_and_counter(engine, human, weights)
            else:
                print("⚠️  Index hors limites.")
        else:
            print("⚠️  Commande non reconnue.")

    print_status(engine, scores)
    caught_any_bot = any(p.is_bot and p.was_countered for p in engine.players)
    updated_mem = update_bot_learning(
        engine.bot_decisions,
        won_round=engine.winner.is_bot,
        caught_one_card=caught_any_bot,
    )
    return engine.winner, updated_mem["weights"]


def main():
    while True:
        print("=== 8 AMÉRICAIN ===")
        print("1 - Partie rapide")
        print("2 - Partie classée (5 manches)")
        print("c - Voir le classement des joueurs")
        while True:
            mode = input("Choisis le mode (1, 2 ou c) : ").strip().lower()
            if mode == "c":
                print_leaderboard()
                continue
            if mode in ("1", "2", ""):
                target_wins = 1 if mode == "1" else 5
                mode_label = "PARTIE RAPIDE" if mode == "1" else "PARTIE CLASSÉE (1er à 5 manches)"
                break
            print("Saisie ignorée : choisis 1 ou 2.")

        print(f"--- {mode_label} ---")
        mem = load_bot_memory()
        weights = mem["weights"]

        while True:
            menu = input("Tape 'j' pour jouer un match, 'c' pour voir le classement des joueurs : ").strip().lower()
            if menu == "c":
                print_leaderboard()
            elif menu == "j" or menu == "":
                break
            else:
                print("Saisie ignorée : tu peux réessayer tranquillement.")

        player_name = input("Entre ton nom de joueur : ").strip()
        if not player_name:
            player_name = "Ange"

        while True:
            nb = input("Combien de bots (1, 2 ou 3) ? ").strip()
            if nb in ("1", "2", "3"):
                num_bots = int(nb)
                break
            print("Saisie ignorée : entre 1, 2 ou 3.")

        bot_names = pick_bot_names(num_bots, exclude_names=[player_name])
        print("Adversaires tirés au sort :", ", ".join(bot_names))

        scores = {player_name: 0}
        for b in bot_names:
            scores[b] = 0

        round_num = 1
        match_winner = None

        while match_winner is None:
            round_winner, weights = play_single_round(bot_names, player_name, round_num, scores, weights, target_wins)
            scores[round_winner.name] += 1
            if target_wins == 1:
                match_winner = round_winner
            else:
                print(f"\n➡️  {round_winner.name} remporte la manche {round_num} ! ({scores[round_winner.name]}/{target_wins})")
                if scores[round_winner.name] >= target_wins:
                    match_winner = round_winner
                round_num += 1

        human_won_match = match_winner.name == player_name
        record_human_match_result(player_name, won_match=human_won_match, rounds_won=scores[player_name])
        save_match_record({
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "human_player": player_name,
            "bots": bot_names,
            "scores": scores,
            "match_winner": match_winner.name,
        })
        print(f"\n🎉 Fin de la partie ! {match_winner.name} à gagné 🎊")
        print_leaderboard()

        while True:
            again = input("\nVeux-tu rejouer une partie ? (o/n) : ").strip().lower()
            if again in ("o", "oui", "y", "yes"):
                print("\n🔄 Nouvelle partie en préparation...\n")
                break
            elif again in ("n", "non", "no"):
                print("Merci d'avoir joué ! À bientôt 👋")
                return
            else:
                print("Saisie ignorée : réponds par 'o' (oui) ou 'n' (non).")


if __name__ == "__main__":
    main()
