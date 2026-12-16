import random
import time
from game.cards import Card, SUITS, create_deck


class Player:
    def __init__(self, name, is_bot=False):
        self.name = name
        self.is_bot = is_bot
        self.hand = []
        self.card_called = False
        self.vulnerable_to_counter = False
        self.was_countered = False
        self.one_card_timestamp = None

    def reset_for_round(self):
        self.hand = []
        self.card_called = False
        self.vulnerable_to_counter = False
        self.was_countered = False
        self.one_card_timestamp = None

    def update_one_card_state(self):
        if len(self.hand) == 1:
            if self.one_card_timestamp is None:
                self.one_card_timestamp = time.monotonic()
            self.vulnerable_to_counter = True
        else:
            self.card_called = False
            self.vulnerable_to_counter = False
            self.one_card_timestamp = None

    def call_carte(self):
        if len(self.hand) == 1:
            self.card_called = True
            self.vulnerable_to_counter = False
            self.one_card_timestamp = None
            return True
        return False


class GameEngine:
    def __init__(self, bot_names, cards_per_player=7, player_name="Ange", round_number=1, human_players=None):
        if human_players and len(human_players) > 1:
            self.players = [Player(hname.strip() or f"Joueur {i+1}", is_bot=False) for i, hname in enumerate(human_players)]
        else:
            clean_name = player_name.strip() if player_name and player_name.strip() else "Joueur"
            self.players = [Player(clean_name, is_bot=False)]
        for bname in bot_names:
            self.players.append(Player(bname, is_bot=True))
        self.cards_per_player = cards_per_player
        self.round_number = round_number
        self.setup_round(starting_idx=(round_number - 1) % len(self.players))

    @property
    def is_human_only_multiplayer(self):
        return sum(1 for p in self.players if not p.is_bot) >= 2 and all(not p.is_bot for p in self.players)

    def setup_round(self, starting_idx=0):
        for p in self.players:
            p.reset_for_round()
        self.deck = create_deck()
        random.shuffle(self.deck)
        self.discard_pile = []
        self.current_idx = starting_idx
        self.direction = 1
        self.active_suit = None
        self.pending_draw = 0
        self.attack_type = None
        self.winner = None
        self.has_drawn_this_turn = False
        self.last_drawn_index = None
        self.logs = []
        self.bot_decisions = []

        for _ in range(self.cards_per_player):
            for p in self.players:
                self.draw_cards(p, 1, silent=True)

        first_card = self.deck.pop() if self.deck else Card("7", "♠")
        self.discard_pile.append(first_card)
        self.pending_draw = 0
        self.attack_type = None

        if first_card.rank == "8":
            p0 = self.current_player
            suit_counts = {col: sum(1 for c in p0.hand if c.suit == col) for col in SUITS}
            self.active_suit = max(SUITS, key=lambda col: suit_counts[col])
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle du 8 appliquée ({self.active_suit}).")
        elif first_card.is_joker():
            self.attack_type = "JOKER"
            self.pending_draw = 4
            self.active_suit = "♠" if first_card.joker_color == "NOIR" else "♥"
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle Joker (+4 cartes).")
        elif first_card.rank == "A":
            self.attack_type = "AS"
            self.pending_draw = 3
            self.active_suit = first_card.suit
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle As (+3 cartes).")
        elif first_card.rank == "2":
            self.attack_type = "DEUX"
            self.pending_draw = 2
            self.active_suit = first_card.suit
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle 2 (+2 cartes).")
        elif first_card.rank == "J":
            self.active_suit = first_card.suit
            skipped = self.current_player
            self.current_idx = self.next_player_index(1)
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle Valet ({skipped.name} passe son tour).")
        else:
            self.active_suit = first_card.suit
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} (Couleur : {self.active_suit})")

    @property
    def current_player(self):
        return self.players[self.current_idx]

    @property
    def top_card(self):
        return self.discard_pile[-1] if self.discard_pile else None

    def active_color_family(self):
        top = self.top_card
        if top and top.is_joker():
            return top.joker_color
        if self.active_suit in ("♠", "♣"):
            return "NOIR"
        if self.active_suit in ("♥", "♦"):
            return "ROUGE"
        return None

    def next_player_index(self, steps=1):
        n = len(self.players)
        return (self.current_idx + steps * self.direction) % n

    def recycle_discard_if_needed(self):
        if len(self.deck) == 0 and len(self.discard_pile) > 1:
            top = self.discard_pile.pop()
            recycled = self.discard_pile[:]
            random.shuffle(recycled)
            self.discard_pile = [top]
            self.deck.extend(recycled)
            self.logs.append(f"Pioche vide ! {len(recycled)} cartes remélangées depuis la défausse.")

    def draw_cards(self, player, count, silent=False):
        drawn = []
        for _ in range(count):
            if len(self.deck) == 0:
                self.recycle_discard_if_needed()
            if len(self.deck) == 0:
                break
            card = self.deck.pop()
            player.hand.append(card)
            drawn.append(card)
        player.update_one_card_state()
        if not silent and drawn:
            self.logs.append(f"{player.name} pioche {len(drawn)} carte(s).")
        return drawn

    def accept_pending_draw(self, player: Player):
        if player is not self.current_player or self.pending_draw <= 0:
            return False, "Aucune attaque à encaisser."
        amount = self.pending_draw
        self.logs.append(f"{player.name} encaisse l'attaque et pioche {amount} carte(s) !")
        self.draw_cards(player, amount)
        self.pending_draw = 0
        self.attack_type = None
        self.current_idx = self.next_player_index(1)
        return True, f"{amount} cartes piochées."

    def pass_turn(self, player: Player):
        if player is not self.current_player or self.winner is not None:
            return False, "Ce n'est pas ton tour."
        if self.pending_draw > 0:
            return False, "Tu dois encaisser ou contrer l'attaque avant de passer."
        if not self.has_drawn_this_turn:
            return False, "Tu dois d'abord piocher une carte avant de pouvoir passer."
        self.logs.append(f"{player.name} passe son tour.")
        self.has_drawn_this_turn = False
        self.last_drawn_index = None
        self.current_idx = self.next_player_index(1)
        return True, "Tour passé."

    def can_play_card(self, card: Card) -> bool:
        # Le 8 américain peut contrer toutes les cartes sans exception (Joker, As, 2, etc.)
        if card.rank == "8":
            return True
        if card.is_joker():
            return True

        if self.pending_draw > 0:
            if self.attack_type == "JOKER":
                return False
            if self.attack_type == "DEUX":
                return card.rank == "2"
            if self.attack_type == "AS":
                return card.rank == "A"
            return False

        top = self.top_card
        if top and top.is_joker():
            allowed_suits = ("♠", "♣") if top.joker_color == "NOIR" else ("♥", "♦")
            return card.suit in allowed_suits

        if self.active_suit and card.suit == self.active_suit:
            return True
        if top and card.rank == top.rank:
            return True
        return False

    def can_be_countered(self, target: Player, counter_actor: Player, now: float | None = None) -> bool:
        if target is counter_actor or len(target.hand) != 1 or not target.vulnerable_to_counter:
            return False
        if self.is_human_only_multiplayer:
            return True
        t_now = time.monotonic() if now is None else now
        elapsed = (t_now - target.one_card_timestamp) if target.one_card_timestamp is not None else 0.0
        # Le bot attend 3s avant de pouvoir contrer l\x27humain ; fenêtre totale de 6s (3s défense + 3s contre)
        if counter_actor.is_bot and not target.is_bot:
            return 3.0 <= elapsed <= 6.0
        return elapsed <= 6.0

    def counter_player(self, counter_actor: Player, target: Player):
        if self.can_be_countered(target, counter_actor):
            self.logs.append(f"CONTRE de {counter_actor.name} sur {target.name} ! (+2 cartes de pénalité)")
            self.draw_cards(target, 2)
            target.was_countered = True
            return True
        return False

    def play_card(self, player: Player, card_index: int, chosen_suit=None):
        if player is not self.current_player or self.winner is not None:
            return False, "Ce n'est pas ton tour."
        if not (0 <= card_index < len(player.hand)):
            return False, "Index de carte invalide."

        card = player.hand[card_index]
        if not self.can_play_card(card):
            if self.pending_draw > 0:
                return False, f"Attaque en cours (+{self.pending_draw}) : tu dois contrer (8 ou Joker selon règle) ou piocher !"
            return False, f"{card} ne peut pas être joué sur {self.top_card} (couleur active : {self.active_suit})."

        player.hand.pop(card_index)
        self.discard_pile.append(card)
        self.logs.append(f"{player.name} joue {card}.")

        if len(player.hand) == 0:
            self.winner = player
            self.pending_draw = 0
            self.attack_type = None
            player.one_card_timestamp = None
            self.logs.append(f"🎉 Fin de la manche {self.round_number} ! {player.name} à gagné 🎊")
            return True, "Manche gagnée !"

        player.update_one_card_state()
        steps_to_advance = 1

        if card.rank == "8":
            self.pending_draw = 0
            self.attack_type = None
            if chosen_suit in SUITS:
                self.active_suit = chosen_suit
            else:
                self.active_suit = self.active_suit or "♠"
            self.logs.append(f"8 Américain contre et demande {self.active_suit}")
        elif card.is_joker():
            self.attack_type = "JOKER"
            self.pending_draw += 4
            self.active_suit = "♠" if card.joker_color == "NOIR" else "♥"
            self.logs.append(f"🃏 {card} ! Cumul : +{self.pending_draw} cartes.")
        elif card.rank == "2":
            self.attack_type = "DEUX"
            self.pending_draw += 2
            self.active_suit = card.suit
            self.logs.append(f"2 joué ! Cumul actuel : +{self.pending_draw} cartes pour le prochain joueur !")
        elif card.rank == "A":
            self.attack_type = "AS"
            self.pending_draw += 3
            self.active_suit = card.suit
            self.logs.append(f"As joué ! Cumul actuel : +{self.pending_draw} cartes pour le prochain joueur !")
        elif card.rank == "J":
            self.active_suit = card.suit
            skipped = self.players[self.next_player_index(1)]
            steps_to_advance = 2
            self.logs.append(f"Valet ! {skipped.name} passe son tour, la main va au joueur suivant.")
        else:
            self.active_suit = card.suit

        self.has_drawn_this_turn = False
        self.last_drawn_index = None
        self.current_idx = self.next_player_index(steps_to_advance)
        return True, "Coup joué."
