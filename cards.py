import random

SUITS = ["♠", "♥", "♦", "♣"]
BLACK_SUITS = {"♠", "♣"}
RED_SUITS = {"♥", "♦"}
RANKS = ["2", "3", "4", "5", "6", "7", "8", "9", "10", "V", "D", "R", "A"]


class Card:
    def __init__(self, rank, suit=None, joker_color=None):
        self.rank = rank
        self.suit = suit
        self.joker_color = joker_color

    def is_joker(self):
        return self.rank == "JOKER"

    def color_family(self):
        if self.is_joker():
            return self.joker_color
        if self.suit in BLACK_SUITS:
            return "NOIR"
        if self.suit in RED_SUITS:
            return "ROUGE"
        return None

    def __str__(self):
        if self.is_joker():
            icon = "🖤" if self.joker_color == "NOIR" else "❤️"
            return f"🃏JOKER({icon} {self.joker_color})"
        return f"{self.rank}{self.suit}"

    def __repr__(self):
        return self.__str__()


def create_deck():
    deck = [Card(rank, suit) for suit in SUITS for rank in RANKS]
    deck.append(Card("JOKER", joker_color="NOIR"))
    deck.append(Card("JOKER", joker_color="ROUGE"))
    random.shuffle(deck)
    return deck
