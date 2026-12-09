#!/usr/bin/env python3
"""Baccarat TUI Trainer — Punto Banco simulation and training tool."""

import os
import sys
import random
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from enum import Enum

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.align import Align
    from rich import box
except ImportError:
    print("Installing required package: rich")
    import subprocess
    subprocess.run([sys.executable, "-m", "pip", "install", "rich"], check=True)
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.align import Align
    from rich import box

console = Console()

# ---------------------------------------------------------------------------
# Card model
# ---------------------------------------------------------------------------

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
RED_SUITS = {"♥", "♦"}


@dataclass
class Card:
    rank: str
    suit: str

    @property
    def value(self) -> int:
        if self.rank in ("10", "J", "Q", "K"):
            return 0
        if self.rank == "A":
            return 1
        return int(self.rank)

    @property
    def is_red(self) -> bool:
        return self.suit in RED_SUITS

    def __str__(self) -> str:
        return f"{self.rank}{self.suit}"


class Shoe:
    def __init__(self, num_decks: int = 8):
        self.num_decks = num_decks
        self.cards: List[Card] = []
        self.dealt = 0
        self._build()

    def _build(self):
        self.cards = [Card(r, s) for _ in range(self.num_decks) for s in SUITS for r in RANKS]
        random.shuffle(self.cards)
        self.dealt = 0
        # burn one card
        if self.cards:
            self.cards.pop()

    def deal(self) -> Card:
        if len(self.cards) < 10:
            self._build()
        self.dealt += 1
        return self.cards.pop()

    @property
    def remaining(self) -> int:
        return len(self.cards)

    @property
    def total_cards(self) -> int:
        return self.num_decks * 52

    @property
    def pct_remaining(self) -> float:
        return self.remaining / self.total_cards


# ---------------------------------------------------------------------------
# Game logic
# ---------------------------------------------------------------------------

class BetType(Enum):
    PLAYER = "Player"
    BANKER = "Banker"
    TIE = "Tie"
    PLAYER_PAIR = "Player Pair"
    BANKER_PAIR = "Banker Pair"


class GameResult(Enum):
    PLAYER_WIN = "Player Wins"
    BANKER_WIN = "Banker Wins"
    TIE = "Tie"


@dataclass
class Hand:
    cards: List[Card] = field(default_factory=list)

    @property
    def score(self) -> int:
        return sum(c.value for c in self.cards) % 10

    @property
    def is_natural(self) -> bool:
        return len(self.cards) == 2 and self.score in (8, 9)

    @property
    def is_pair(self) -> bool:
        return len(self.cards) >= 2 and self.cards[0].rank == self.cards[1].rank


@dataclass
class RoundResult:
    player: Hand
    banker: Hand
    result: GameResult
    is_natural: bool


def play_round(shoe: Shoe) -> RoundResult:
    """Execute a full Baccarat round following Punto Banco rules."""
    p = Hand()
    b = Hand()

    # Initial deal: P B P B
    p.cards.append(shoe.deal())
    b.cards.append(shoe.deal())
    p.cards.append(shoe.deal())
    b.cards.append(shoe.deal())

    natural = p.is_natural or b.is_natural

    if not natural:
        p_third: Optional[Card] = None
        # Player rule: draw on 0-5
        if p.score <= 5:
            p_third = shoe.deal()
            p.cards.append(p_third)

        # Banker rule
        if p_third is None:
            if b.score <= 5:
                b.cards.append(shoe.deal())
        else:
            ptv = p_third.value
            bs = b.score
            draw = False
            if bs <= 2:
                draw = True
            elif bs == 3:
                draw = ptv != 8
            elif bs == 4:
                draw = ptv in (2, 3, 4, 5, 6, 7)
            elif bs == 5:
                draw = ptv in (4, 5, 6, 7)
            elif bs == 6:
                draw = ptv in (6, 7)
            if draw:
                b.cards.append(shoe.deal())

    ps, bs = p.score, b.score
    if ps > bs:
        result = GameResult.PLAYER_WIN
    elif bs > ps:
        result = GameResult.BANKER_WIN
    else:
        result = GameResult.TIE

    return RoundResult(player=p, banker=b, result=result, is_natural=natural)


def payout(bet: BetType, amount: float, result: GameResult, p: Hand, b: Hand) -> float:
    """Return net gain/loss for a bet."""
    if bet == BetType.PLAYER:
        if result == GameResult.PLAYER_WIN:
            return amount
        return 0 if result == GameResult.TIE else -amount

    if bet == BetType.BANKER:
        if result == GameResult.BANKER_WIN:
            return round(amount * 0.95, 2)
        return 0 if result == GameResult.TIE else -amount

    if bet == BetType.TIE:
        if result == GameResult.TIE:
            return amount * 8
        return -amount

    if bet == BetType.PLAYER_PAIR:
        return amount * 11 if p.is_pair else -amount

    if bet == BetType.BANKER_PAIR:
        return amount * 11 if b.is_pair else -amount

    return 0


# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------

@dataclass
class Stats:
    rounds: int = 0
    p_wins: int = 0
    b_wins: int = 0
    ties: int = 0
    naturals: int = 0
    wagered: float = 0.0
    net: float = 0.0
    cur_win_streak: int = 0
    cur_loss_streak: int = 0
    max_win_streak: int = 0
    max_loss_streak: int = 0
    history: List[GameResult] = field(default_factory=list)
    bet_log: List[Tuple[BetType, float, float]] = field(default_factory=list)

    # Big Road state
    _big_cols: List[List[str]] = field(default_factory=list)
    _cur_col: List[str] = field(default_factory=list)
    _last_decisive: Optional[str] = None

    def record(self, r: RoundResult, bet: Optional[BetType], amount: float, net: float):
        self.rounds += 1
        self.history.append(r.result)
        if r.result == GameResult.PLAYER_WIN:
            self.p_wins += 1
        elif r.result == GameResult.BANKER_WIN:
            self.b_wins += 1
        else:
            self.ties += 1
        if r.is_natural:
            self.naturals += 1

        if bet:
            self.wagered += amount
            self.net += net
            self.bet_log.append((bet, amount, net))
            if net > 0:
                self.cur_win_streak += 1
                self.cur_loss_streak = 0
                self.max_win_streak = max(self.max_win_streak, self.cur_win_streak)
            elif net < 0:
                self.cur_loss_streak += 1
                self.cur_win_streak = 0
                self.max_loss_streak = max(self.max_loss_streak, self.cur_loss_streak)

        # Big Road update
        char = "B" if r.result == GameResult.BANKER_WIN else ("P" if r.result == GameResult.PLAYER_WIN else "T")
        if r.result != GameResult.TIE:
            if char != self._last_decisive:
                if self._cur_col:
                    self._big_cols.append(self._cur_col[:])
                self._cur_col = [char]
                self._last_decisive = char
            else:
                self._cur_col.append(char)
        else:
            if self._cur_col:
                self._cur_col[-1] += "T"

    @property
    def decisive(self) -> int:
        return self.p_wins + self.b_wins

    @property
    def p_pct(self) -> float:
        return self.p_wins / self.decisive * 100 if self.decisive else 0

    @property
    def b_pct(self) -> float:
        return self.b_wins / self.decisive * 100 if self.decisive else 0

    @property
    def tie_pct(self) -> float:
        return self.ties / self.rounds * 100 if self.rounds else 0

    @property
    def roi(self) -> float:
        return self.net / self.wagered * 100 if self.wagered else 0

    def bead_road(self, cols: int = 10) -> List[List[str]]:
        road: List[List[str]] = []
        col: List[str] = []
        for r in self.history:
            col.append("B" if r == GameResult.BANKER_WIN else ("P" if r == GameResult.PLAYER_WIN else "T"))
            if len(col) == 6:
                road.append(col)
                col = []
        if col:
            road.append(col)
        return road[-cols:]

    def big_road(self, width: int = 14) -> List[List[str]]:
        all_cols = self._big_cols[:]
        if self._cur_col:
            all_cols.append(self._cur_col[:])
        return all_cols[-width:]


# ---------------------------------------------------------------------------
# Card rendering
# ---------------------------------------------------------------------------

CARD_H = 5


def card_art(card: Card) -> List[str]:
    r = card.rank.ljust(2)
    rr = card.rank.rjust(2)
    s = card.suit
    return [
        "┌─────┐",
        f"│{r}   │",
        f"│  {s}  │",
        f"│   {rr}│",
        "└─────┘",
    ]


def back_art() -> List[str]:
    return [
        "┌─────┐",
        "│▓▓▓▓▓│",
        "│▓▓▓▓▓│",
        "│▓▓▓▓▓│",
        "└─────┘",
    ]


def render_hand(hand: Hand, label: str, color: str) -> Text:
    t = Text()
    t.append(f" {label}\n", style=f"bold {color}")
    arts = [card_art(c) for c in hand.cards]
    for row in range(CARD_H):
        for i, art in enumerate(arts):
            if i:
                t.append(" ")
            line = art[row]
            # Color suit characters red when card is red
            card = hand.cards[i]
            if card.is_red:
                # highlight the suit in the middle row
                if row == 2:
                    t.append(line[:3], style="white")
                    t.append(line[3], style="bold red")
                    t.append(line[4:], style="white")
                else:
                    t.append(line, style="white")
            else:
                t.append(line, style="white")
        t.append("\n")
    nat = "  ★ NATURAL!" if hand.is_natural else ""
    pair = "  ♦ PAIR" if hand.is_pair else ""
    t.append(f" Score: {hand.score}{nat}{pair}\n", style=f"bold {color}")
    return t


# ---------------------------------------------------------------------------
# Road map rendering
# ---------------------------------------------------------------------------

def render_bead_road(stats: Stats) -> Panel:
    road = stats.bead_road(cols=10)
    t = Table(box=None, show_header=False, padding=(0, 0))
    for _ in range(10):
        t.add_column(width=2)
    for row in range(6):
        cells = []
        for col in range(10):
            if col < len(road) and row < len(road[col]):
                c = road[col][row]
                if c == "B":
                    cells.append(Text("●", style="bold red"))
                elif c == "P":
                    cells.append(Text("●", style="bold blue"))
                else:
                    cells.append(Text("●", style="bold green"))
            else:
                cells.append(Text("·", style="dim"))
        t.add_row(*cells)
    return Panel(t, title="[dim]Bead Road[/dim]", box=box.SIMPLE, padding=(0, 1))


def render_big_road(stats: Stats) -> Panel:
    cols = stats.big_road(width=14)
    t = Table(box=None, show_header=False, padding=(0, 0))
    for _ in range(14):
        t.add_column(width=2)
    for row in range(6):
        cells = []
        for ci in range(14):
            if ci < len(cols) and row < len(cols[ci]):
                entry = cols[ci][row]
                base = entry[0]
                has_tie = "T" in entry[1:]
                if base == "B":
                    cell = Text("B", style="bold red")
                else:
                    cell = Text("P", style="bold blue")
                if has_tie:
                    cell.append("⁺", style="green")
                cells.append(cell)
            else:
                cells.append(Text("·", style="dim"))
        t.add_row(*cells)
    return Panel(t, title="[dim]Big Road[/dim]", box=box.SIMPLE, padding=(0, 1))


# ---------------------------------------------------------------------------
# Training tips
# ---------------------------------------------------------------------------

TIPS: List[Tuple[str, str]] = [
    ("Best Bet", "Banker has the lowest house edge at 1.06% — it's the statistically optimal bet every round."),
    ("Avoid Tie", "The Tie bet pays 8:1 but carries a 14.36% house edge. Avoid it completely."),
    ("Naturals", "An 8 or 9 on the first two cards is a Natural — the round ends immediately, no third card."),
    ("Pairs", "Player/Banker Pair side bets pay 11:1 but carry ~10.4% house edge — entertainment only."),
    ("Card Counting", "Card counting in Baccarat yields <0.1% advantage — not practically useful."),
    ("Commission", "Banker wins pay 0.95:1 (5% commission). Some casinos offer commission-free Baccarat where Banker on 6 pays 1:2."),
    ("Bankroll", "Common advice: bring 50 units per session. Set a stop-loss and a take-profit before you sit down."),
    ("Streaks", "Streaks are normal in random sequences. Each hand is independent — past results don't predict future ones."),
    ("Player Rule", "Player draws on 0–5, stands on 6–7. Simple and fixed — no decisions needed."),
    ("Banker Rule", "Banker's draw depends on its total AND the Player's third card. The complexity is why Banker wins slightly more often."),
    ("House Edge", "Banker: 1.06% | Player: 1.24% | Tie: 14.36% | Pairs: ~10.4%"),
    ("Big Road", "Big Road tracks streaks: a new column starts each time the result changes (Ties are marked on the last cell)."),
]


# ---------------------------------------------------------------------------
# Main game
# ---------------------------------------------------------------------------

BET_AMOUNTS = [5.0, 10.0, 25.0, 50.0, 100.0, 200.0, 500.0]


class BaccaratTrainer:
    def __init__(self, balance: float = 1000.0):
        self.shoe = Shoe(8)
        self.stats = Stats()
        self.balance = balance
        self.start_balance = balance
        self.infinite_balance = balance == float("inf")
        self.bet_amount = 25.0
        self.bet_type: Optional[BetType] = None
        self.last: Optional[RoundResult] = None
        self.last_net: float = 0.0
        self.training = True
        self.tip_idx = 0

    # ------------------------------------------------------------------
    # Display helpers
    # ------------------------------------------------------------------

    def _header(self):
        profit = self.balance - self.start_balance
        bal_str = "∞" if self.infinite_balance else f"${self.balance:,.2f}"
        profit_str = "" if self.infinite_balance else (f"  [{'+' if profit >= 0 else ''}{profit:.2f}]")
        profit_color = "green" if profit >= 0 else "red"

        g = Table.grid(expand=True)
        g.add_column(justify="left")
        g.add_column(justify="center")
        g.add_column(justify="right")
        g.add_row(
            Text("🃏  BACCARAT TRAINER", style="bold yellow"),
            Text(f"Round #{self.stats.rounds + 1}", style="dim"),
            Text(f"Balance: {bal_str}" + profit_str, style=f"bold {profit_color}"),
        )
        console.print(Panel(g, style="yellow", box=box.DOUBLE, padding=(0, 1)))

    def _shoe_bar(self):
        pct = self.shoe.pct_remaining
        w = 32
        filled = int(pct * w)
        bar = "█" * filled + "░" * (w - filled)
        color = "green" if pct > 0.5 else ("yellow" if pct > 0.25 else "red")
        console.print(
            f" Shoe: [{bar}] {self.shoe.remaining}/{self.shoe.total_cards}  ({pct*100:.0f}% left)",
            style=color,
        )
        if pct < 0.2:
            console.print(" ⚠  Shoe nearly empty — will reshuffle soon", style="bold red")

    def _last_round_panel(self):
        if not self.last:
            return
        r = self.last

        result_color = {
            GameResult.PLAYER_WIN: "blue",
            GameResult.BANKER_WIN: "red",
            GameResult.TIE: "green",
        }[r.result]

        p_text = render_hand(r.player, "PLAYER", "blue")
        b_text = render_hand(r.banker, "BANKER", "red")

        grid = Table.grid(expand=True, padding=(0, 2))
        grid.add_column(ratio=1)
        grid.add_column(ratio=1)
        grid.add_row(p_text, b_text)

        result_line = Text()
        result_line.append(f"  ► {r.result.value}", style=f"bold {result_color}")
        if r.is_natural:
            result_line.append("  ★ NATURAL!", style="bold yellow")
        result_line.append("\n")

        if self.bet_type:
            if self.last_net > 0:
                result_line.append(
                    f"  Bet ${self.bet_amount:.2f} on {self.bet_type.value}  →  WIN  +${self.last_net:.2f}",
                    style="bold green",
                )
            elif self.last_net < 0:
                result_line.append(
                    f"  Bet ${self.bet_amount:.2f} on {self.bet_type.value}  →  LOSS  -${abs(self.last_net):.2f}",
                    style="bold red",
                )
            else:
                result_line.append(
                    f"  Bet ${self.bet_amount:.2f} on {self.bet_type.value}  →  PUSH",
                    style="bold yellow",
                )
        else:
            result_line.append("  (No bet placed)", style="dim")

        console.print(Panel(grid, title="[bold]Last Hand[/bold]", box=box.ROUNDED))
        console.print(result_line)

    def _roads(self):
        grid = Table.grid(expand=True, padding=(0, 1))
        grid.add_column(ratio=1)
        grid.add_column(ratio=1)
        grid.add_row(render_bead_road(self.stats), render_big_road(self.stats))
        console.print(grid)

    def _stats_sidebar(self):
        s = self.stats
        t = Table(box=box.SIMPLE, show_header=False, expand=False, padding=(0, 1))
        t.add_column(style="dim", min_width=14)
        t.add_column(justify="right", min_width=12)

        t.add_row("Rounds", str(s.rounds))
        t.add_row(Text("Banker wins", style="red"), Text(f"{s.b_wins}  ({s.b_pct:.1f}%)", style="red"))
        t.add_row(Text("Player wins", style="blue"), Text(f"{s.p_wins}  ({s.p_pct:.1f}%)", style="blue"))
        t.add_row(Text("Ties", style="green"), Text(f"{s.ties}  ({s.tie_pct:.1f}%)", style="green"))
        t.add_row("Naturals", str(s.naturals))
        t.add_row("──────────────", "────────────")
        if not self.infinite_balance:
            roi_color = "green" if s.roi >= 0 else "red"
            t.add_row("Wagered", f"${s.wagered:,.2f}")
            t.add_row("Net P&L", Text(f"${s.net:+,.2f}  ({s.roi:+.1f}%)", style=roi_color))
        t.add_row("Best streak W", str(s.max_win_streak))
        t.add_row("Worst streak L", str(s.max_loss_streak))

        console.print(Panel(t, title="[bold]Stats[/bold]", box=box.ROUNDED, expand=False))

    def _tip(self):
        if not self.training:
            return
        title, text = TIPS[self.tip_idx % len(TIPS)]
        console.print(
            Panel(
                f"[bold yellow]{title}:[/bold yellow]  {text}",
                title="[bold]Training Tip[/bold]",
                style="yellow",
                box=box.SIMPLE,
            )
        )

    def _menu(self):
        bc = "dim" if self.bet_type == BetType.BANKER else "white"
        pc = "dim" if self.bet_type == BetType.PLAYER else "white"
        tc = "dim" if self.bet_type == BetType.TIE else "white"

        bet_name = self.bet_type.value if self.bet_type else "None"
        bet_color = {
            BetType.BANKER: "red",
            BetType.PLAYER: "blue",
            BetType.TIE: "green",
            BetType.PLAYER_PAIR: "cyan",
            BetType.BANKER_PAIR: "magenta",
        }.get(self.bet_type, "dim")

        bal_str = "∞" if self.infinite_balance else f"${self.balance:,.2f}"
        console.print(
            f"\n Current bet: [bold yellow]${self.bet_amount:.0f}[/bold yellow]  "
            f"on [bold {bet_color}]{bet_name}[/bold {bet_color}]  "
            f" Balance: [bold]{bal_str}[/bold]"
        )
        console.print()
        console.print(
            " [bold cyan]1[/bold cyan] Bet Player (1:1)        "
            "[bold cyan]2[/bold cyan] Bet Banker (0.95:1)     "
            "[bold cyan]3[/bold cyan] Bet Tie (8:1)"
        )
        console.print(
            " [bold cyan]4[/bold cyan] Bet Player Pair (11:1)  "
            "[bold cyan]5[/bold cyan] Bet Banker Pair (11:1)  "
            "[bold cyan]6[/bold cyan] Change bet amount"
        )
        console.print(
            " [bold cyan]D[/bold cyan] Deal (no bet)            "
            "[bold cyan]S[/bold cyan] Full statistics          "
            "[bold cyan]T[/bold cyan] Toggle training tips"
        )
        console.print(
            " [bold cyan]R[/bold cyan] Reshuffle shoe           "
            "[bold cyan]G[/bold cyan] Training guide           "
            "[bold cyan]Q[/bold cyan] Quit"
        )

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _deal(self):
        if self.bet_type and not self.infinite_balance and self.bet_amount > self.balance:
            console.print(f"\n [red]Insufficient balance (${self.balance:.2f}). Bet reduced or change amount.[/red]")
            time.sleep(1.2)
            return

        if self.shoe.pct_remaining < 0.15:
            console.print("\n [yellow]Auto-reshuffling shoe...[/yellow]")
            self.shoe._build()
            time.sleep(0.4)

        self.last = play_round(self.shoe)
        self.tip_idx += 1

        net = 0.0
        if self.bet_type:
            net = payout(self.bet_type, self.bet_amount, self.last.result, self.last.player, self.last.banker)
            if not self.infinite_balance:
                self.balance += net

        self.last_net = net
        self.stats.record(self.last, self.bet_type, self.bet_amount if self.bet_type else 0, net)

    def _change_amount(self):
        _clear()
        console.print("\n [bold]Select bet amount:[/bold]\n")
        for i, a in enumerate(BET_AMOUNTS, 1):
            marker = " ◄" if a == self.bet_amount else ""
            console.print(f"  [bold cyan]{i}[/bold cyan]  ${int(a)}{marker}")
        console.print("  [bold cyan]C[/bold cyan]  Custom amount")
        choice = input("\n  Enter choice: ").strip().lower()
        try:
            idx = int(choice) - 1
            if 0 <= idx < len(BET_AMOUNTS):
                self.bet_amount = BET_AMOUNTS[idx]
                console.print(f"\n  Bet amount set to [bold yellow]${self.bet_amount:.0f}[/bold yellow]")
                time.sleep(0.6)
        except ValueError:
            if choice == "c":
                try:
                    val = float(input("  Enter amount: $").strip())
                    if 1 <= val <= 100000:
                        self.bet_amount = val
                        console.print(f"\n  Bet amount set to [bold yellow]${val:.2f}[/bold yellow]")
                    else:
                        console.print("  [red]Amount out of range.[/red]")
                    time.sleep(0.7)
                except ValueError:
                    console.print("  [red]Invalid.[/red]")
                    time.sleep(0.5)

    def _full_stats(self):
        _clear()
        s = self.stats
        console.print(Panel("[bold yellow]SESSION STATISTICS[/bold yellow]", box=box.DOUBLE, expand=False))

        t = Table(box=box.ROUNDED, show_header=True, header_style="bold cyan")
        t.add_column("Metric", min_width=20)
        t.add_column("Value", justify="right", min_width=15)
        t.add_row("Rounds played", str(s.rounds))
        t.add_row(Text("Banker wins", style="red"), Text(f"{s.b_wins}  ({s.b_pct:.1f}%)", style="red"))
        t.add_row(Text("Player wins", style="blue"), Text(f"{s.p_wins}  ({s.p_pct:.1f}%)", style="blue"))
        t.add_row(Text("Ties", style="green"), Text(f"{s.ties}  ({s.tie_pct:.1f}%)", style="green"))
        t.add_row("Naturals", str(s.naturals))
        if not self.infinite_balance:
            roi_color = "green" if s.roi >= 0 else "red"
            t.add_row("Total wagered", f"${s.wagered:,.2f}")
            t.add_row("Net P&L", Text(f"${s.net:+,.2f}  ({s.roi:+.2f}%)", style=roi_color))
        t.add_row("Best win streak", str(s.max_win_streak))
        t.add_row("Worst loss streak", str(s.max_loss_streak))
        console.print(t)

        if s.bet_log:
            console.print()
            bt = Table(title="Last 10 Bets", box=box.ROUNDED, header_style="bold cyan")
            bt.add_column("Bet On")
            bt.add_column("Amount", justify="right")
            bt.add_column("Result", justify="right")
            for b, amt, net in s.bet_log[-10:]:
                rs = "green" if net > 0 else ("red" if net < 0 else "yellow")
                rs_str = f"+${net:.2f}" if net > 0 else (f"-${abs(net):.2f}" if net < 0 else "Push")
                bt.add_row(b.value, f"${amt:.2f}", Text(rs_str, style=rs))
            console.print(bt)

        console.print()
        ev = Table(title="House Edge Reference", box=box.ROUNDED, header_style="bold cyan")
        ev.add_column("Bet")
        ev.add_column("House Edge", justify="right")
        ev.add_column("Payout", justify="right")
        ev.add_row("Banker", "1.06%", "0.95:1")
        ev.add_row("Player", "1.24%", "1:1")
        ev.add_row("Tie", "14.36%", "8:1")
        ev.add_row("Player Pair", "10.36%", "11:1")
        ev.add_row("Banker Pair", "10.36%", "11:1")
        console.print(ev)

        console.print("\n [dim]Press Enter to continue...[/dim]")
        input()

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def run(self):
        while True:
            _clear()
            self._header()
            self._shoe_bar()

            if self.last:
                self._last_round_panel()

            self._roads()

            grid = Table.grid(expand=True, padding=(0, 1))
            grid.add_column(ratio=3)
            grid.add_column(ratio=1)
            grid.add_row(Text(""), Text(""))  # spacer; stats shown below menu

            self._stats_sidebar()
            if self.training:
                self._tip()
            self._menu()

            choice = input("\n  > ").strip().lower()

            if choice == "q":
                break
            elif choice == "1":
                self.bet_type = BetType.PLAYER
                self._deal()
            elif choice == "2":
                self.bet_type = BetType.BANKER
                self._deal()
            elif choice == "3":
                self.bet_type = BetType.TIE
                self._deal()
            elif choice == "4":
                self.bet_type = BetType.PLAYER_PAIR
                self._deal()
            elif choice == "5":
                self.bet_type = BetType.BANKER_PAIR
                self._deal()
            elif choice == "6":
                self._change_amount()
            elif choice == "d":
                self.bet_type = None
                self._deal()
            elif choice == "s":
                self._full_stats()
            elif choice == "t":
                self.training = not self.training
                console.print(f"\n  Training tips: [bold]{'ON' if self.training else 'OFF'}[/bold]")
                time.sleep(0.5)
            elif choice == "r":
                self.shoe._build()
                console.print("\n  [yellow]Shoe reshuffled.[/yellow]")
                time.sleep(0.6)
            elif choice == "g":
                _show_guide()
            else:
                console.print("  [red]Unknown command.[/red]")
                time.sleep(0.4)

        _goodbye(self)


# ---------------------------------------------------------------------------
# Screens
# ---------------------------------------------------------------------------

def _clear():
    os.system("clear" if os.name != "nt" else "cls")


def _show_guide():
    _clear()
    guide = """[bold yellow]BACCARAT (PUNTO BANCO) — QUICK REFERENCE[/bold yellow]

[bold cyan]OBJECTIVE[/bold cyan]
Bet on which hand — Player or Banker — will total closest to 9.
You may also bet on a Tie or on either hand forming a Pair.

[bold cyan]CARD VALUES[/bold cyan]
  Ace = 1 | 2–9 = face value | 10, J, Q, K = 0
  Hand value = sum of cards mod 10
  Example: 7 + 6 = 13 → score is 3

[bold cyan]NATURALS[/bold cyan]
  If either hand totals 8 or 9 on the first two cards it is a
  Natural — the round ends immediately with no third card drawn.

[bold cyan]PLAYER DRAWING RULE[/bold cyan]
  Total 0–5 → draw a third card
  Total 6–7 → stand

[bold cyan]BANKER DRAWING RULE (depends on Player's 3rd card)[/bold cyan]
  Banker 0–2  : always draws
  Banker 3    : draws unless Player's 3rd card = 8
  Banker 4    : draws if Player's 3rd card ∈ {2,3,4,5,6,7}
  Banker 5    : draws if Player's 3rd card ∈ {4,5,6,7}
  Banker 6    : draws if Player's 3rd card ∈ {6,7}
  Banker 7    : always stands

[bold cyan]PAYOUTS[/bold cyan]
  Player wins  → 1:1
  Banker wins  → 1:1 minus 5% commission (net 0.95:1)
  Tie          → 8:1
  Pair         → 11:1

[bold cyan]HOUSE EDGE[/bold cyan]
  Banker : [green]1.06%[/green]  ← best bet
  Player : [yellow]1.24%[/yellow]
  Tie    : [red]14.36%[/red]  ← avoid
  Pairs  : [red]~10.4%[/red]  ← side-bet entertainment only

[bold cyan]ROAD MAPS[/bold cyan]
  Bead Road  — Chronological grid: ● red = Banker, ● blue = Player, ● green = Tie
  Big Road   — Tracks streaks as columns; a new column starts when the result
               changes (Ties are marked as a superscript + on the last cell)

[bold cyan]STRATEGY IN A NUTSHELL[/bold cyan]
  1. Always bet Banker — it wins ~50.7% of decisive rounds.
  2. Never bet Tie — the payout looks attractive; the edge is not.
  3. Pairs are side bets. Play them for fun, not for edge.
  4. No betting system (Martingale, Fibonacci, etc.) overcomes a house edge.
  5. Set a loss limit before you start and walk away when you hit it.
"""
    console.print(Panel(guide, box=box.ROUNDED))
    console.print("\n [dim]Press Enter to return...[/dim]")
    input()


def _goodbye(trainer: "BaccaratTrainer"):
    _clear()
    s = trainer.stats
    profit = trainer.balance - trainer.start_balance
    pc = "green" if profit >= 0 else "red"
    bal_line = (
        f"\n  Final balance : ${trainer.balance:,.2f}  ([{pc}]{profit:+,.2f}[/{pc}])"
        if not trainer.infinite_balance
        else ""
    )
    console.print(
        Panel(
            f"""[bold yellow]Thanks for using Baccarat Trainer![/bold yellow]

  Rounds played : {s.rounds}
  Banker wins   : {s.b_wins}  ({s.b_pct:.1f}%)
  Player wins   : {s.p_wins}  ({s.p_pct:.1f}%)
  Ties          : {s.ties}  ({s.tie_pct:.1f}%){bal_line}

[dim]Remember: Banker is the best bet at 1.06% house edge.
Good luck at the tables![/dim]
""",
            box=box.DOUBLE,
            style="yellow",
        )
    )


def _main_menu() -> str:
    _clear()
    console.print(
        Panel(
            Align.center(
                """[bold yellow]
╔═══════════════════════════════════════╗
║        🃏  BACCARAT  TRAINER  🃏       ║
║      Punto Banco — TUI Simulator      ║
╚═══════════════════════════════════════╝[/bold yellow]

[white]A terminal training tool for learning Baccarat rules,
odds, and strategy through hands-on simulation.[/white]

[dim]────────────────────────────────────────[/dim]
  [bold cyan]1[/bold cyan]  New game  (starting balance $1,000)
  [bold cyan]2[/bold cyan]  Free play (unlimited balance, no P&L)
  [bold cyan]3[/bold cyan]  Training guide
  [bold cyan]Q[/bold cyan]  Quit
[dim]────────────────────────────────────────[/dim]
"""
            ),
            box=box.DOUBLE,
            style="yellow",
        )
    )
    return input("  Select: ").strip().lower()


def main():
    while True:
        choice = _main_menu()
        if choice == "q":
            _clear()
            console.print("[bold yellow]Goodbye![/bold yellow]")
            break
        elif choice == "1":
            BaccaratTrainer(balance=1000.0).run()
        elif choice == "2":
            BaccaratTrainer(balance=float("inf")).run()
        elif choice == "3":
            _show_guide()
        else:
            console.print("  [red]Invalid.[/red]")
            time.sleep(0.4)


if __name__ == "__main__":
    main()
