import random
from game.cards import Card, SUITS, BLACK_SUITS, RED_SUITS, create_deck


class Player:
    def __init__(self, name, is_bot=False):
        self.name = name
        self.is_bot = is_bot
        self.hand = []
        self.card_called = False
        self.vulnerable_to_counter = False
        self.was_countered = False

    def reset_for_round(self):
        self.hand = []
        self.card_called = False
        self.vulnerable_to_counter = False
        self.was_countered = False

    def update_one_card_state(self):
        if len(self.hand) == 1:
            if not self.card_called:
                self.vulnerable_to_counter = True
        else:
            self.card_called = False
            self.vulnerable_to_counter = False

    def call_carte(self):
        if len(self.hand) == 1:
            self.card_called = True
            self.vulnerable_to_counter = False
            return True
        return False


class GameEngine:
    def __init__(self, bot_names, cards_per_player=7, player_name="Ange", round_number=1):
        if not (1 <= len(bot_names) <= 3):
            raise ValueError("Il faut entre 1 et 3 bots (2 à 4 joueurs au total).")

        clean_name = player_name.strip() if player_name and player_name.strip() else "Joueur"
        self.players = [Player(clean_name, is_bot=False)]
        for bname in bot_names:
            self.players.append(Player(bname, is_bot=True))

        self.cards_per_player = cards_per_player
        self.round_number = round_number
        self.setup_round(starting_idx=(round_number - 1) % len(self.players))

    def setup_round(self, starting_idx=0):
        for p in self.players:
            p.reset_for_round()

        self.deck = create_deck()
        self.discard_pile = []
        self.current_idx = starting_idx
        self.direction = 1
        self.active_suit = None
        self.pending_draw = 0
        self.attack_type = None
        self.winner = None
        self.logs = []
        self.bot_decisions = []

        for _ in range(self.cards_per_player):
            for p in self.players:
                self.draw_cards(p, 1, silent=True)

        first_card = self.deck.pop()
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
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle Joker (+4 cartes, couleur {self.active_suit}).")
        elif first_card.rank == "A":
            self.attack_type = "AS"
            self.pending_draw = 3
            self.active_suit = first_card.suit
            self.logs.append(f"Manche {self.round_number} ! Carte initiale : {first_card} -> règle As (+3 cartes).")
        elif first_card.rank == "V":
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
        return self.discard_pile[-1]

    def active_color_family(self):
        if self.active_suit in BLACK_SUITS:
            return "NOIR"
        if self.active_suit in RED_SUITS:
            return "ROUGE"
        return None

    def next_player_index(self, steps=1):
        n = len(self.players)
        return (self.current_idx + steps * self.direction) % n

    def recycle_discard_if_needed(self):
        if len(self.deck) == 0 and len(self.discard_pile) > 1:
            top = self.discard_pile.pop()
            recycled = self.discard_pile[:]
            self.discard_pile = [top]
            random.shuffle(recycled)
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

    def can_play_card(self, card: Card) -> bool:
        if card.rank == "8":
            return True
        if self.pending_draw > 0:
            if self.attack_type == "JOKER":
                return card.is_joker() and card.joker_color == self.active_color_family()
            if self.attack_type == "AS":
                return card.rank == "A" or card.is_joker()
            if self.attack_type == "AS_JOKER_CUMUL":
                return card.is_joker()
            return False
        if self.active_suit is None:
            return True
        if card.is_joker():
            return card.joker_color == self.active_color_family()
        if card.suit == self.active_suit:
            return True
        if card.rank == self.top_card.rank:
            return True
        return False

    def counter_player(self, counter_actor: Player, target: Player):
        if target is not counter_actor and len(target.hand) == 1 and target.vulnerable_to_counter:
            target.vulnerable_to_counter = False
            target.was_countered = True
            self.logs.append(f"CONTRE de {counter_actor.name} sur {target.name} ! (+2 cartes de pénalité)")
            self.draw_cards(target, 2)
            return True
        return False

    def play_card(self, player: Player, card_index: int, chosen_suit=None):
        if player is not self.current_player or self.winner is not None:
            return False, "Ce n'est pas ton tour."

        if not (0 <= card_index < len(player.hand)):
            return False, "Index de carte invalide."

        card = player.hand[card_index]
        if not self.can_play_card(card):
            if card.is_joker() and self.pending_draw == 0:
                fam = self.active_color_family()
                allowed = "♠ ou ♣" if fam == "NOIR" else "♥ ou ♦"
                return False, f"{card} ne peut être joué que sur du {fam} ({allowed})."
            if self.pending_draw > 0:
                return False, f"Attaque en cours (+{self.pending_draw}) : tu dois contrer ou piocher !"
            return False, f"{card} ne peut pas être joué sur {self.top_card} (couleur active : {self.active_suit})."

        player.hand.pop(card_index)
        self.discard_pile.append(card)
        self.logs.append(f"{player.name} joue {card}.")

        if len(player.hand) == 0:
            self.winner = player
            self.pending_draw = 0
            self.attack_type = None
            self.logs.append(f"🎉 Fin de la manche {self.round_number} ! {player.name} à gagné 🎊")
            return True, "Manche gagnée !"

        player.update_one_card_state()
        steps_to_advance = 1

        prev_attack = self.attack_type
        if card.rank == "8":
            self.pending_draw = 0
            self.attack_type = None
            if chosen_suit not in SUITS:
                chosen_suit = random.choice(SUITS)
            self.active_suit = chosen_suit
            self.logs.append(f"8 Américain contre et demande {self.active_suit}")

        elif card.is_joker():
            self.active_suit = "♠" if card.joker_color == "NOIR" else "♥"
            if prev_attack in ("AS", "AS_JOKER_CUMUL"):
                self.attack_type = "AS_JOKER_CUMUL"
                self.pending_draw = 8
                self.logs.append(f"🃏 {card} contre l'As ! Cumul : 8 cartes pour le prochain joueur sans contre.")
            else:
                self.attack_type = "JOKER"
                self.pending_draw += 4
                self.logs.append(f"🃏 {card} ! Cumul : +{self.pending_draw} cartes.")

        elif card.rank == "A":
            self.attack_type = "AS"
            self.pending_draw += 3
            self.active_suit = card.suit
            self.logs.append(f"As joué ! Cumul actuel : +{self.pending_draw} cartes pour le prochain joueur !")

        elif card.rank == "V":
            skipped = self.players[self.next_player_index(1)]
            steps_to_advance = 2
            self.active_suit = card.suit
            self.logs.append(f"Valet ! {skipped.name} passe son tour, la main va au joueur suivant.")

        else:
            self.active_suit = card.suit

        self.current_idx = self.next_player_index(steps_to_advance)
        return True, "Coup joué."
